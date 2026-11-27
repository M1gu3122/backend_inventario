"""Consultas de perfil y roles vigentes de un usuario autenticado."""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.core.permissions import ordenar_roles
from app.models.usuario import Usuario
from app.repositories import usuario_repo
from app.schemas.auth import UsuarioSalida


def obtener_usuario(sesion: Session, usuario_id: uuid.UUID) -> Usuario | None:
    return usuario_repo.obtener_por_id(sesion, usuario_id)


def roles_vigentes(sesion: Session, usuario: Usuario) -> list[str]:
    return ordenar_roles(usuario_repo.roles_vigentes(sesion, usuario.id))


def perfil(sesion: Session, usuario: Usuario) -> UsuarioSalida:
    return UsuarioSalida.desde_usuario(
        usuario.id,
        usuario.correo,
        usuario.activo,
        roles_vigentes(sesion, usuario),
    )
