"""Pruebas HTTP B2 para activos y sus permisos."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy.orm import Session

from tests.helpers import PASSWORD_PRUEBA, autorizacion, sesion_valida


async def _token_de_rol(cliente, crear_usuario, rol: str) -> str:
    correo = f"{rol}@activos.test"
    crear_usuario(correo, roles=(rol,))
    _, access, _ = await sesion_valida(cliente, correo, PASSWORD_PRUEBA)
    return access


def _datos_actualizacion(ubicacion_id, *, serial: str, atributos: dict | None = None) -> dict:
    return {
        "ubicacion_id": str(ubicacion_id),
        "marca": "Dell",
        "modelo": "Latitude 5440",
        "serial": serial,
        "codigo_externo": None,
        "proveedor": None,
        "numero_factura": None,
        "valor_compra": None,
        "fecha_adquisicion": None,
        "observaciones": None,
        "atributos": atributos or {"ram_gb": 16},
    }


@pytest.mark.asyncio
async def test_activos_crud_persistencia_y_permisos(
    cliente, admin, crear_usuario, crear_categoria, jerarquia
):
    """Cuatro roles leen; solo encargado crea/edita; las escrituras persisten."""
    categoria = crear_categoria(
        "CMP",
        esquema={"ram_gb": {"tipo": "numero", "requerido": True}},
    )
    ubicacion_id = jerarquia["ubicacion"]["id"]
    tokens = {
        "admin": admin["access"],
        "encargado": await _token_de_rol(cliente, crear_usuario, "encargado"),
        "tecnico": await _token_de_rol(cliente, crear_usuario, "tecnico"),
        "auditor": await _token_de_rol(cliente, crear_usuario, "auditor"),
    }
    datos = {
        "categoria_id": str(categoria["id"]),
        "ubicacion_id": str(ubicacion_id),
        "marca": " Dell ",
        "modelo": "Latitude",
        "serial": " sn-cmp-001 ",
        "valor_compra": "123456789012.34",
        "fecha_adquisicion": "2026-02-28",
        "atributos": {"ram_gb": 16},
    }

    creado = await cliente.post(
        "/api/v1/activos",
        json=datos,
        headers=autorizacion(tokens["encargado"]),
    )
    assert creado.status_code == 201, creado.text
    activo = creado.json()
    assert activo["codigo_interno"] == "TI-CMP-00001"
    assert activo["serial"] == "SN-CMP-001"
    assert activo["estado"] == "disponible"
    assert activo["valor_compra"] == "123456789012.34"
    assert activo["fecha_adquisicion"] == "2026-02-28"

    for rol, token in tokens.items():
        headers = autorizacion(token)
        lista = await cliente.get("/api/v1/activos", headers=headers)
        detalle = await cliente.get(f"/api/v1/activos/{activo['id']}", headers=headers)
        assert lista.status_code == 200
        assert any(item["id"] == activo["id"] for item in lista.json()["items"])
        assert detalle.status_code == 200

        if rol != "encargado":
            no_puede_crear = await cliente.post(
                "/api/v1/activos",
                json={**datos, "serial": f"SN-DENEGADO-{rol}"},
                headers=headers,
            )
            assert no_puede_crear.status_code == 403
            denegado = await cliente.put(
                f"/api/v1/activos/{activo['id']}",
                json=_datos_actualizacion(ubicacion_id, serial="SN-DENEGADO"),
                headers=headers,
            )
            assert denegado.status_code == 403

    actualizacion = await cliente.put(
        f"/api/v1/activos/{activo['id']}",
        json=_datos_actualizacion(ubicacion_id, serial="SN-CMP-002", atributos={"ram_gb": 32}),
        headers=autorizacion(tokens["encargado"]),
    )
    assert actualizacion.status_code == 200, actualizacion.text
    assert actualizacion.json()["serial"] == "SN-CMP-002"
    assert actualizacion.json()["atributos"] == {"ram_gb": 32}

    estado = await cliente.put(
        f"/api/v1/activos/{activo['id']}",
        json={**_datos_actualizacion(ubicacion_id, serial="SN-CMP-002"), "estado": "de baja"},
        headers=autorizacion(tokens["encargado"]),
    )
    assert estado.status_code == 422

    eliminado = await cliente.delete(
        f"/api/v1/activos/{activo['id']}",
        headers=autorizacion(tokens["encargado"]),
    )
    assert eliminado.status_code == 405


@pytest.mark.asyncio
async def test_activos_validacion_dinamica_y_conflicto_serial_atomicos(
    cliente, crear_usuario, crear_categoria, jerarquia
):
    """Errores de validación/unicidad son RFC7807 y no consumen el consecutivo."""
    categoria = crear_categoria(
        "RAM",
        esquema={"ram_gb": {"tipo": "numero", "requerido": True}},
    )
    ubicacion_id = jerarquia["ubicacion"]["id"]
    token = await _token_de_rol(cliente, crear_usuario, "encargado")
    headers = autorizacion(token)
    datos = {
        "categoria_id": str(categoria["id"]),
        "ubicacion_id": str(ubicacion_id),
        "marca": "Dell",
        "modelo": "Precision",
        "serial": "SN-RAM-001",
        "atributos": {},
    }

    faltante = await cliente.post("/api/v1/activos", json=datos, headers=headers)
    assert faltante.status_code == 422
    assert faltante.headers["content-type"].startswith("application/problem+json")

    tipo_invalido = await cliente.post(
        "/api/v1/activos",
        json={**datos, "serial": "SN-RAM-002", "atributos": {"ram_gb": "16"}},
        headers=headers,
    )
    assert tipo_invalido.status_code == 422
    assert tipo_invalido.headers["content-type"].startswith("application/problem+json")

    correcto = await cliente.post(
        "/api/v1/activos",
        json={**datos, "serial": "SN-RAM-003", "atributos": {"ram_gb": 16}},
        headers=headers,
    )
    assert correcto.status_code == 201, correcto.text
    assert correcto.json()["codigo_interno"] == "TI-RAM-00001"

    duplicado = await cliente.post(
        "/api/v1/activos",
        json={**datos, "serial": " sn-ram-003 ", "atributos": {"ram_gb": 32}},
        headers=headers,
    )
    assert duplicado.status_code == 409
    assert duplicado.headers["content-type"].startswith("application/problem+json")

    siguiente = await cliente.post(
        "/api/v1/activos",
        json={**datos, "serial": "SN-RAM-004", "atributos": {"ram_gb": 32}},
        headers=headers,
    )
    assert siguiente.status_code == 201, siguiente.text
    assert siguiente.json()["codigo_interno"] == "TI-RAM-00002"

    conflicto_edicion = await cliente.put(
        f"/api/v1/activos/{correcto.json()['id']}",
        json=_datos_actualizacion(ubicacion_id, serial="SN-RAM-004", atributos={"ram_gb": 24}),
        headers=headers,
    )
    assert conflicto_edicion.status_code == 409
    assert conflicto_edicion.headers["content-type"].startswith("application/problem+json")
    detalle = await cliente.get(f"/api/v1/activos/{correcto.json()['id']}", headers=headers)
    assert detalle.status_code == 200
    assert detalle.json()["serial"] == "SN-RAM-003"


@pytest.mark.asyncio
async def test_activos_openapi_sin_baja_ni_cambio_estado(cliente):
    """OpenAPI publica solo lectura, alta y edición para activos."""
    respuesta = await cliente.get("/openapi.json")
    assert respuesta.status_code == 200
    rutas = respuesta.json()["paths"]
    coleccion = rutas["/api/v1/activos"]
    detalle = rutas["/api/v1/activos/{activo_id}"]
    assert {"get", "post"} <= coleccion.keys()
    assert {"get", "put"} <= detalle.keys()
    assert "delete" not in coleccion
    assert "delete" not in detalle


def test_activos_codigo_concurrente_por_categoria(
    motor_app, crear_categoria, jerarquia, crear_usuario
):
    """Altas simultáneas de la misma categoría reciben códigos consecutivos únicos."""
    from app.services import activo_service

    categoria = crear_categoria("CON")
    ubicacion_id = jerarquia["ubicacion"]["id"]
    usuario_id = crear_usuario("actor-concurrencia@activos.test", roles=("admin",))["id"]
    barrera = Barrier(2)

    def crear(serial: str) -> str:
        with Session(motor_app) as sesion:
            barrera.wait(timeout=10)
            activo = activo_service.crear(
                sesion=sesion,
                usuario_id=usuario_id,
                categoria_id=categoria["id"],
                ubicacion_id=ubicacion_id,
                marca="Dell",
                modelo="OptiPlex",
                serial=serial,
            )
            return activo.codigo_interno

    with ThreadPoolExecutor(max_workers=2) as executor:
        codigos = list(executor.map(crear, ("SN-CON-001", "SN-CON-002")))
    assert set(codigos) == {"TI-CON-00001", "TI-CON-00002"}
