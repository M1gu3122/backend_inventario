"""Decisiones humanas atomicas; las altas reutilizan el repositorio B2 sin commit."""

from __future__ import annotations

import json
import uuid
from functools import wraps

from pydantic import ValidationError
from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.clock import utcnow
from app.exceptions.errors import Conflicto, NoEncontrado, ValidacionError, errores_validacion
from app.models.activo import Activo
from app.models.catalogo import Categoria
from app.models.propuesta import Propuesta
from app.repositories import activo_repo, audit_repo
from app.schemas.activo import ActivoCrear
from app.services.activo_service import validar_atributos_dinamicos

CRITICOS = {"serial", "numero_factura", "valor_compra"}


def transaccional(funcion):
    @wraps(funcion)
    def ejecutar(sesion, *args, **kwargs):
        try:
            resultado = funcion(sesion, *args, **kwargs)
            sesion.commit()
            return resultado
        except IntegrityError as exc:
            sesion.rollback()
            raise Conflicto("Conflicto de integridad; no se guardo ningun cambio") from exc
        except Exception:
            sesion.rollback()
            raise

    return ejecutar


def obtener(sesion: Session, propuesta_id: uuid.UUID, *, bloquear=False):
    consulta = select(Propuesta).where(Propuesta.id == propuesta_id)
    if bloquear:
        consulta = consulta.with_for_update().execution_options(populate_existing=True)
    propuesta = sesion.scalar(consulta)
    if propuesta is None:
        raise NoEncontrado("La propuesta no existe")
    return propuesta


def listar(sesion, *, estado, offset, limit):
    filtro = [] if estado is None else [Propuesta.estado == estado]
    total = sesion.scalar(select(func.count()).select_from(Propuesta).where(*filtro))
    items = list(
        sesion.scalars(
            select(Propuesta)
            .options(selectinload(Propuesta.documento))
            .where(*filtro)
            .order_by(Propuesta.creado_en, Propuesta.id)
            .offset(offset)
            .limit(limit)
        )
    )
    return items, total


def _editable(propuesta):
    if propuesta.estado in {"aprobada", "rechazada"}:
        raise Conflicto("Las propuestas aprobadas o rechazadas son terminales")


def _auditar(sesion, propuesta, contexto, ip, accion, detalle=None):
    audit_repo.registrar(
        sesion,
        accion=accion,
        actor_id=contexto.usuario.id,
        actor_correo=contexto.usuario.correo,
        entidad_tipo="propuesta",
        entidad_id=propuesta.id,
        detalle=detalle or {},
        ip=ip,
    )


def _valores(categoria_id, datos):
    valores = {"categoria_id": str(categoria_id) if categoria_id else None, **datos}
    valores.update(
        {f"atributos.{clave}": valor for clave, valor in datos.get("atributos", {}).items()}
    )
    return valores


def duplicados(sesion, propuesta):
    datos = propuesta.datos
    condiciones = []
    serial, codigo = datos.get("serial"), datos.get("codigo_interno")
    proveedor, factura = datos.get("proveedor"), datos.get("numero_factura")
    if serial:
        condiciones.append(func.upper(func.btrim(Activo.serial)) == serial.upper().strip())
    if codigo:
        condiciones.append(Activo.codigo_interno == codigo.upper().strip())
    if proveedor and factura:
        condiciones.append(
            (func.upper(func.btrim(Activo.proveedor)) == proveedor.upper().strip())
            & (func.upper(func.btrim(Activo.numero_factura)) == factura.upper().strip())
        )
    activos = (
        []
        if not condiciones
        else list(sesion.scalars(select(Activo).where(or_(*condiciones)).order_by(Activo.id)))
    )
    resultado = [{"tipo": "activo", "id": str(a.id)} for a in activos]
    condiciones = []
    for clave in ("serial", "codigo_interno"):
        if datos.get(clave):
            condiciones.append(
                func.upper(func.btrim(Propuesta.datos[clave].astext))
                == datos[clave].upper().strip()
            )
    if proveedor and factura:
        condiciones.append(
            (
                func.upper(func.btrim(Propuesta.datos["proveedor"].astext))
                == proveedor.upper().strip()
            )
            & (
                func.upper(func.btrim(Propuesta.datos["numero_factura"].astext))
                == factura.upper().strip()
            )
        )
    if condiciones:
        otros = sesion.scalars(
            select(Propuesta)
            .where(
                Propuesta.id != propuesta.id,
                Propuesta.estado.in_(["pendiente", "en_revision"]),
                or_(*condiciones),
            )
            .order_by(Propuesta.id)
        )
        resultado.extend({"tipo": "propuesta", "id": str(p.id)} for p in otros)
    return resultado


def _candidato(sesion, propuesta):
    encontrados = duplicados(sesion, propuesta)
    propuesta.candidato_duplicado_id = next(
        (uuid.UUID(d["id"]) for d in encontrados if d["tipo"] == "activo"), None
    )
    return encontrados


@transaccional
def crear(sesion, *, datos, contexto, ip):
    propuesta = Propuesta(
        id=uuid.uuid4(),
        categoria_id=datos.categoria_id,
        datos=datos.datos.model_dump(mode="json"),
        creado_por=contexto.usuario.id,
        estado="pendiente",
        revision_campos={},
    )
    sesion.add(propuesta)
    _candidato(sesion, propuesta)
    _auditar(
        sesion,
        propuesta,
        contexto,
        ip,
        "propuesta_creada",
        {
            "datos": propuesta.datos,
            "categoria_id": str(propuesta.categoria_id) if propuesta.categoria_id else None,
        },
    )
    return propuesta


@transaccional
def guardar(sesion, *, propuesta_id, datos, contexto, ip):
    propuesta = obtener(sesion, propuesta_id, bloquear=True)
    _editable(propuesta)
    anteriores = _valores(propuesta.categoria_id, propuesta.datos)
    nuevos = _valores(datos.categoria_id, datos.datos.model_dump(mode="json"))
    cambios = {
        c
        for c in anteriores.keys() | nuevos.keys()
        if c not in anteriores
        or c not in nuevos
        or json.dumps(anteriores[c], sort_keys=True) != json.dumps(nuevos[c], sort_keys=True)
    }
    if "categoria_id" in cambios:
        cambios.update(
            c for c in propuesta.revision_campos if c == "atributos" or c.startswith("atributos.")
        )
    propuesta.revision_campos = {
        c: r for c, r in propuesta.revision_campos.items() if c not in cambios
    }
    propuesta.categoria_id = datos.categoria_id
    propuesta.datos = datos.datos.model_dump(mode="json")
    if propuesta.origen == "ocr" and cambios:
        cambios_confianza = set(cambios)
        if "categoria_id" in cambios:
            cambios_confianza.update(
                clave
                for clave in propuesta.confianzas_campos
                if clave == "atributos" or clave.startswith("atributos.")
            )
        propuesta.confianzas_campos = {
            clave: valor
            for clave, valor in propuesta.confianzas_campos.items()
            if clave not in cambios_confianza
        }
    if cambios:
        propuesta.revisado_por = None
        propuesta.revisado_en = None
    propuesta.actualizado_en = utcnow()
    _candidato(sesion, propuesta)
    _auditar(
        sesion,
        propuesta,
        contexto,
        ip,
        "propuesta_actualizada",
        {
            "cambios": {
                c: {"antes": anteriores.get(c), "despues": nuevos.get(c)} for c in sorted(cambios)
            }
        },
    )
    return propuesta


@transaccional
def revisar(sesion, *, propuesta_id, datos, contexto, ip):
    propuesta = obtener(sesion, propuesta_id, bloquear=True)
    _editable(propuesta)
    valores = _valores(propuesta.categoria_id, propuesta.datos)
    if any(c not in valores for c in datos.campos) or len(set(datos.campos)) != len(datos.campos):
        raise ValidacionError(detail="Campos de revision desconocidos o repetidos")
    previo = propuesta.estado
    revisiones = {} if previo == "duplicada" else dict(propuesta.revision_campos)
    ahora = utcnow()
    for campo in datos.campos:
        revisiones[campo] = {
            "revisado_por": str(contexto.usuario.id),
            "revisado_en": ahora.isoformat(),
        }
    propuesta.estado = "en_revision"
    propuesta.revision_campos = revisiones
    propuesta.revisado_por = contexto.usuario.id
    propuesta.revisado_en = ahora
    propuesta.actualizado_en = ahora
    propuesta.activo_vinculado_id = None
    propuesta.justificacion_vinculacion = None
    _auditar(
        sesion,
        propuesta,
        contexto,
        ip,
        "propuesta_revisada",
        {
            "estado_anterior": previo,
            "campos": datos.campos,
            "valores": {c: valores[c] for c in datos.campos},
        },
    )
    return propuesta


def _revision_explicita(propuesta):
    _editable(propuesta)
    if propuesta.estado != "en_revision" or propuesta.revisado_por is None:
        raise Conflicto("Se requiere revision humana explicita del valor actual")


@transaccional
def rechazar(sesion, *, propuesta_id, datos, contexto, ip):
    propuesta = obtener(sesion, propuesta_id, bloquear=True)
    _revision_explicita(propuesta)
    propuesta.estado = "rechazada"
    propuesta.motivo_rechazo = datos.motivo
    propuesta.revisado_por = contexto.usuario.id
    propuesta.revisado_en = utcnow()
    propuesta.actualizado_en = propuesta.revisado_en
    _auditar(sesion, propuesta, contexto, ip, "propuesta_rechazada", {"motivo": datos.motivo})
    return propuesta


@transaccional
def marcar_duplicada(sesion, *, propuesta_id, datos, contexto, ip, vincular=False):
    propuesta = obtener(sesion, propuesta_id, bloquear=True)
    _editable(propuesta)
    if vincular:
        if sesion.get(Activo, datos.activo_id) is None:
            raise NoEncontrado("El activo a vincular no existe")
        propuesta.activo_vinculado_id = datos.activo_id
        propuesta.justificacion_vinculacion = datos.justificacion
    propuesta.estado = "duplicada"
    propuesta.revisado_por = contexto.usuario.id
    propuesta.revisado_en = utcnow()
    propuesta.actualizado_en = propuesta.revisado_en
    _auditar(
        sesion,
        propuesta,
        contexto,
        ip,
        "propuesta_vinculada" if vincular else "propuesta_duplicada",
        {
            "justificacion": datos.justificacion,
            "activo_id": str(propuesta.activo_vinculado_id)
            if propuesta.activo_vinculado_id
            else None,
        },
    )
    return propuesta


@transaccional
def aprobar(sesion, *, propuesta_ids, datos, contexto, ip, lote=False):
    if len(set(propuesta_ids)) != len(propuesta_ids):
        raise ValidacionError(detail="Las propuestas del lote no pueden repetirse")
    if datos.forzar and not (datos.justificacion and datos.justificacion.strip()):
        raise ValidacionError(detail="Forzar requiere justificacion no vacia")
    if not datos.forzar and datos.justificacion is not None:
        raise ValidacionError(detail="La justificacion de forzado requiere forzar=true")
    # Orden comun evita inversion de bloqueos entre lotes y serializa sus decisiones.
    sesion.execute(text("SELECT pg_advisory_xact_lock(781234501)"))
    propuestas = [obtener(sesion, pid, bloquear=True) for pid in sorted(propuesta_ids)]
    categorias = sorted({p.categoria_id for p in propuestas if p.categoria_id})
    for categoria_id in categorias:
        sesion.scalar(select(Categoria).where(Categoria.id == categoria_id).with_for_update())
    lote_id = uuid.uuid4() if lote else None
    for propuesta in propuestas:
        _revision_explicita(propuesta)
        if not propuesta.revision_campos.keys() >= CRITICOS:
            raise Conflicto("Serial, numero_factura y valor_compra requieren revision por campo")
        try:
            entrada = ActivoCrear.model_validate(
                {
                    "categoria_id": propuesta.categoria_id,
                    **{k: v for k, v in propuesta.datos.items() if k != "codigo_interno"},
                }
            )
        except ValidationError as exc:
            raise ValidacionError(errors=errores_validacion(exc.errors())) from exc
        cat = sesion.get(Categoria, entrada.categoria_id)
        if cat is None:
            raise NoEncontrado("La categoria no existe")
        validar_atributos_dinamicos(cat.esquema_campos, entrada.atributos, es_creacion=True)
        encontrados = _candidato(sesion, propuesta)
        if encontrados and not datos.forzar:
            raise Conflicto(
                "Posibles duplicados: vincule, marque duplicada o fuerce con justificacion"
            )
        # Una referencia a codigo existente es una unicidad dura, aun si se fuerza.
        codigo = propuesta.datos.get("codigo_interno")
        if codigo and sesion.scalar(select(Activo.id).where(Activo.codigo_interno == codigo)):
            raise Conflicto("El codigo interno ya existe; forzar no permite duplicarlo")
        activo = activo_repo.crear_activo(
            sesion,
            **entrada.model_dump(),
            creado_por=contexto.usuario.id,
            actor_correo=contexto.usuario.correo,
            ip=ip,
        )
        propuesta.estado = "aprobada"
        propuesta.activo_creado_id = activo.id
        propuesta.forzado = datos.forzar
        propuesta.justificacion_forzado = datos.justificacion.strip() if datos.forzar else None
        propuesta.lote_aprobacion_id = lote_id
        propuesta.revisado_por = contexto.usuario.id
        propuesta.revisado_en = utcnow()
        propuesta.actualizado_en = propuesta.revisado_en
        detalle = {
            "activo_id": str(activo.id),
            "lote_aprobacion_id": str(lote_id) if lote_id else None,
        }
        if datos.forzar:
            _auditar(
                sesion,
                propuesta,
                contexto,
                ip,
                "propuesta_forzada",
                {
                    **detalle,
                    "justificacion": propuesta.justificacion_forzado,
                    "duplicados": encontrados,
                },
            )
        _auditar(sesion, propuesta, contexto, ip, "propuesta_aprobada", detalle)
    return propuestas, lote_id
