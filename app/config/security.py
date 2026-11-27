"""Primitivas de seguridad: Argon2 para contrasenas y JWT/refresh para sesiones."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher

from app.config.settings import get_settings


def _password_hasher() -> PasswordHash:
    return PasswordHash((Argon2Hasher(),))


# Hash ficticio valido usado para igualar el costo de verificacion cuando el correo no existe.
_HASH_FICTICIO = _password_hasher().hash("hash-ficticio-para-tiempo-constante")


def hash_password(password: str) -> str:
    """Genera el hash Argon2 de una contrasena en claro."""

    return _password_hasher().hash(password)


def verificar_password(password: str, hash_guardado: str) -> bool:
    """Verifica una contrasena contra su hash Argon2 sin filtrar errores internos."""

    try:
        return _password_hasher().verify(password, hash_guardado)
    except Exception:  # noqa: BLE001 - un hash corrupto equivale a credencial invalida
        return False


def verificar_password_ficticio(password: str) -> bool:
    """Consume tiempo de Argon2 para correos inexistentes y siempre devuelve False."""

    verificar_password(password, _HASH_FICTICIO)
    return False


def normalizar_correo(correo: str) -> str:
    return correo.strip().lower()


def crear_access_token(usuario_id: uuid.UUID, roles: list[str]) -> str:
    settings = get_settings()
    ahora = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": str(usuario_id),
        "type": "access",
        "roles": roles,
        "iat": ahora,
        "exp": ahora + timedelta(seconds=settings.access_token_expire_seconds),
        "jti": str(uuid.uuid4()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decodificar_access_token(token: str) -> dict[str, Any]:
    """Decodifica un access token. Lanza ``ValueError`` si no es valido."""

    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["exp", "iat", "sub", "type"]},
        )
    except jwt.PyJWTError as exc:  # tipo base de PyJWT
        raise ValueError("Token de acceso invalido") from exc
    if payload.get("type") != "access":
        raise ValueError("Tipo de token invalido")
    return payload


def generar_refresh_token() -> str:
    """Token opaco de 384 bits; el valor en claro nunca se guarda en base de datos."""

    return secrets.token_urlsafe(48)


def hash_refresh_token(token: str) -> str:
    """Hash determinista para localizar el token sin almacenarlo en claro."""

    return hashlib.sha256(token.encode("utf-8")).hexdigest()
