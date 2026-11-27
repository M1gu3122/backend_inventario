"""Routers HTTP de la API."""

from app.routers import (
    activos,
    auditoria,
    auth,
    catalogos,
    documentos,
    garantias,
    health,
    importacion,
    licencias,
    movimientos,
    propuestas,
    usuarios_admin,
)

__all__ = [
    "activos",
    "auditoria",
    "auth",
    "catalogos",
    "documentos",
    "health",
    "garantias",
    "importacion",
    "licencias",
    "movimientos",
    "propuestas",
    "usuarios_admin",
]
