"""Consultas de usuarios y de sus roles vigentes."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models.rol import Rol, UsuarioRol
from app.models.usuario import Usuario


def obtener_por_correo_para_actualizar(sesion: Session, correo: str) -> Usuario | None:
    """Bloquea la fila del usuario durante el login (ventana de bloqueo atomica)."""

    stmt = select(Usuario).where(func.lower(func.btrim(Usuario.correo)) == correo).with_for_update()
    return sesion.scalars(stmt).one_or_none()


def obtener_por_id(sesion: Session, usuario_id: uuid.UUID) -> Usuario | None:
    return sesion.get(Usuario, usuario_id)


def obtener_por_id_para_actualizar(sesion: Session, usuario_id: uuid.UUID) -> Usuario | None:
    stmt = select(Usuario).where(Usuario.id == usuario_id).with_for_update()
    return sesion.scalars(stmt).one_or_none()


def roles_vigentes(sesion: Session, usuario_id: uuid.UUID) -> list[str]:
    stmt = (
        select(Rol.codigo)
        .join(UsuarioRol, UsuarioRol.rol_id == Rol.id)
        .where(UsuarioRol.usuario_id == usuario_id, UsuarioRol.revocado_en.is_(None))
    )
    return list(sesion.scalars(stmt))


def obtener_rol_por_codigo(sesion: Session, codigo: str) -> Rol | None:
    return sesion.scalars(select(Rol).where(Rol.codigo == codigo)).one_or_none()


def crear_rol(sesion: Session, *, codigo: str, nombre: str, descripcion: str | None = None) -> Rol:
    rol = Rol(codigo=codigo, nombre=nombre, descripcion=descripcion)
    sesion.add(rol)
    sesion.flush()
    return rol


def crear_usuario(
    sesion: Session,
    *,
    correo: str,
    nombre_completo: str,
    hash_password: str,
    activo: bool = True,
) -> Usuario:
    usuario = Usuario(
        correo=correo,
        nombre_completo=nombre_completo,
        hash_password=hash_password,
        activo=activo,
    )
    sesion.add(usuario)
    sesion.flush()
    return usuario


def asignar_rol(
    sesion: Session,
    *,
    usuario_id: uuid.UUID,
    rol_id: uuid.UUID,
    asignado_por: uuid.UUID | None = None,
) -> bool:
    """Asigna el rol si no esta vigente. Devuelve True si creo el vinculo."""

    vigente = sesion.scalars(
        select(UsuarioRol).where(
            UsuarioRol.usuario_id == usuario_id,
            UsuarioRol.rol_id == rol_id,
            UsuarioRol.revocado_en.is_(None),
        )
    ).one_or_none()
    if vigente is not None:
        return False
    sesion.add(UsuarioRol(usuario_id=usuario_id, rol_id=rol_id, asignado_por=asignado_por))
    sesion.flush()
    return True


def revocar_rol(
    sesion: Session,
    *,
    usuario_id: uuid.UUID,
    rol_id: uuid.UUID,
    revocado_por: uuid.UUID,
    revocado_en: datetime,
) -> int:
    """Revoca el vinculo vigente conservando el historial (sin DELETE)."""

    resultado = sesion.execute(
        update(UsuarioRol)
        .where(
            UsuarioRol.usuario_id == usuario_id,
            UsuarioRol.rol_id == rol_id,
            UsuarioRol.revocado_en.is_(None),
        )
        .values(revocado_en=revocado_en, revocado_por=revocado_por)
    )
    return int(resultado.rowcount or 0)


def contar_admins_activos(sesion: Session, *, excluir_id: uuid.UUID | None = None) -> int:
    """Cuenta usuarios activos con rol admin vigente, opcionalmente excluyendo uno."""

    consulta = (
        select(func.count(func.distinct(Usuario.id)))
        .select_from(Usuario)
        .join(UsuarioRol, UsuarioRol.usuario_id == Usuario.id)
        .join(Rol, Rol.id == UsuarioRol.rol_id)
        .where(
            Usuario.activo.is_(True),
            UsuarioRol.revocado_en.is_(None),
            Rol.codigo == "admin",
        )
    )
    if excluir_id is not None:
        consulta = consulta.where(Usuario.id != excluir_id)
    return int(sesion.scalar(consulta) or 0)
