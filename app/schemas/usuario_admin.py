"""Contrato de administracion de usuarios y consulta de roles (B1)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator

from app.core.constants import ROLES
from app.core.permissions import ordenar_roles
from app.schemas.common import validar_correo


def _strip_if_str(valor: str) -> str:
    """Strip whitespace from string if it's a string."""
    if isinstance(valor, str):
        return valor.strip()
    return valor


StripStr = Annotated[str, BeforeValidator(_strip_if_str)]


class _Entrada(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _roles_validos(valor: list[str]) -> list[str]:
    if not valor:
        raise ValueError("Se requiere al menos un rol")
    if len(set(valor)) != len(valor):
        raise ValueError("No se permiten roles repetidos")
    desconocidos = sorted(set(valor) - set(ROLES))
    if desconocidos:
        raise ValueError(f"Roles desconocidos: {', '.join(desconocidos)}")
    return ordenar_roles(valor)


class UsuarioCrear(_Entrada):
    correo: StripStr = Field(min_length=3, max_length=254)
    nombre_completo: StripStr = Field(min_length=1, max_length=255)
    # Password sin strip para preservar espacios iniciales/finales
    password: str = Field(min_length=8, max_length=256)
    roles: list[str] = Field(min_length=1)

    @field_validator("correo")
    @classmethod
    def _correo_valido(cls, valor: str) -> str:
        return validar_correo(valor)

    @field_validator("roles")
    @classmethod
    def _roles(cls, valor: list[str]) -> list[str]:
        return _roles_validos(valor)


class UsuarioActualizar(_Entrada):
    correo: StripStr = Field(min_length=3, max_length=254)
    nombre_completo: StripStr = Field(min_length=1, max_length=255)
    activo: bool
    roles: list[str] = Field(min_length=1)

    @field_validator("correo")
    @classmethod
    def _correo_valido(cls, valor: str) -> str:
        return validar_correo(valor)

    @field_validator("roles")
    @classmethod
    def _roles(cls, valor: list[str]) -> list[str]:
        return _roles_validos(valor)


class UsuarioAdminSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    correo: str
    nombre_completo: str
    activo: bool
    roles: list[str]
    creado_en: datetime
    actualizado_en: datetime

    @classmethod
    def desde(cls, usuario, roles: list[str]) -> UsuarioAdminSalida:
        return cls(
            id=usuario.id,
            correo=usuario.correo,
            nombre_completo=usuario.nombre_completo,
            activo=usuario.activo,
            roles=ordenar_roles(roles),
            creado_en=usuario.creado_en,
            actualizado_en=usuario.actualizado_en,
        )


class RolSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    codigo: str
    nombre: str
    descripcion: str | None
