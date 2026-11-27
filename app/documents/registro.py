"""Registra referencias de solo lectura y las pone en la cola documental."""

from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.permissions import tiene_permiso
from app.documents.contracts import ReferenciaDocumento, TipoDocumento
from app.exceptions.errors import NoEncontrado, PermisoDenegado
from app.models.documento import Documento
from app.models.usuario import Usuario
from app.repositories import audit_repo
from app.services import usuario_service


def registrar(
    sesion: Session,
    *,
    correo: str,
    fuente: str,
    referencia: ReferenciaDocumento,
    tipo: TipoDocumento,
):
    usuario = sesion.scalar(
        select(Usuario).where(func.lower(Usuario.correo) == correo.strip().lower())
    )
    if usuario is None or not usuario.activo:
        raise NoEncontrado("La cuenta que registra el documento no está activa")
    if not tiene_permiso(usuario_service.roles_vigentes(sesion, usuario), "ocr:configurar"):
        raise PermisoDenegado("Se requiere el permiso ocr:configurar")

    documento_id = sesion.scalar(
        insert(Documento)
        .values(
            tipo=tipo.value,
            fuente=fuente,
            clave_fuente=referencia.clave,
            nombre=referencia.nombre,
            mime_type=referencia.mime_type,
            tamanio_bytes=referencia.tamanio_bytes,
            sha256=referencia.sha256,
            enlace=referencia.enlace,
            registrado_por=usuario.id,
        )
        .on_conflict_do_nothing()
        .returning(Documento.id)
    )
    if documento_id is None:
        existente = sesion.scalar(
            select(Documento.id)
            .where(
                or_(
                    (Documento.fuente == fuente) & (Documento.clave_fuente == referencia.clave),
                    Documento.sha256 == referencia.sha256,
                )
            )
            .order_by(Documento.creado_en, Documento.id)
            .limit(1)
        )
        return existente, False
    audit_repo.registrar(
        sesion,
        accion="documento_registrado",
        actor_id=usuario.id,
        actor_correo=usuario.correo,
        entidad_tipo="documento",
        entidad_id=documento_id,
        detalle={"fuente": fuente},
    )
    sesion.commit()
    return documento_id, True
