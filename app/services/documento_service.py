"""Consulta de documentos y cola persistente para reprocesar OCR fallido."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.clock import utcnow
from app.exceptions.errors import Conflicto, NoEncontrado
from app.models.documento import Documento
from app.repositories import audit_repo

if TYPE_CHECKING:
    from app.core.deps import ContextoUsuario


def listar(
    sesion: Session,
    *,
    estado: str | None,
    tipo: str | None,
    offset: int,
    limit: int,
) -> tuple[list[Documento], int]:
    filtros = []
    if estado is not None:
        filtros.append(Documento.estado == estado)
    if tipo is not None:
        filtros.append(Documento.tipo == tipo)
    total = sesion.scalar(select(func.count()).select_from(Documento).where(*filtros)) or 0
    items = list(
        sesion.scalars(
            select(Documento)
            .where(*filtros)
            .order_by(Documento.creado_en.desc(), Documento.id)
            .offset(offset)
            .limit(limit)
        )
    )
    return items, total


def obtener(sesion: Session, documento_id: uuid.UUID) -> Documento:
    documento = sesion.scalar(
        select(Documento)
        .options(selectinload(Documento.propuestas))
        .where(Documento.id == documento_id)
    )
    if documento is None:
        raise NoEncontrado("El documento no existe")
    return documento


def reprocesar(
    sesion: Session,
    *,
    documento_id: uuid.UUID,
    contexto: ContextoUsuario,
    ip: str | None,
) -> Documento:
    try:
        documento = sesion.scalar(
            select(Documento)
            .where(Documento.id == documento_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if documento is None:
            raise NoEncontrado("El documento no existe")
        if documento.estado != "error":
            raise Conflicto("Solo se pueden reprocesar documentos con error")

        documento.estado = "pendiente"
        documento.error = None
        documento.procesando_en = None
        documento.procesado_en = None
        documento.actualizado_en = utcnow()
        audit_repo.registrar(
            sesion,
            accion="documento_reintento",
            actor_id=contexto.usuario.id,
            actor_correo=contexto.usuario.correo,
            entidad_tipo="documento",
            entidad_id=documento.id,
            detalle={"intentos_previos": documento.intentos},
            ip=ip,
        )
        sesion.commit()
        return documento
    except Exception:
        sesion.rollback()
        raise
