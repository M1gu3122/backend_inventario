"""Logica de autenticacion, bloqueo temporal y ciclo de vida de la sesion.

Politica de bloqueo (docs/ACUERDOS-IMPLEMENTACION.md y propuesta v0.4):
cinco fallos consecutivos elegibles en una ventana movil de 15 minutos;
bloqueo fijo de 15 minutos desde el quinto; los intentos durante el bloqueo
no lo extienden; un exito reinicia la racha.
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.config.security import (
    crear_access_token,
    generar_refresh_token,
    hash_refresh_token,
    normalizar_correo,
    verificar_password,
    verificar_password_ficticio,
)
from app.config.settings import get_settings
from app.core.clock import utcnow
from app.core.permissions import ordenar_roles
from app.exceptions.errors import CredencialesInvalidas, CuentaBloqueada, SesionInvalida
from app.models.usuario import Usuario
from app.repositories import audit_repo, intento_repo, refresh_token_repo, usuario_repo
from app.schemas.auth import SesionSalida, UsuarioSalida

MAX_FALLOS = 5
VENTANA_BLOQUEO = timedelta(minutes=15)
DURACION_BLOQUEO = timedelta(minutes=15)


@dataclass(frozen=True)
class ResultadoSesion:
    usuario_id: uuid.UUID
    correo: str
    activo: bool
    roles: list[str]
    access_token: str
    refresh_token: str
    expira_refresh: datetime

    def salida(self) -> SesionSalida:
        return SesionSalida(
            access_token=self.access_token,
            token_type="bearer",
            expires_in=get_settings().access_token_expire_seconds,
            user=UsuarioSalida.desde_usuario(self.usuario_id, self.correo, self.activo, self.roles),
        )


def _detalle_login(motivo: str, **extra: object) -> dict[str, object]:
    detalle: dict[str, object] = {"motivo": motivo}
    detalle.update(extra)
    return detalle


def _auditar_login_fallido(
    sesion: Session,
    *,
    correo: str,
    ahora: datetime,
    usuario: Usuario | None,
    motivo: str,
    ip: str | None,
    extra: dict[str, object] | None = None,
) -> None:
    intento_repo.crear(
        sesion,
        correo=correo,
        ocurrido_en=ahora,
        resultado="fallo",
        usuario_id=usuario.id if usuario else None,
        ip=ip,
    )
    audit_repo.registrar(
        sesion,
        accion="login_fallido",
        actor_id=usuario.id if usuario else None,
        actor_correo=correo,
        entidad_tipo="usuario" if usuario else None,
        entidad_id=usuario.id if usuario else None,
        detalle=_detalle_login(motivo, **(extra or {})),
        ip=ip,
    )


def _emitir_refresh(
    sesion: Session,
    *,
    usuario_id: uuid.UUID,
    ahora: datetime,
    ip: str | None,
    user_agent: str | None,
) -> tuple[str, datetime, uuid.UUID]:
    """Crea la fila del refresh token y devuelve (token en claro, expiracion, id)."""

    settings = get_settings()
    plano = generar_refresh_token()
    expira = ahora + timedelta(seconds=settings.refresh_token_expire_seconds)
    fila = refresh_token_repo.crear(
        sesion,
        usuario_id=usuario_id,
        hash_token=hash_refresh_token(plano),
        emitido_en=ahora,
        expira_en=expira,
        ip=ip,
        user_agent=(user_agent or "")[:512] or None,
    )
    return plano, expira, fila.id


def _resultado(
    usuario: Usuario, roles: list[str], refresh_plano: str, expira: datetime
) -> ResultadoSesion:
    return ResultadoSesion(
        usuario_id=usuario.id,
        correo=usuario.correo,
        activo=usuario.activo,
        roles=ordenar_roles(roles),
        access_token=crear_access_token(usuario.id, roles),
        refresh_token=refresh_plano,
        expira_refresh=expira,
    )


def login(
    sesion: Session,
    *,
    email: str,
    password: str,
    ip: str | None,
    user_agent: str | None,
) -> ResultadoSesion:
    correo = normalizar_correo(email)
    usuario = usuario_repo.obtener_por_correo_para_actualizar(sesion, correo)
    # El tiempo se toma despues de adquirir el bloqueo de la fila del usuario:
    # si otra peticion bloqueo la cuenta mientras se esperaba, el instante
    # anterior ya no seria valido para decidir el bloqueo ni su duracion.
    ahora = utcnow()

    if usuario is None:
        verificar_password_ficticio(password)
        _auditar_login_fallido(
            sesion, correo=correo, ahora=ahora, usuario=None, motivo="credenciales", ip=ip
        )
        sesion.commit()
        raise CredencialesInvalidas()

    if not usuario.activo:
        verificar_password(password, usuario.hash_password)
        _auditar_login_fallido(
            sesion, correo=correo, ahora=ahora, usuario=usuario, motivo="cuenta_inactiva", ip=ip
        )
        sesion.commit()
        raise CredencialesInvalidas()

    if usuario.bloqueado_hasta is not None and usuario.bloqueado_hasta > ahora:
        intento_repo.crear(
            sesion,
            correo=correo,
            ocurrido_en=ahora,
            resultado="bloqueado",
            usuario_id=usuario.id,
            ip=ip,
        )
        audit_repo.registrar(
            sesion,
            accion="login_fallido",
            actor_id=usuario.id,
            actor_correo=correo,
            entidad_tipo="usuario",
            entidad_id=usuario.id,
            detalle=_detalle_login("cuenta_bloqueada"),
            ip=ip,
        )
        sesion.commit()
        segundos = math.ceil((usuario.bloqueado_hasta - ahora).total_seconds())
        raise CuentaBloqueada(segundos)

    referencia: datetime | None = None
    if usuario.bloqueado_hasta is not None and usuario.bloqueado_hasta <= ahora:
        # El bloqueo vencio: la racha empieza de nuevo desde el desbloqueo.
        referencia = usuario.bloqueado_hasta
        usuario.fallos_consecutivos = 0

    if not verificar_password(password, usuario.hash_password):
        # Tiempo efectivo tras la verificacion: el bloqueo fijo de 15 minutos
        # se cuenta desde el quinto fallo, no desde el inicio de la peticion.
        ahora = utcnow()
        ultimo_exito = intento_repo.ultimo_exito(sesion, correo)
        if ultimo_exito is not None and (referencia is None or ultimo_exito > referencia):
            referencia = ultimo_exito
        fallos = intento_repo.contar_fallos_desde(
            sesion,
            correo=correo,
            ventana_inicio=ahora - VENTANA_BLOQUEO,
            referencia=referencia,
        )
        fallos += 1
        usuario.fallos_consecutivos = fallos
        extra: dict[str, object] = {"fallos_consecutivos": fallos}
        bloqueado_hasta: datetime | None = None
        if fallos >= MAX_FALLOS:
            bloqueado_hasta = ahora + DURACION_BLOQUEO
            usuario.bloqueado_hasta = bloqueado_hasta
            extra["bloqueado_hasta"] = bloqueado_hasta.isoformat()
        _auditar_login_fallido(
            sesion,
            correo=correo,
            ahora=ahora,
            usuario=usuario,
            motivo="credenciales",
            ip=ip,
            extra=extra,
        )
        # El intento y su auditoria se confirman antes de responder el 429:
        # un bloqueo no debe perder el registro del fallo que lo provoco.
        sesion.commit()
        if bloqueado_hasta is not None:
            raise CuentaBloqueada(math.ceil((bloqueado_hasta - ahora).total_seconds()))
        raise CredencialesInvalidas()

    usuario.fallos_consecutivos = 0
    usuario.bloqueado_hasta = None
    usuario.ultimo_acceso = ahora
    intento_repo.crear(
        sesion,
        correo=correo,
        ocurrido_en=ahora,
        resultado="exito",
        usuario_id=usuario.id,
        ip=ip,
    )
    roles = usuario_repo.roles_vigentes(sesion, usuario.id)
    refresh_plano, expira, _ = _emitir_refresh(
        sesion, usuario_id=usuario.id, ahora=ahora, ip=ip, user_agent=user_agent
    )
    audit_repo.registrar(
        sesion,
        accion="login_exitoso",
        actor_id=usuario.id,
        actor_correo=correo,
        entidad_tipo="usuario",
        entidad_id=usuario.id,
        detalle={"roles": ordenar_roles(roles)},
        ip=ip,
    )
    sesion.commit()
    return _resultado(usuario, roles, refresh_plano, expira)


def refrescar(
    sesion: Session,
    *,
    token_plano: str | None,
    ip: str | None,
    user_agent: str | None,
) -> ResultadoSesion:
    if not token_plano:
        raise SesionInvalida("No se recibio la cookie de refresco")
    token = refresh_token_repo.obtener_por_hash_para_actualizar(
        sesion, hash_refresh_token(token_plano)
    )
    if token is None:
        sesion.rollback()
        raise SesionInvalida("El token de refresco no es valido")

    usuario = usuario_repo.obtener_por_id_para_actualizar(sesion, token.usuario_id)
    if usuario is None or not usuario.activo:
        sesion.rollback()
        raise SesionInvalida("El token de refresco no es valido")

    # Vigencia calculada con los bloqueos ya adquiridos (token y usuario): si
    # la peticion espero a otra rotacion, un instante previo podria aceptar un
    # token vencido o revocado durante la espera.
    ahora = utcnow()
    if token.revocado_en is not None or token.expira_en <= ahora:
        sesion.rollback()
        raise SesionInvalida("El token de refresco no es valido")

    roles = usuario_repo.roles_vigentes(sesion, usuario.id)
    refresh_plano, expira, sucesor_id = _emitir_refresh(
        sesion, usuario_id=usuario.id, ahora=ahora, ip=ip, user_agent=user_agent
    )
    refresh_token_repo.revocar(token, ahora=ahora)
    refresh_token_repo.marcar_sucesor(token, sucesor_id)
    audit_repo.registrar(
        sesion,
        accion="refresh_rotado",
        actor_id=usuario.id,
        actor_correo=usuario.correo,
        entidad_tipo="usuario",
        entidad_id=usuario.id,
        detalle={"token_revocado_id": str(token.id), "token_nuevo_id": str(sucesor_id)},
        ip=ip,
    )
    sesion.commit()
    return _resultado(usuario, roles, refresh_plano, expira)


def cerrar_sesion(sesion: Session, *, token_plano: str | None, ip: str | None) -> bool:
    """Revoca el refresh presentado. Idempotente: sin cookie devuelve False."""

    if not token_plano:
        return False
    token = refresh_token_repo.obtener_por_hash_para_actualizar(
        sesion, hash_refresh_token(token_plano)
    )
    ahora = utcnow()
    if token is None:
        sesion.rollback()
        return False
    if token.revocado_en is not None:
        sesion.rollback()
        return False
    refresh_token_repo.revocar(token, ahora=ahora)
    audit_repo.registrar(
        sesion,
        accion="logout",
        actor_id=token.usuario_id,
        entidad_tipo="refresh_token",
        entidad_id=token.id,
        detalle={"resultado": "revocado"},
        ip=ip,
    )
    sesion.commit()
    return True
