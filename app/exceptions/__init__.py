"""Excepciones de dominio y manejadores RFC 7807."""

from app.exceptions.errors import (
    Conflicto,
    CredencialesInvalidas,
    CuentaBloqueada,
    ErrorAplicacion,
    ErrorInterno,
    OrigenInvalido,
    PermisoDenegado,
    SesionInvalida,
    ValidacionError,
)
from app.exceptions.handlers import registrar_manejadores

__all__ = [
    "Conflicto",
    "CredencialesInvalidas",
    "CuentaBloqueada",
    "ErrorAplicacion",
    "ErrorInterno",
    "OrigenInvalido",
    "PermisoDenegado",
    "SesionInvalida",
    "ValidacionError",
    "registrar_manejadores",
]
