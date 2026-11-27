"""Bloqueo 5/15/15: quinto fallo, intentos durante bloqueo, reinicio y exito."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from tests.helpers import iniciar_sesion, sesion_valida

PASSWORD = "Contrasena-Prueba-2026"


async def _fallar(cliente: httpx.AsyncClient, correo: str) -> httpx.Response:
    return await iniciar_sesion(cliente, correo, "contrasena-incorrecta")


async def test_cinco_fallos_en_ventana_bloquean_quince_minutos(
    cliente: httpx.AsyncClient, crear_usuario, consulta
) -> None:
    usuario = crear_usuario("bloqueo@inventario.local", roles=("tecnico",))
    for numero in range(1, 6):
        respuesta = await _fallar(cliente, "bloqueo@inventario.local")
        if numero < 5:
            assert respuesta.status_code == 401
            continue
        # El quinto fallo ya responde 429 con Retry-After y sin cookie.
        assert respuesta.status_code == 429
        assert respuesta.headers["content-type"].startswith("application/problem+json")
        assert respuesta.json()["code"] == "cuenta_bloqueada"
        assert respuesta.headers["Retry-After"] == "900"
        assert "refresh_token" not in respuesta.cookies

    fila = consulta(
        "SELECT fallos_consecutivos, bloqueado_hasta FROM usuarios WHERE id = :id",
        id=usuario["id"],
    )[0]
    assert fila.fallos_consecutivos == 5
    assert fila.bloqueado_hasta is not None

    auditoria = consulta(
        "SELECT accion, detalle FROM audit_logs WHERE accion = 'login_fallido' ORDER BY id"
    )
    assert len(auditoria) == 5
    assert auditoria[-1].detalle["bloqueado_hasta"]


async def test_intentos_durante_bloqueo_no_lo_extienden(
    cliente: httpx.AsyncClient, crear_usuario, consulta
) -> None:
    usuario = crear_usuario("bloqueado@inventario.local", roles=("admin",))
    for _ in range(5):
        await _fallar(cliente, "bloqueado@inventario.local")

    bloqueo_inicial = consulta(
        "SELECT bloqueado_hasta FROM usuarios WHERE id = :id", id=usuario["id"]
    )[0].bloqueado_hasta

    respuesta = await iniciar_sesion(cliente, "bloqueado@inventario.local", PASSWORD)
    assert respuesta.status_code == 429
    assert respuesta.headers["content-type"].startswith("application/problem+json")
    assert respuesta.json()["code"] == "cuenta_bloqueada"
    assert 1 <= int(respuesta.headers["Retry-After"]) <= 900
    assert "refresh_token" not in respuesta.cookies

    posterior = consulta(
        "SELECT bloqueado_hasta, fallos_consecutivos FROM usuarios WHERE id = :id",
        id=usuario["id"],
    )[0]
    assert posterior.bloqueado_hasta == bloqueo_inicial
    assert posterior.fallos_consecutivos == 5

    intentos = consulta(
        "SELECT resultado, count(*) AS total FROM intentos_acceso GROUP BY resultado"
    )
    por_resultado = {fila.resultado: fila.total for fila in intentos}
    assert por_resultado["fallo"] == 5
    assert por_resultado["bloqueado"] == 1

    auditoria = consulta(
        "SELECT detalle FROM audit_logs WHERE accion = 'login_fallido' ORDER BY id DESC LIMIT 1"
    )
    assert auditoria[0].detalle["motivo"] == "cuenta_bloqueada"


async def test_cinco_fallos_separados_catorce_minutos_no_bloquean(
    cliente: httpx.AsyncClient, crear_usuario, consulta, ejecutar
) -> None:
    usuario = crear_usuario("espaciado@inventario.local", roles=("tecnico",))
    for _ in range(5):
        assert (await _fallar(cliente, "espaciado@inventario.local")).status_code == 401
        ejecutar(
            "UPDATE intentos_acceso SET ocurrido_en = ocurrido_en - interval '14 minutes' "
            "WHERE lower(correo) = :correo",
            correo="espaciado@inventario.local",
        )

    fila = consulta(
        "SELECT fallos_consecutivos, bloqueado_hasta FROM usuarios WHERE id = :id",
        id=usuario["id"],
    )[0]
    assert fila.bloqueado_hasta is None
    # La racha "consecutiva" se conserva como cache, pero no alcanza 5 en ventana.
    assert fila.fallos_consecutivos == 2

    exito = await iniciar_sesion(cliente, "espaciado@inventario.local", PASSWORD)
    assert exito.status_code == 200


async def test_exito_reinicia_racha_y_no_bloquea(
    cliente: httpx.AsyncClient, crear_usuario, consulta
) -> None:
    usuario = crear_usuario("reinicio@inventario.local", roles=("tecnico",))
    for _ in range(4):
        await _fallar(cliente, "reinicio@inventario.local")

    _, token, _ = await sesion_valida(cliente, "reinicio@inventario.local", PASSWORD)
    assert token

    despues = consulta(
        "SELECT fallos_consecutivos, bloqueado_hasta FROM usuarios WHERE id = :id",
        id=usuario["id"],
    )[0]
    assert despues.fallos_consecutivos == 0
    assert despues.bloqueado_hasta is None

    # Cuatro nuevos fallos despues del exito no bloquean; el quinto si.
    for _ in range(4):
        assert (await _fallar(cliente, "reinicio@inventario.local")).status_code == 401
    sin_bloqueo = consulta(
        "SELECT fallos_consecutivos, bloqueado_hasta FROM usuarios WHERE id = :id",
        id=usuario["id"],
    )[0]
    assert sin_bloqueo.fallos_consecutivos == 4
    assert sin_bloqueo.bloqueado_hasta is None

    assert (await _fallar(cliente, "reinicio@inventario.local")).status_code == 429
    con_bloqueo = consulta(
        "SELECT fallos_consecutivos, bloqueado_hasta FROM usuarios WHERE id = :id",
        id=usuario["id"],
    )[0]
    assert con_bloqueo.fallos_consecutivos == 5
    assert con_bloqueo.bloqueado_hasta is not None


async def test_al_vencer_bloqueo_la_racha_empieza_de_nuevo(
    cliente: httpx.AsyncClient, crear_usuario, consulta, ejecutar
) -> None:
    usuario = crear_usuario("vence@inventario.local", roles=("encargado",))
    for _ in range(5):
        await _fallar(cliente, "vence@inventario.local")

    ejecutar(
        "UPDATE usuarios SET bloqueado_hasta = now() - interval '1 second' WHERE id = :id",
        id=usuario["id"],
    )
    ejecutar(
        "UPDATE intentos_acceso SET ocurrido_en = now() - interval '1 hour' "
        "WHERE lower(correo) = :correo",
        correo="vence@inventario.local",
    )

    respuesta = await iniciar_sesion(cliente, "vence@inventario.local", PASSWORD)
    assert respuesta.status_code == 200
    fila = consulta(
        "SELECT fallos_consecutivos, bloqueado_hasta FROM usuarios WHERE id = :id",
        id=usuario["id"],
    )[0]
    assert fila.fallos_consecutivos == 0
    assert fila.bloqueado_hasta is None
    ultimo = consulta("SELECT resultado FROM intentos_acceso ORDER BY id DESC LIMIT 1")[0]
    assert ultimo.resultado == "exito"


async def test_quinto_fallo_concurrente_no_extiende_el_bloqueo(
    aplicacion, cliente: httpx.AsyncClient, crear_usuario, consulta
) -> None:
    usuario = crear_usuario("borde@inventario.local", roles=("tecnico",))
    for _ in range(4):
        assert (await _fallar(cliente, "borde@inventario.local")).status_code == 401

    transporte = httpx.ASGITransport(app=aplicacion)

    async def intento(otro: httpx.AsyncClient) -> httpx.Response:
        return await _fallar(otro, "borde@inventario.local")

    async with (
        httpx.AsyncClient(transport=transporte, base_url="http://testserver") as cliente_a,
        httpx.AsyncClient(transport=transporte, base_url="http://testserver") as cliente_b,
    ):
        respuestas = await asyncio.gather(intento(cliente_a), intento(cliente_b))

    for respuesta in respuestas:
        assert respuesta.status_code == 429
        assert respuesta.json()["code"] == "cuenta_bloqueada"
        assert 1 <= int(respuesta.headers["Retry-After"]) <= 900
        assert "refresh_token" not in respuesta.cookies

    fila = consulta(
        "SELECT fallos_consecutivos, bloqueado_hasta FROM usuarios WHERE id = :id",
        id=usuario["id"],
    )[0]
    assert fila.fallos_consecutivos == 5
    assert fila.bloqueado_hasta is not None

    # El segundo intento solo observa el bloqueo: no lo extiende ni suma fallos.
    intentos = consulta(
        "SELECT resultado, count(*) AS total FROM intentos_acceso GROUP BY resultado"
    )
    por_resultado = {registro.resultado: registro.total for registro in intentos}
    assert por_resultado["fallo"] == 5
    assert por_resultado["bloqueado"] == 1

    motivos = consulta(
        "SELECT detalle->>'motivo' AS motivo FROM audit_logs "
        "WHERE accion = 'login_fallido' ORDER BY id"
    )
    assert [registro.motivo for registro in motivos][-1] == "cuenta_bloqueada"


@pytest.mark.parametrize("intentos_fallidos", [1, 2, 3, 4])
async def test_menos_de_cinco_fallos_no_bloquean(
    cliente: httpx.AsyncClient, crear_usuario, consulta, intentos_fallidos: int
) -> None:
    usuario = crear_usuario(f"pocos-{intentos_fallidos}@inventario.local", roles=("auditor",))
    for _ in range(intentos_fallidos):
        await _fallar(cliente, f"pocos-{intentos_fallidos}@inventario.local")

    fila = consulta(
        "SELECT fallos_consecutivos, bloqueado_hasta FROM usuarios WHERE id = :id",
        id=usuario["id"],
    )[0]
    assert fila.fallos_consecutivos == intentos_fallidos
    assert fila.bloqueado_hasta is None
    assert (
        await iniciar_sesion(cliente, f"pocos-{intentos_fallidos}@inventario.local", PASSWORD)
    ).status_code == 200
