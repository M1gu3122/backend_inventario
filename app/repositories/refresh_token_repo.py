"""Persistencia de refresh tokens (solo hash, nunca el valor en claro)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.refresh_token import RefreshToken


def crear(
    sesion: Session,
    *,
    usuario_id: uuid.UUID,
    hash_token: str,
    emitido_en: datetime,
    expira_en: datetime,
    ip: str | None,
    user_agent: str | None,
) -> RefreshToken:
    token = RefreshToken(
        usuario_id=usuario_id,
        hash_token=hash_token,
        emitido_en=emitido_en,
        expira_en=expira_en,
        ip=ip,
        user_agent=user_agent,
    )
    sesion.add(token)
    sesion.flush()
    return token


def obtener_por_hash_para_actualizar(sesion: Session, hash_token: str) -> RefreshToken | None:
    """Bloqueo de fila: dos refresh concurrentes no pueden crear dos sucesores."""

    stmt = (
        select(RefreshToken)
        .where(RefreshToken.hash_token == hash_token)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return sesion.scalars(stmt).one_or_none()


def revocar(token: RefreshToken, *, ahora: datetime) -> None:
    token.revocado_en = ahora


def marcar_sucesor(token: RefreshToken, sucesor_id: uuid.UUID) -> None:
    token.reemplazado_por_id = sucesor_id
