"""Utilidades compartidas por las pruebas HTTP."""

from __future__ import annotations

from typing import Any

import httpx

ORIGEN = "http://localhost:5173"
ORIGEN_ALT = "http://localhost:3000"
PASSWORD_PRUEBA = "Contrasena-Prueba-2026"


async def iniciar_sesion(
    cliente: httpx.AsyncClient,
    correo: str,
    password: str,
    *,
    origen: str = ORIGEN,
) -> httpx.Response:
    return await cliente.post(
        "/api/v1/auth/login",
        json={"email": correo, "password": password},
        headers={"Origin": origen},
    )


async def sesion_valida(
    cliente: httpx.AsyncClient, correo: str, password: str
) -> tuple[dict[str, Any], str, str]:
    respuesta = await iniciar_sesion(cliente, correo, password)
    assert respuesta.status_code == 200, respuesta.text
    cuerpo = respuesta.json()
    refresh = respuesta.cookies.get("refresh_token")
    assert refresh
    return cuerpo, cuerpo["access_token"], refresh


def autorizacion(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def sesion_de(
    cliente: httpx.AsyncClient,
    crear_usuario,
    correo: str,
    roles: tuple[str, ...] = ("admin",),
    *,
    password: str = PASSWORD_PRUEBA,
) -> tuple[dict[str, Any], str, str]:
    """Crea el usuario, inicia sesion y devuelve (usuario, access, refresh)."""

    usuario = crear_usuario(correo, roles=roles, password=password)
    cuerpo, access, refresh = await sesion_valida(cliente, correo, password)
    return usuario, access, refresh


async def token_refrescado(
    cliente: httpx.AsyncClient, refresh: str, *, origen: str = ORIGEN
) -> httpx.Response:
    return await cliente.post(
        "/api/v1/auth/refresh",
        headers={"Origin": origen, "Cookie": f"refresh_token={refresh}"},
    )
