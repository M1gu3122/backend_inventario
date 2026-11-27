"""Contrato de autenticacion de fase 0 (claves en ingles, RN-030..RN-039)."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.permissions import ordenar_roles


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=254, examples=["encargado@inventario.local"])
    password: str = Field(min_length=1, max_length=256, examples=["Contrasena-demo-2026"])


class UsuarioSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    is_active: bool
    roles: list[str]

    @classmethod
    def desde_usuario(
        cls, usuario_id: uuid.UUID, correo: str, activo: bool, roles: list[str]
    ) -> UsuarioSalida:
        return cls(
            id=usuario_id,
            email=correo,
            is_active=activo,
            roles=ordenar_roles(roles),
        )


class SesionSalida(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int = 900
    user: UsuarioSalida
