"""Administracion de usuarios: CRUD, historial de roles y protecciones.

B1 no permite DELETE: la baja logica es ``activo=false``, revoca los refresh
vigentes y los access con JWT existente dejan de servir en la siguiente
peticion porque la API revalida usuario activo y roles contra la base.

Protecciones tecnicas:
* un administrador no puede desactivarse ni quitarse su propio rol admin;
* no se puede dejar el sistema sin administradores activos. Un advisory lock
  transaccional serializa las comprobaciones concurrentes.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import case, func, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config.security import hash_password, normalizar_correo
from app.core.clock import utcnow
from app.core.permissions import ordenar_roles
from app.exceptions.errors import Conflicto, NoEncontrado, ValidacionError
from app.models.refresh_token import RefreshToken
from app.models.rol import Rol
from app.models.usuario import Usuario
from app.repositories import audit_repo, usuario_repo
from app.schemas.usuario_admin import RolSalida, UsuarioAdminSalida

# Clave global de advisory lock para "ultimo administrador activo".
_CLAVE_ULTIMO_ADMIN = 7_362_511


def _escapar_busqueda(texto: str) -> str:
    return texto.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _snapshot(usuario: Usuario, roles: list[str]) -> dict[str, Any]:
    """Vista auditable del usuario: nunca incluye hash ni contrasena."""

    return {
        "id": str(usuario.id),
        "correo": usuario.correo,
        "nombre_completo": usuario.nombre_completo,
        "activo": usuario.activo,
        "roles": ordenar_roles(roles),
        "creado_en": usuario.creado_en.isoformat() if usuario.creado_en else None,
        "actualizado_en": (usuario.actualizado_en.isoformat() if usuario.actualizado_en else None),
    }


def _roles_disponibles(sesion: Session, codigos: list[str]) -> dict[str, Rol]:
    consulta = select(Rol).where(Rol.codigo.in_(codigos))
    roles = {rol.codigo: rol for rol in sesion.scalars(consulta)}
    faltantes = sorted(set(codigos) - set(roles))
    if faltantes:
        raise ValidacionError(
            errors=[
                {
                    "field": "roles",
                    "message": f"Roles desconocidos: {', '.join(faltantes)}",
                }
            ]
        )
    return roles


def _verificar_correo_unico(
    sesion: Session, correo: str, *, excluir_id: uuid.UUID | None = None
) -> None:
    consulta = select(Usuario.id).where(func.lower(func.btrim(Usuario.correo)) == correo)
    if excluir_id is not None:
        consulta = consulta.where(Usuario.id != excluir_id)
    if sesion.scalar(consulta) is not None:
        raise Conflicto("Ya existe un usuario con ese correo")


def _auditar_roles(
    sesion: Session,
    *,
    usuario: Usuario,
    codigos: list[str],
    accion: str,
    actor_id: uuid.UUID,
    actor_correo: str,
    ip: str | None,
) -> None:
    for codigo in codigos:
        audit_repo.registrar(
            sesion,
            accion=accion,
            actor_id=actor_id,
            actor_correo=actor_correo,
            entidad_tipo="usuario",
            entidad_id=usuario.id,
            detalle={"rol": codigo, "correo": usuario.correo},
            ip=ip,
        )


def listar(
    sesion: Session,
    *,
    q: str | None,
    activo: bool | None,
    offset: int,
    limit: int,
) -> tuple[list[UsuarioAdminSalida], int]:
    filtros: list[Any] = []
    if q:
        patron = f"%{_escapar_busqueda(q)}%"
        filtros.append(
            or_(
                Usuario.correo.ilike(patron, escape="\\"),
                Usuario.nombre_completo.ilike(patron, escape="\\"),
            )
        )
    if activo is not None:
        filtros.append(Usuario.activo.is_(activo))
    total = sesion.scalar(select(func.count()).select_from(Usuario).where(*filtros))
    consulta = (
        select(Usuario)
        .where(*filtros)
        .order_by(Usuario.creado_en.desc(), Usuario.id.desc())
        .offset(offset)
        .limit(limit)
    )
    usuarios = list(sesion.scalars(consulta))
    return (
        [
            UsuarioAdminSalida.desde(usuario, usuario_repo.roles_vigentes(sesion, usuario.id))
            for usuario in usuarios
        ],
        int(total or 0),
    )


def obtener(sesion: Session, usuario_id: uuid.UUID) -> UsuarioAdminSalida:
    usuario = usuario_repo.obtener_por_id(sesion, usuario_id)
    if usuario is None:
        raise NoEncontrado("No existe un usuario con ese identificador")
    return UsuarioAdminSalida.desde(usuario, usuario_repo.roles_vigentes(sesion, usuario.id))


def crear(
    sesion: Session,
    datos: dict[str, Any],
    *,
    actor_id: uuid.UUID,
    actor_correo: str,
    ip: str | None,
) -> UsuarioAdminSalida:
    correo = normalizar_correo(str(datos["correo"]))
    codigos = ordenar_roles(datos["roles"])
    roles = _roles_disponibles(sesion, codigos)
    _verificar_correo_unico(sesion, correo)

    usuario = Usuario(
        correo=correo,
        nombre_completo=str(datos["nombre_completo"]).strip(),
        hash_password=hash_password(str(datos["password"])),
        activo=True,
    )
    sesion.add(usuario)
    try:
        sesion.flush()
        for codigo in codigos:
            usuario_repo.asignar_rol(
                sesion,
                usuario_id=usuario.id,
                rol_id=roles[codigo].id,
                asignado_por=actor_id,
            )
        sesion.refresh(usuario)
        audit_repo.registrar(
            sesion,
            accion="usuario_creado",
            actor_id=actor_id,
            actor_correo=actor_correo,
            entidad_tipo="usuario",
            entidad_id=usuario.id,
            detalle={"origen": "api", "despues": _snapshot(usuario, codigos)},
            ip=ip,
        )
        _auditar_roles(
            sesion,
            usuario=usuario,
            codigos=codigos,
            accion="rol_asignado",
            actor_id=actor_id,
            actor_correo=actor_correo,
            ip=ip,
        )
        sesion.commit()
    except IntegrityError as exc:
        sesion.rollback()
        raise Conflicto("No fue posible crear el usuario: conflicto de integridad") from exc
    return UsuarioAdminSalida.desde(usuario, codigos)


def _revocar_refresh_vigentes(sesion: Session, usuario_id: uuid.UUID, ahora: datetime) -> int:
    resultado = sesion.execute(
        update(RefreshToken)
        .where(
            RefreshToken.usuario_id == usuario_id,
            RefreshToken.revocado_en.is_(None),
        )
        .values(revocado_en=ahora)
    )
    return int(resultado.rowcount or 0)


def actualizar(
    sesion: Session,
    usuario_id: uuid.UUID,
    datos: dict[str, Any],
    *,
    actor_id: uuid.UUID,
    actor_correo: str,
    ip: str | None,
) -> UsuarioAdminSalida:
    usuario = usuario_repo.obtener_por_id_para_actualizar(sesion, usuario_id)
    if usuario is None:
        raise NoEncontrado("No existe un usuario con ese identificador")

    roles_actuales = ordenar_roles(usuario_repo.roles_vigentes(sesion, usuario.id))
    antes = _snapshot(usuario, roles_actuales)
    correo = normalizar_correo(str(datos["correo"]))
    codigos_nuevos = ordenar_roles(datos["roles"])
    roles = _roles_disponibles(sesion, sorted(set(roles_actuales) | set(codigos_nuevos)))
    activo_nuevo = bool(datos["activo"])
    retira_admin = "admin" in roles_actuales and "admin" not in codigos_nuevos
    desactiva = usuario.activo and not activo_nuevo

    _verificar_correo_unico(sesion, correo, excluir_id=usuario.id)

    if usuario.id == actor_id:
        if desactiva:
            raise Conflicto("Un administrador no puede desactivar su propia cuenta")
        if retira_admin:
            raise Conflicto("Un administrador no puede retirarse su propio rol admin")

    if "admin" in roles_actuales and usuario.activo and (desactiva or retira_admin):
        # Serializa la comprobacion entre dos administradores que se modifican
        # mutuamente: nunca pueden quedar cero administradores activos.
        sesion.execute(text("SELECT pg_advisory_xact_lock(:clave)"), {"clave": _CLAVE_ULTIMO_ADMIN})
        if usuario_repo.contar_admins_activos(sesion, excluir_id=usuario.id) == 0:
            raise Conflicto(
                "No se puede desactivar ni retirar el rol admin al ultimo administrador activo"
            )

    ahora = utcnow()
    retirados = [codigo for codigo in roles_actuales if codigo not in codigos_nuevos]
    agregados = [codigo for codigo in codigos_nuevos if codigo not in roles_actuales]

    try:
        usuario.correo = correo
        usuario.nombre_completo = str(datos["nombre_completo"]).strip()
        usuario.activo = activo_nuevo
        usuario.actualizado_en = ahora
        for codigo in retirados:
            usuario_repo.revocar_rol(
                sesion,
                usuario_id=usuario.id,
                rol_id=roles[codigo].id,
                revocado_por=actor_id,
                revocado_en=ahora,
            )
        for codigo in agregados:
            usuario_repo.asignar_rol(
                sesion,
                usuario_id=usuario.id,
                rol_id=roles[codigo].id,
                asignado_por=actor_id,
            )
        refresh_revocados = _revocar_refresh_vigentes(sesion, usuario.id, ahora) if desactiva else 0
        sesion.flush()
        sesion.refresh(usuario)
        _auditar_roles(
            sesion,
            usuario=usuario,
            codigos=retirados,
            accion="rol_revocado",
            actor_id=actor_id,
            actor_correo=actor_correo,
            ip=ip,
        )
        _auditar_roles(
            sesion,
            usuario=usuario,
            codigos=agregados,
            accion="rol_asignado",
            actor_id=actor_id,
            actor_correo=actor_correo,
            ip=ip,
        )
        audit_repo.registrar(
            sesion,
            accion="usuario_actualizado",
            actor_id=actor_id,
            actor_correo=actor_correo,
            entidad_tipo="usuario",
            entidad_id=usuario.id,
            detalle={
                "antes": antes,
                "despues": _snapshot(usuario, codigos_nuevos),
                "refresh_revocados": refresh_revocados,
            },
            ip=ip,
        )
        sesion.commit()
    except IntegrityError as exc:
        sesion.rollback()
        raise Conflicto("No fue posible actualizar el usuario: conflicto de integridad") from exc
    return UsuarioAdminSalida.desde(usuario, codigos_nuevos)


def listar_roles(sesion: Session, *, offset: int, limit: int) -> tuple[list[RolSalida], int]:
    orden = {
        "admin": 0,
        "encargado": 1,
        "tecnico": 2,
        "auditor": 3,
    }
    total = sesion.scalar(select(func.count()).select_from(Rol))
    consulta = (
        select(Rol)
        .order_by(
            case(orden, value=Rol.codigo, else_=len(orden)),
            Rol.codigo,
        )
        .offset(offset)
        .limit(limit)
    )
    return [RolSalida.model_validate(rol) for rol in sesion.scalars(consulta)], int(total or 0)
