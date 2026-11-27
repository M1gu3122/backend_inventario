"""Login, sesion, roles y errores RFC 7807."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta

import httpx
import jwt
import pytest

from app.config.security import hash_refresh_token
from app.config.settings import get_settings
from tests.helpers import autorizacion, iniciar_sesion, sesion_valida


async def test_login_exitoso_emite_sesion_y_cookie(
    cliente: httpx.AsyncClient, crear_usuario
) -> None:
    crear_usuario("Encargado@Inventario.Local", roles=("encargado",))
    respuesta = await iniciar_sesion(
        cliente, "encargado@inventario.local", "Contrasena-Prueba-2026"
    )

    assert respuesta.status_code == 200
    cuerpo = respuesta.json()
    assert cuerpo["token_type"] == "bearer"
    assert cuerpo["expires_in"] == 900
    assert cuerpo["user"]["email"] == "encargado@inventario.local"
    assert cuerpo["user"]["is_active"] is True
    assert cuerpo["user"]["roles"] == ["encargado"]

    galleta = respuesta.headers["set-cookie"]
    assert "refresh_token=" in galleta
    assert "HttpOnly" in galleta
    assert "Path=/api/v1/auth" in galleta
    assert "SameSite=lax" in galleta
    assert "Secure" not in galleta

    assert respuesta.cookies.get("refresh_token")
    me = await cliente.get("/api/v1/auth/me", headers=autorizacion(cuerpo["access_token"]))
    assert me.status_code == 200
    assert me.json() == {
        "id": cuerpo["user"]["id"],
        "email": "encargado@inventario.local",
        "is_active": True,
        "roles": ["encargado"],
    }


async def test_login_normaliza_correo(cliente: httpx.AsyncClient, crear_usuario) -> None:
    crear_usuario("normalizado@inventario.local", roles=("auditor",))
    respuesta = await iniciar_sesion(
        cliente, "  NORMALIZADO@Inventario.Local  ", "Contrasena-Prueba-2026"
    )
    assert respuesta.status_code == 200
    assert respuesta.json()["user"]["email"] == "normalizado@inventario.local"


async def test_contrasena_incorrecta_es_401_y_auditada(
    cliente: httpx.AsyncClient, crear_usuario, consulta
) -> None:
    usuario = crear_usuario("tecnico@inventario.local", roles=("tecnico",))
    respuesta = await iniciar_sesion(cliente, "tecnico@inventario.local", "incorrecta")

    assert respuesta.status_code == 401
    assert respuesta.headers["content-type"].startswith("application/problem+json")
    cuerpo = respuesta.json()
    assert cuerpo["type"] == "about:blank"
    assert cuerpo["title"] == "Credenciales invalidas"
    assert cuerpo["code"] == "credenciales_invalidas"
    assert cuerpo["instance"] == "/api/v1/auth/login"
    assert "refresh_token" not in respuesta.cookies
    assert "Argon2" not in respuesta.text and "hash" not in respuesta.text.lower()

    auditoria = consulta("SELECT accion, actor_id, actor_correo, detalle FROM audit_logs")
    assert len(auditoria) == 1
    assert auditoria[0].accion == "login_fallido"
    assert auditoria[0].actor_id == usuario["id"]
    assert auditoria[0].actor_correo == "tecnico@inventario.local"
    assert auditoria[0].detalle["motivo"] == "credenciales"

    intentos = consulta("SELECT resultado, usuario_id FROM intentos_acceso")
    assert [(fila.resultado, fila.usuario_id) for fila in intentos] == [("fallo", usuario["id"])]


async def test_correo_inexistente_no_revela_la_cuenta(
    cliente: httpx.AsyncClient, crear_usuario, consulta
) -> None:
    crear_usuario("existe@inventario.local", roles=("tecnico",))
    existente = await iniciar_sesion(cliente, "existe@inventario.local", "incorrecta")
    inexistente = await iniciar_sesion(cliente, "fantasma@inventario.local", "incorrecta")

    assert existente.status_code == inexistente.status_code == 401
    assert existente.json()["detail"] == inexistente.json()["detail"]
    assert existente.json()["code"] == inexistente.json()["code"]

    fila = consulta(
        "SELECT actor_id, actor_correo FROM audit_logs "
        "WHERE actor_correo = 'fantasma@inventario.local'"
    )
    assert len(fila) == 1
    assert fila[0].actor_id is None


async def test_usuario_inactivo_no_inicia_sesion(
    cliente: httpx.AsyncClient, crear_usuario, consulta
) -> None:
    crear_usuario("inactivo@inventario.local", roles=("admin",), activo=False)
    respuesta = await iniciar_sesion(cliente, "inactivo@inventario.local", "Contrasena-Prueba-2026")

    assert respuesta.status_code == 401
    assert respuesta.json()["code"] == "credenciales_invalidas"
    assert "refresh_token" not in respuesta.cookies
    motivos = consulta("SELECT detalle->>'motivo' AS motivo FROM audit_logs")
    assert motivos[0].motivo == "cuenta_inactiva"


@pytest.mark.parametrize(
    "cuerpo",
    [
        {"email": "solo-correo@inventario.local"},
        {"email": "x", "password": "123"},
        {"email": "valido@inventario.local", "password": "clave", "extra": True},
    ],
)
async def test_validacion_responde_422_rfc7807(cliente: httpx.AsyncClient, cuerpo: dict) -> None:
    respuesta = await cliente.post("/api/v1/auth/login", json=cuerpo)
    assert respuesta.status_code == 422
    assert respuesta.headers["content-type"].startswith("application/problem+json")
    datos = respuesta.json()
    assert datos["code"] == "validacion"
    assert datos["status"] == 422
    assert datos["instance"] == "/api/v1/auth/login"
    assert datos["errors"]
    for error in datos["errors"]:
        assert set(error) == {"field", "message"}


async def test_me_sin_token_es_401(cliente: httpx.AsyncClient) -> None:
    respuesta = await cliente.get("/api/v1/auth/me")
    assert respuesta.status_code == 401
    assert respuesta.json()["code"] == "sesion_invalida"


@pytest.mark.parametrize("token", ["no-es-un-jwt", ""])
async def test_me_con_token_invalido_es_401(cliente: httpx.AsyncClient, token: str) -> None:
    respuesta = await cliente.get("/api/v1/auth/me", headers=autorizacion(token))
    assert respuesta.status_code == 401


async def test_me_con_token_expirado_es_401(cliente: httpx.AsyncClient, crear_usuario) -> None:
    usuario = crear_usuario("expirado@inventario.local", roles=("admin",))
    ajustes = get_settings()
    ahora = datetime.now(UTC)
    token = jwt.encode(
        {
            "sub": str(usuario["id"]),
            "type": "access",
            "roles": ["admin"],
            "iat": ahora - timedelta(minutes=30),
            "exp": ahora - timedelta(seconds=1),
            "jti": "expirado",
        },
        ajustes.jwt_secret,
        algorithm=ajustes.jwt_algorithm,
    )
    respuesta = await cliente.get("/api/v1/auth/me", headers=autorizacion(token))
    assert respuesta.status_code == 401


async def test_roles_acumulables_en_orden_estable(
    cliente: httpx.AsyncClient, crear_usuario
) -> None:
    crear_usuario("acumula@inventario.local", roles=("auditor", "tecnico", "admin"))
    cuerpo, token, _ = await sesion_valida(
        cliente, "acumula@inventario.local", "Contrasena-Prueba-2026"
    )
    assert cuerpo["user"]["roles"] == ["admin", "tecnico", "auditor"]
    me = await cliente.get("/api/v1/auth/me", headers=autorizacion(token))
    assert me.json()["roles"] == ["admin", "tecnico", "auditor"]


async def test_refresh_token_solo_se_guarda_como_hash(
    cliente: httpx.AsyncClient, crear_usuario, consulta
) -> None:
    crear_usuario("hash@inventario.local", roles=("tecnico",))
    respuesta = await iniciar_sesion(cliente, "hash@inventario.local", "Contrasena-Prueba-2026")
    token_plano = respuesta.cookies.get("refresh_token")
    assert token_plano

    filas = consulta("SELECT hash_token FROM refresh_tokens")
    assert len(filas) == 1
    assert filas[0].hash_token == hash_refresh_token(token_plano)
    assert filas[0].hash_token == hashlib.sha256(token_plano.encode()).hexdigest()
    assert filas[0].hash_token != token_plano


async def test_me_devuelve_roles_vigentes_tras_revocar(
    cliente: httpx.AsyncClient, crear_usuario, ejecutar
) -> None:
    usuario = crear_usuario("revocado@inventario.local", roles=("admin", "auditor"))
    _, token, _ = await sesion_valida(
        cliente, "revocado@inventario.local", "Contrasena-Prueba-2026"
    )
    assert (await cliente.get("/api/v1/auth/me", headers=autorizacion(token))).json()["roles"] == [
        "admin",
        "auditor",
    ]

    ejecutar(
        "UPDATE usuarios_roles SET revocado_en = now(), revocado_por = :actor "
        "WHERE usuario_id = :usuario_id",
        actor=usuario["id"],
        usuario_id=usuario["id"],
    )
    me = await cliente.get("/api/v1/auth/me", headers=autorizacion(token))
    assert me.status_code == 200
    assert me.json()["roles"] == []
