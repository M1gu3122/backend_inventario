"""Administracion de usuarios y consulta de roles (B1, solo administradores).

No existe DELETE: la baja es ``PUT`` con ``activo=false``. Las respuestas nunca
incluyen contrasena ni hash.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.config.database import get_db
from app.core.deps import ContextoUsuario, ip_cliente, requerir_permiso
from app.schemas.common import Pagina, problem_example
from app.schemas.usuario_admin import (
    RolSalida,
    UsuarioActualizar,
    UsuarioAdminSalida,
    UsuarioCrear,
)
from app.services import admin_usuario_service

_ADMIN = requerir_permiso("usuarios:gestionar")
ContextoAdmin = Annotated[ContextoUsuario, Depends(_ADMIN)]
Sesion = Annotated[Session, Depends(get_db)]
Ip = Annotated[str | None, Depends(ip_cliente)]
Q = Annotated[str | None, Query(max_length=255)]
Offset = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=100)]
UsuarioId = Annotated[uuid.UUID, Path(description="Identificador UUID del usuario")]

_RESPUESTAS = {
    401: problem_example(401, "sesion_invalida", "Sesion invalida", "Falta el token de acceso"),
    403: problem_example(
        403,
        "permiso_denegado",
        "Permiso denegado",
        "El usuario no tiene el permiso requerido",
    ),
    422: problem_example(
        422, "validacion", "Solicitud invalida", "La solicitud contiene campos invalidos"
    ),
}
_RESPUESTAS_DETALLE = {
    **_RESPUESTAS,
    404: problem_example(404, "no_encontrado", "Recurso no encontrado", "El recurso no existe"),
}
_RESPUESTAS_ESCRITURA = {
    **_RESPUESTAS_DETALLE,
    409: problem_example(
        409, "conflicto", "Conflicto de estado", "Conflicto de integridad o proteccion"
    ),
}

router_usuarios = APIRouter(prefix="/api/v1/usuarios", tags=["Usuarios"])


@router_usuarios.get("", response_model=Pagina[UsuarioAdminSalida], responses=_RESPUESTAS)
async def listar_usuarios(
    contexto: ContextoAdmin,
    sesion: Sesion,
    q: Q = None,
    activo: bool | None = None,
    offset: Offset = 0,
    limit: Limit = 20,
) -> Pagina[UsuarioAdminSalida]:
    items, total = admin_usuario_service.listar(
        sesion, q=q, activo=activo, offset=offset, limit=limit
    )
    return Pagina(items=items, total=total, offset=offset, limit=limit)


@router_usuarios.get(
    "/{recurso_id}", response_model=UsuarioAdminSalida, responses=_RESPUESTAS_DETALLE
)
async def obtener_usuario(
    contexto: ContextoAdmin, sesion: Sesion, recurso_id: UsuarioId
) -> UsuarioAdminSalida:
    return admin_usuario_service.obtener(sesion, recurso_id)


@router_usuarios.post(
    "",
    response_model=UsuarioAdminSalida,
    status_code=201,
    responses=_RESPUESTAS_ESCRITURA,
)
async def crear_usuario(
    datos: UsuarioCrear,
    contexto: ContextoAdmin,
    sesion: Sesion,
    ip: Ip,
) -> UsuarioAdminSalida:
    return admin_usuario_service.crear(
        sesion,
        datos.model_dump(),
        actor_id=contexto.usuario.id,
        actor_correo=contexto.usuario.correo,
        ip=ip,
    )


@router_usuarios.put(
    "/{recurso_id}",
    response_model=UsuarioAdminSalida,
    responses=_RESPUESTAS_ESCRITURA,
)
async def actualizar_usuario(
    datos: UsuarioActualizar,
    contexto: ContextoAdmin,
    sesion: Sesion,
    recurso_id: UsuarioId,
    ip: Ip,
) -> UsuarioAdminSalida:
    return admin_usuario_service.actualizar(
        sesion,
        recurso_id,
        datos.model_dump(),
        actor_id=contexto.usuario.id,
        actor_correo=contexto.usuario.correo,
        ip=ip,
    )


router_roles = APIRouter(prefix="/api/v1/roles", tags=["Roles"])


@router_roles.get("", response_model=Pagina[RolSalida], responses=_RESPUESTAS)
async def listar_roles(
    contexto: ContextoAdmin,
    sesion: Sesion,
    offset: Offset = 0,
    limit: Limit = 20,
) -> Pagina[RolSalida]:
    items, total = admin_usuario_service.listar_roles(sesion, offset=offset, limit=limit)
    return Pagina(items=items, total=total, offset=offset, limit=limit)


Routers = (router_usuarios, router_roles)

__all__ = ["Routers"]
