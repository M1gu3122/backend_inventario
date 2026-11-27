"""Insercion de registros append-only en ``audit_logs``."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.core.constants import ACCIONES_AUDITORIA
from app.models.audit_log import AuditLog


def registrar(
    sesion: Session,
    *,
    accion: str,
    actor_id: uuid.UUID | None = None,
    actor_correo: str | None = None,
    entidad_tipo: str | None = None,
    entidad_id: uuid.UUID | None = None,
    detalle: dict[str, Any] | None = None,
    ip: str | None = None,
) -> AuditLog:
    if accion not in ACCIONES_AUDITORIA:
        raise ValueError(f"Accion de auditoria no permitida: {accion}")
    registro = AuditLog(
        actor_id=actor_id,
        actor_correo=actor_correo,
        accion=accion,
        entidad_tipo=entidad_tipo,
        entidad_id=entidad_id,
        detalle=detalle or {},
        ip=ip,
    )
    sesion.add(registro)
    sesion.flush()
    return registro
