"""Dependencias HTTP: origen, autenticacion, permisos y datos de red."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config.database import get_db
from app.config.security import decodificar_access_token
from app.config.settings import get_settings
from app.core.net import normalizar_ip, normalizar_user_agent
from app.core.permissions import tiene_permiso
from app.exceptions.errors import OrigenInvalido, PermisoDenegado, SesionInvalida
from app.models.usuario import Usuario
from app.schemas.auth import UsuarioSalida
from app.services import usuario_service

_esquema_bearer = HTTPBearer(auto_error=False, scheme_name="BearerAuth")


@dataclass(frozen=True)
class ContextoUsuario:
    usuario: Usuario
    roles: list[str]

    def perfil(self) -> UsuarioSalida:
        return UsuarioSalida.desde_usuario(
            self.usuario.id, self.usuario.correo, self.usuario.activo, self.roles
        )


def validar_origen(request: Request) -> None:
    """Refresh y logout exigen un Origin explicito de la lista permitida (RN-035)."""

    origen = request.headers.get("origin")
    if not origen or origen not in get_settings().origenes_permitidos:
        raise OrigenInvalido()


def ip_cliente(request: Request) -> str | None:
    return normalizar_ip(request.client.host if request.client else None)


def agente_cliente(request: Request) -> str | None:
    return normalizar_user_agent(request.headers.get("user-agent"))


def usuario_autenticado(
    credenciales: Annotated[HTTPAuthorizationCredentials | None, Depends(_esquema_bearer)],
    sesion: Annotated[Session, Depends(get_db)],
) -> ContextoUsuario:
    if credenciales is None or credenciales.scheme.lower() != "bearer":
        raise SesionInvalida("Falta el token de acceso")
    try:
        payload = decodificar_access_token(credenciales.credentials)
        usuario_id = uuid.UUID(str(payload["sub"]))
    except (ValueError, KeyError) as exc:
        raise SesionInvalida("El token de acceso no es valido") from exc

    usuario = usuario_service.obtener_usuario(sesion, usuario_id)
    if usuario is None or not usuario.activo:
        raise SesionInvalida("El token de acceso no es valido")
    return ContextoUsuario(usuario=usuario, roles=usuario_service.roles_vigentes(sesion, usuario))


def requerir_permiso(permiso: str):
    """Dependencia que revalida el permiso en el backend (RN-028)."""

    def dependencia(
        contexto: Annotated[ContextoUsuario, Depends(usuario_autenticado)],
    ) -> ContextoUsuario:
        if not tiene_permiso(contexto.roles, permiso):
            raise PermisoDenegado(f"Se requiere el permiso '{permiso}'")
        return contexto

    dependencia.__name__ = f"requerir_{permiso.replace(':', '_')}"
    return dependencia


__all__ = [
    "ContextoUsuario",
    "agente_cliente",
    "ip_cliente",
    "requerir_permiso",
    "usuario_autenticado",
    "validar_origen",
]
