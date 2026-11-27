"""Repositorios: acceso a datos sin logica de negocio."""

from app.repositories import (
    activo_repo,
    audit_repo,
    intento_repo,
    licencia_repo,
    movimiento_repo,
    refresh_token_repo,
    usuario_repo,
)

__all__ = [
    "activo_repo",
    "audit_repo",
    "intento_repo",
    "licencia_repo",
    "movimiento_repo",
    "refresh_token_repo",
    "usuario_repo",
]
