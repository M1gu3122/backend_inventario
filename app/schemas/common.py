"""Esquemas Pydantic compartidos."""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

_PATRON_CORREO = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class Pagina[T](BaseModel):
    """Coleccion paginada del contrato B1."""

    items: list[T]
    total: int
    offset: int
    limit: int


def validar_correo(valor: str) -> str:
    """Valida y normaliza un correo a minusculas sin dependencias externas."""

    normalizado = valor.strip().lower()
    if len(normalizado) > 254 or not _PATRON_CORREO.match(normalizado):
        raise ValueError("El correo no es valido")
    return normalizado


class ErrorCampo(BaseModel):
    field: str
    message: str


class ProblemDetail(BaseModel):
    """Cuerpo RFC 7807 documentado en OpenAPI."""

    model_config = ConfigDict(extra="allow")

    type: str = "about:blank"
    title: str
    status: int
    detail: str
    instance: str
    code: str
    errors: list[ErrorCampo] | None = None


class MensajeSalida(BaseModel):
    detail: str = Field(examples=["Operacion completada"])


def problem_example(status: int, code: str, title: str, detail: str) -> dict[str, Any]:
    return {
        "application/problem+json": {
            "example": {
                "type": "about:blank",
                "title": title,
                "status": status,
                "detail": detail,
                "instance": "/api/v1/auth/login",
                "code": code,
            }
        }
    }
