"""Refresh rotativo, origen, concurrencia y logout idempotente."""

from __future__ import annotations

import asyncio

import httpx

from tests.helpers import (
    ORIGEN,
    ORIGEN_ALT,
    autorizacion,
    sesion_valida,
    token_refrescado,
)


async def test_refresh_exige_origen(cliente: httpx.AsyncClient, crear_usuario) -> None:
    crear_usuario("origen@inventario.local", roles=("tecnico",))
    _, _, refresh = await sesion_valida(
        cliente, "origen@inventario.local", "Contrasena-Prueba-2026"
    )

    sin_origen = await cliente.post(
        "/api/v1/auth/refresh", headers={"Cookie": f"refresh_token={refresh}"}
    )
    assert sin_origen.status_code == 403
    assert sin_origen.json()["code"] == "origen_invalido"

    origen_ajeno = await cliente.post(
        "/api/v1/auth/refresh",
        headers={"Origin": "http://malicioso.example", "Cookie": f"refresh_token={refresh}"},
    )
    assert origen_ajeno.status_code == 403

    alterno = await token_refrescado(cliente, refresh, origen=ORIGEN_ALT)
    assert alterno.status_code == 200


async def test_refresh_sin_cookie_es_401(cliente: httpx.AsyncClient) -> None:
    respuesta = await cliente.post("/api/v1/auth/refresh", headers={"Origin": ORIGEN})
    assert respuesta.status_code == 401
    assert respuesta.json()["code"] == "sesion_invalida"


async def test_refresh_rota_y_revoca_el_anterior(
    cliente: httpx.AsyncClient, crear_usuario, consulta
) -> None:
    crear_usuario("rota@inventario.local", roles=("encargado",))
    _, _, refresh_original = await sesion_valida(
        cliente, "rota@inventario.local", "Contrasena-Prueba-2026"
    )

    respuesta = await token_refrescado(cliente, refresh_original)
    assert respuesta.status_code == 200
    cuerpo = respuesta.json()
    refresh_nuevo = respuesta.cookies.get("refresh_token")
    assert refresh_nuevo and refresh_nuevo != refresh_original
    assert cuerpo["user"]["roles"] == ["encargado"]

    me = await cliente.get("/api/v1/auth/me", headers=autorizacion(cuerpo["access_token"]))
    assert me.status_code == 200

    reuso = await token_refrescado(cliente, refresh_original)
    assert reuso.status_code == 401

    vigentes = consulta(
        "SELECT id, revocado_en, reemplazado_por_id FROM refresh_tokens ORDER BY emitido_en"
    )
    assert len(vigentes) == 2
    assert vigentes[0].revocado_en is not None
    assert vigentes[0].reemplazado_por_id == vigentes[1].id
    assert vigentes[1].revocado_en is None

    auditoria = consulta("SELECT accion FROM audit_logs ORDER BY id")
    assert [fila.accion for fila in auditoria] == ["login_exitoso", "refresh_rotado"]


async def test_refresh_concurrente_un_solo_sucesor(
    aplicacion, cliente: httpx.AsyncClient, crear_usuario, consulta
) -> None:
    usuario = crear_usuario("concurrente@inventario.local", roles=("tecnico",))
    _, _, refresh = await sesion_valida(
        cliente, "concurrente@inventario.local", "Contrasena-Prueba-2026"
    )

    transporte = httpx.ASGITransport(app=aplicacion)

    async def peticion(httpx_client: httpx.AsyncClient) -> httpx.Response:
        return await httpx_client.post(
            "/api/v1/auth/refresh",
            headers={"Origin": ORIGEN, "Cookie": f"refresh_token={refresh}"},
        )

    async with (
        httpx.AsyncClient(transport=transporte, base_url="http://testserver") as cliente_a,
        httpx.AsyncClient(transport=transporte, base_url="http://testserver") as cliente_b,
    ):
        respuestas = await asyncio.gather(
            peticion(cliente_a), peticion(cliente_b), return_exceptions=False
        )

    estados = sorted(respuesta.status_code for respuesta in respuestas)
    assert estados == [200, 401]

    activos = consulta(
        "SELECT count(*) AS total FROM refresh_tokens WHERE usuario_id = :usuario_id "
        "AND revocado_en IS NULL",
        usuario_id=usuario["id"],
    )
    assert activos[0].total == 1

    sucesores = consulta(
        "SELECT count(*) AS total FROM refresh_tokens WHERE reemplazado_por_id IS NOT NULL"
    )
    assert sucesores[0].total == 1

    ganadora = next(respuesta for respuesta in respuestas if respuesta.status_code == 200)
    nuevo_refresh = ganadora.cookies.get("refresh_token")
    assert nuevo_refresh
    me = await cliente.get("/api/v1/auth/me", headers=autorizacion(ganadora.json()["access_token"]))
    assert me.status_code == 200


async def test_refresh_de_usuario_inactivo_es_401(
    cliente: httpx.AsyncClient, crear_usuario, ejecutar
) -> None:
    usuario = crear_usuario("se-desactiva@inventario.local", roles=("admin",))
    _, _, refresh = await sesion_valida(
        cliente, "se-desactiva@inventario.local", "Contrasena-Prueba-2026"
    )
    ejecutar("UPDATE usuarios SET activo = false WHERE id = :id", id=usuario["id"])

    respuesta = await token_refrescado(cliente, refresh)
    assert respuesta.status_code == 401


async def test_refresh_expirado_es_401(cliente: httpx.AsyncClient, crear_usuario, ejecutar) -> None:
    from app.config.security import hash_refresh_token

    crear_usuario("expirado-refresh@inventario.local", roles=("tecnico",))
    _, _, refresh = await sesion_valida(
        cliente, "expirado-refresh@inventario.local", "Contrasena-Prueba-2026"
    )
    # La restriccion exige expira_en > emitido_en: se desplaza la vigencia
    # completa al pasado en lugar de violar el CHECK.
    ejecutar(
        "UPDATE refresh_tokens SET emitido_en = now() - interval '8 days', "
        "expira_en = now() - interval '7 days' WHERE hash_token = :hash",
        hash=hash_refresh_token(refresh),
    )
    respuesta = await token_refrescado(cliente, refresh)
    assert respuesta.status_code == 401


async def test_logout_revoca_y_es_idempotente(
    cliente: httpx.AsyncClient, crear_usuario, consulta
) -> None:
    crear_usuario("logout@inventario.local", roles=("tecnico",))
    _, _, refresh = await sesion_valida(
        cliente, "logout@inventario.local", "Contrasena-Prueba-2026"
    )

    primera = await cliente.post(
        "/api/v1/auth/logout",
        headers={"Origin": ORIGEN, "Cookie": f"refresh_token={refresh}"},
    )
    assert primera.status_code == 204
    assert primera.content == b""
    assert "Max-Age=0" in primera.headers["set-cookie"]
    assert "Path=/api/v1/auth" in primera.headers["set-cookie"]

    assert (await token_refrescado(cliente, refresh)).status_code == 401

    segunda = await cliente.post(
        "/api/v1/auth/logout",
        headers={"Origin": ORIGEN, "Cookie": f"refresh_token={refresh}"},
    )
    assert segunda.status_code == 204

    sin_cookie = await cliente.post("/api/v1/auth/logout", headers={"Origin": ORIGEN})
    assert sin_cookie.status_code == 204

    auditoria = consulta("SELECT accion FROM audit_logs ORDER BY id")
    assert [fila.accion for fila in auditoria] == ["login_exitoso", "logout"]


async def test_logout_exige_origen_y_no_requiere_access(
    cliente: httpx.AsyncClient, crear_usuario
) -> None:
    crear_usuario("logout-origen@inventario.local", roles=("auditor",))
    _, _, refresh = await sesion_valida(
        cliente, "logout-origen@inventario.local", "Contrasena-Prueba-2026"
    )

    without_origin = await cliente.post(
        "/api/v1/auth/logout", headers={"Cookie": f"refresh_token={refresh}"}
    )
    assert without_origin.status_code == 403

    # Sin access token en la peticion, pero con origen valido: revoca igual.
    con_origen = await cliente.post(
        "/api/v1/auth/logout",
        headers={"Origin": ORIGEN, "Cookie": f"refresh_token={refresh}"},
    )
    assert con_origen.status_code == 204


async def test_login_sin_origen_sigue_permitido(cliente: httpx.AsyncClient, crear_usuario) -> None:
    crear_usuario("login-sin-origen@inventario.local", roles=("tecnico",))
    respuesta = await cliente.post(
        "/api/v1/auth/login",
        json={"email": "login-sin-origen@inventario.local", "password": "Contrasena-Prueba-2026"},
    )
    assert respuesta.status_code == 200
