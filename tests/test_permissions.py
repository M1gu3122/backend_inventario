"""Matriz de permisos y revalidacion en el backend (RN-020..RN-029)."""

from __future__ import annotations

from typing import Annotated

import httpx
import pytest
from fastapi import Depends, FastAPI

from app.core.deps import ContextoUsuario, requerir_permiso
from app.core.permissions import permisos_efectivos, tiene_permiso
from app.exceptions.handlers import registrar_manejadores
from tests.helpers import ORIGEN, autorizacion, sesion_valida


@pytest.mark.parametrize(
    ("roles", "permiso", "esperado"),
    [
        (("admin",), "usuarios:gestionar", True),
        (("admin",), "catalogos:gestionar", True),
        (("admin",), "auditoria:consultar", True),
        (("admin",), "ocr:configurar", True),
        (("admin",), "activos:crear", False),
        (("admin",), "propuestas:revisar", False),
        (("admin",), "movimientos:registrar", False),
        (("encargado",), "propuestas:revisar", True),
        (("encargado",), "activos:crear", True),
        (("encargado",), "movimientos:registrar", True),
        (("encargado",), "bajas:autorizar", True),
        (("encargado",), "usuarios:gestionar", False),
        (("encargado",), "auditoria:consultar", False),
        (("tecnico",), "movimientos:registrar", True),
        (("tecnico",), "activos:crear", False),
        (("tecnico",), "bajas:autorizar", False),
        (("tecnico",), "propuestas:revisar", False),
        (("auditor",), "auditoria:consultar", True),
        (("auditor",), "inventario:ver", True),
        (("auditor",), "movimientos:registrar", False),
        (("admin", "encargado"), "activos:crear", True),
        (("tecnico", "auditor"), "auditoria:consultar", True),
        (("tecnico", "auditor"), "movimientos:registrar", True),
    ],
)
def test_matriz_de_permisos(roles: tuple[str, ...], permiso: str, esperado: bool) -> None:
    assert tiene_permiso(roles, permiso) is esperado


def test_permiso_desconocido_falla() -> None:
    with pytest.raises(ValueError):
        tiene_permiso(("admin",), "permiso:inventado")


def test_permisos_efectivos_acumulan() -> None:
    permisos = permisos_efectivos(("admin", "encargado"))
    assert "usuarios:gestionar" in permisos
    assert "activos:crear" in permisos
    assert "movimientos:registrar" in permisos


@pytest.fixture
def app_protegida() -> FastAPI:
    app = FastAPI()
    registrar_manejadores(app)

    @app.get("/protegido-usuarios")
    def protegido_usuarios(
        contexto: Annotated[ContextoUsuario, Depends(requerir_permiso("usuarios:gestionar"))],
    ) -> dict:
        return {"roles": contexto.roles}

    @app.get("/protegido-activos")
    def protegido_activos(
        contexto: Annotated[ContextoUsuario, Depends(requerir_permiso("activos:crear"))],
    ) -> dict:
        return {"roles": contexto.roles}

    return app


@pytest.fixture
async def cliente_protegido(app_protegida: FastAPI):
    transporte = httpx.ASGITransport(app=app_protegida)
    async with httpx.AsyncClient(transport=transporte, base_url="http://testserver") as http:
        yield http


async def test_admin_puede_gestionar_usuarios(
    cliente_protegido: httpx.AsyncClient, cliente: httpx.AsyncClient, crear_usuario
) -> None:
    crear_usuario("admin-protegido@inventario.local", roles=("admin",))
    _, token, _ = await sesion_valida(
        cliente, "admin-protegido@inventario.local", "Contrasena-Prueba-2026"
    )
    respuesta = await cliente_protegido.get("/protegido-usuarios", headers=autorizacion(token))
    assert respuesta.status_code == 200
    assert respuesta.json()["roles"] == ["admin"]


async def test_encargado_no_gestiona_usuarios_y_recibe_403(
    cliente_protegido: httpx.AsyncClient, cliente: httpx.AsyncClient, crear_usuario
) -> None:
    crear_usuario("encargado-protegido@inventario.local", roles=("encargado",))
    _, token, _ = await sesion_valida(
        cliente, "encargado-protegido@inventario.local", "Contrasena-Prueba-2026"
    )
    respuesta = await cliente_protegido.get("/protegido-usuarios", headers=autorizacion(token))
    assert respuesta.status_code == 403
    assert respuesta.headers["content-type"].startswith("application/problem+json")
    assert respuesta.json()["code"] == "permiso_denegado"
    assert respuesta.json()["instance"] == "/protegido-usuarios"


async def test_admin_solo_no_opera_inventario(
    cliente_protegido: httpx.AsyncClient, cliente: httpx.AsyncClient, crear_usuario
) -> None:
    crear_usuario("admin-solo@inventario.local", roles=("admin",))
    _, token, _ = await sesion_valida(
        cliente, "admin-solo@inventario.local", "Contrasena-Prueba-2026"
    )
    assert (
        await cliente_protegido.get("/protegido-activos", headers=autorizacion(token))
    ).status_code == 403


async def test_admin_mas_encargado_opera_inventario(
    cliente_protegido: httpx.AsyncClient, cliente: httpx.AsyncClient, crear_usuario
) -> None:
    crear_usuario("admin-encargado@inventario.local", roles=("admin", "encargado"))
    _, token, _ = await sesion_valida(
        cliente, "admin-encargado@inventario.local", "Contrasena-Prueba-2026"
    )
    respuesta = await cliente_protegido.get("/protegido-activos", headers=autorizacion(token))
    assert respuesta.status_code == 200


async def test_ruta_protegida_sin_token_es_401(cliente_protegido: httpx.AsyncClient) -> None:
    respuesta = await cliente_protegido.get("/protegido-usuarios")
    assert respuesta.status_code == 401


async def test_token_de_usuario_desactivado_es_rechazado(
    cliente_protegido: httpx.AsyncClient,
    cliente: httpx.AsyncClient,
    crear_usuario,
    ejecutar,
) -> None:
    usuario = crear_usuario("desactivado@inventario.local", roles=("admin",))
    _, token, _ = await sesion_valida(
        cliente, "desactivado@inventario.local", "Contrasena-Prueba-2026"
    )
    ejecutar("UPDATE usuarios SET activo = false WHERE id = :id", id=usuario["id"])

    assert (await cliente.get("/api/v1/auth/me", headers=autorizacion(token))).status_code == 401
    assert (
        await cliente_protegido.get("/protegido-usuarios", headers=autorizacion(token))
    ).status_code == 401


async def test_roles_revocados_se_revalidan_en_la_api(
    cliente_protegido: httpx.AsyncClient,
    cliente: httpx.AsyncClient,
    crear_usuario,
    ejecutar,
) -> None:
    usuario = crear_usuario("rol-revocado@inventario.local", roles=("admin",))
    _, token, _ = await sesion_valida(
        cliente, "rol-revocado@inventario.local", "Contrasena-Prueba-2026"
    )
    assert (
        await cliente_protegido.get("/protegido-usuarios", headers=autorizacion(token))
    ).status_code == 200

    ejecutar(
        "UPDATE usuarios_roles SET revocado_en = now(), revocado_por = :actor "
        "WHERE usuario_id = :usuario_id",
        actor=usuario["id"],
        usuario_id=usuario["id"],
    )
    respuesta = await cliente_protegido.get("/protegido-usuarios", headers=autorizacion(token))
    assert respuesta.status_code == 403
    assert respuesta.json()["code"] == "permiso_denegado"


__all__ = ["ORIGEN"]
