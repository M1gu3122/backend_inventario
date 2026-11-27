"""Operaciones transaccionales de la cola documental almacenada en PostgreSQL."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.documents.contracts import (
    ContenidoDocumento,
    DocumentoOCR,
    DocumentSource,
    OcrProvider,
    TipoDocumento,
)
from app.exceptions.errors import Conflicto, NoEncontrado
from app.models.catalogo import Categoria
from app.models.documento import Documento
from app.models.propuesta import Propuesta
from app.repositories import audit_repo
from app.schemas.propuesta import DatosPropuesta

DURACION_LEASE_DOCUMENTO = timedelta(minutes=15)
MAXIMO_ERROR_DOCUMENTO = 1000


@dataclass(frozen=True)
class ReclamoDocumento:
    documento_id: UUID
    intento: int


def procesar_siguiente(
    crear_sesion: Callable[[], Session],
    *,
    fuentes: Mapping[str, DocumentSource],
    proveedor: OcrProvider,
) -> str:
    """Procesa un elemento de la cola usando contratos inyectados y PostgreSQL.

    Devuelve ``sin_trabajo``, ``procesado`` o ``error``. La lectura del archivo,
    el OCR y la persistencia se realizan fuera del ciclo de petición HTTP.
    """

    with crear_sesion() as sesion:
        reclamo = reclamar_siguiente(sesion, fuentes=tuple(fuentes) or None)
    if reclamo is None:
        return "sin_trabajo"

    try:
        with crear_sesion() as sesion:
            documento = sesion.get(Documento, reclamo.documento_id)
            if documento is None:
                raise NoEncontrado("El documento no existe")
            fuente_id = documento.fuente
            clave_fuente = documento.clave_fuente
            sha256_esperado = documento.sha256
            tamanio_esperado = documento.tamanio_bytes
            tipo = TipoDocumento(documento.tipo)

        fuente = fuentes.get(fuente_id)
        if fuente is None:
            raise ValueError("No hay una fuente configurada para este documento")
        contenido: ContenidoDocumento = fuente.leer(clave_fuente)
        if contenido.sha256 != sha256_esperado or len(contenido.contenido) != tamanio_esperado:
            raise ValueError("El documento fuente cambió desde su registro")
        resultado = proveedor.extraer(contenido, tipo)
        if not isinstance(resultado, DocumentoOCR):
            raise TypeError("El proveedor OCR devolvió un resultado no válido")
        with crear_sesion() as sesion:
            marcar_procesado(sesion, reclamo, resultado=resultado)
    except Exception as exc:
        mensaje = f"Procesamiento documental fallido ({type(exc).__name__})"
        with crear_sesion() as sesion:
            marcar_error(sesion, reclamo, mensaje)
        return "error"

    return "procesado"


def reclamar_siguiente(
    sesion: Session,
    *,
    ahora: datetime | None = None,
    duracion_lease: timedelta = DURACION_LEASE_DOCUMENTO,
    fuentes: tuple[str, ...] | None = None,
) -> ReclamoDocumento | None:
    """Reclama el documento pendiente más antiguo sin bloquear otros workers.

    Un documento cuyo lease venció vuelve a ser reclamable. El contador de
    intentos se incrementa en cada reclamo y la escritura se confirma antes de
    devolver el identificador para permitir que otro worker continúe en paralelo.
    """

    instante = ahora or utcnow()
    vencimiento = instante - duracion_lease
    consulta = (
        select(Documento)
        .where(
            or_(
                Documento.estado == "pendiente",
                and_(
                    Documento.estado == "procesando",
                    Documento.procesando_en <= vencimiento,
                ),
            )
        )
        .order_by(Documento.creado_en, Documento.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if fuentes is not None:
        consulta = consulta.where(Documento.fuente.in_(fuentes))
    try:
        documento = sesion.scalar(consulta)
        if documento is None:
            sesion.rollback()
            return None
        documento.estado = "procesando"
        documento.intentos += 1
        documento.error = None
        documento.procesando_en = instante
        documento.procesado_en = None
        documento.actualizado_en = instante
        reclamo = ReclamoDocumento(documento_id=documento.id, intento=documento.intentos)
        sesion.commit()
        return reclamo
    except Exception:
        sesion.rollback()
        raise


def renovar_lease(
    sesion: Session,
    reclamo: ReclamoDocumento,
    *,
    ahora: datetime | None = None,
) -> None:
    """Renueva el lease de un documento que sigue bajo procesamiento."""

    try:
        documento = _obtener_procesando(sesion, reclamo)
        instante = ahora or utcnow()
        documento.procesando_en = instante
        documento.actualizado_en = instante
        sesion.commit()
    except Exception:
        sesion.rollback()
        raise


def marcar_procesado(
    sesion: Session,
    reclamo: ReclamoDocumento,
    *,
    resultado: DocumentoOCR,
    ahora: datetime | None = None,
) -> None:
    """Guarda extracción y propuestas pendientes en una única transacción."""

    try:
        documento = _obtener_procesando(sesion, reclamo)
        instante = ahora or utcnow()
        codigos = {
            elemento.categoria_codigo.strip().lower()
            for elemento in resultado.elementos
            if elemento.categoria_codigo and elemento.categoria_codigo.strip()
        }
        categorias = {}
        if codigos:
            categorias = {
                categoria.codigo.strip().lower(): categoria.id
                for categoria in sesion.scalars(
                    select(Categoria).where(
                        func.lower(func.btrim(Categoria.codigo)).in_(codigos),
                        Categoria.activa.is_(True),
                    )
                )
            }
        for elemento in resultado.elementos:
            datos = DatosPropuesta.model_validate(elemento.datos).model_dump(mode="json")
            codigo = elemento.categoria_codigo.strip().lower() if elemento.categoria_codigo else ""
            sesion.add(
                Propuesta(
                    estado="pendiente",
                    origen="ocr",
                    documento_id=documento.id,
                    categoria_id=categorias.get(codigo),
                    datos=datos,
                    confianzas_campos=elemento.confianzas_campos,
                    creado_por=documento.registrado_por,
                )
            )
        documento.estado = "procesado"
        documento.paginas = resultado.paginas
        documento.campos_documento = resultado.campos_documento
        documento.error = None
        documento.procesando_en = None
        documento.procesado_en = instante
        documento.actualizado_en = instante
        audit_repo.registrar(
            sesion,
            accion="documento_procesado",
            actor_id=documento.registrado_por,
            entidad_tipo="documento",
            entidad_id=documento.id,
            detalle={
                "intento": reclamo.intento,
                "paginas": resultado.paginas,
                "propuestas_creadas": len(resultado.elementos),
            },
        )
        sesion.commit()
    except Exception:
        sesion.rollback()
        raise


def marcar_error(
    sesion: Session,
    reclamo: ReclamoDocumento,
    error: str,
    *,
    ahora: datetime | None = None,
) -> None:
    """Cierra con error un documento actualmente reclamado."""

    try:
        documento = _obtener_procesando(sesion, reclamo)
        instante = ahora or utcnow()
        mensaje = error.strip()[:MAXIMO_ERROR_DOCUMENTO] or "Error de procesamiento"
        documento.estado = "error"
        documento.error = mensaje
        documento.procesando_en = None
        documento.procesado_en = instante
        documento.actualizado_en = instante
        audit_repo.registrar(
            sesion,
            accion="documento_error",
            actor_id=documento.registrado_por,
            entidad_tipo="documento",
            entidad_id=documento.id,
            detalle={"intento": reclamo.intento, "error": mensaje},
        )
        sesion.commit()
    except Exception:
        sesion.rollback()
        raise


def _obtener_procesando(sesion: Session, reclamo: ReclamoDocumento) -> Documento:
    documento = sesion.scalar(
        select(Documento)
        .where(Documento.id == reclamo.documento_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if documento is None:
        raise NoEncontrado("El documento no existe")
    if documento.estado != "procesando" or documento.intentos != reclamo.intento:
        raise Conflicto("El reclamo del documento venció o ya no pertenece a este worker")
    return documento
