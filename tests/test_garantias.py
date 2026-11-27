"""Casos de uso y permisos de garantías de activos."""

from datetime import date, timedelta

import pytest

from tests.helpers import PASSWORD_PRUEBA, autorizacion, sesion_valida


async def _token(cliente, crear_usuario, rol):
    correo = f"{rol}@garantias.test"
    crear_usuario(correo, roles=(rol,))
    _, token, _ = await sesion_valida(cliente, correo, PASSWORD_PRUEBA)
    return autorizacion(token)


async def _activo(cliente, headers, crear_categoria, jerarquia, serial="SERIAL-GARANTIA"):
    categoria = crear_categoria("GAR")
    respuesta = await cliente.post(
        "/api/v1/activos",
        headers=headers,
        json={
            "categoria_id": str(categoria["id"]),
            "ubicacion_id": str(jerarquia["ubicacion"]["id"]),
            "marca": "Dell",
            "modelo": "Latitude",
            "serial": serial,
        },
    )
    assert respuesta.status_code == 201, respuesta.text
    return respuesta.json()


@pytest.mark.asyncio
async def test_garantias_varias_por_activo_auditoria_y_permisos(
    cliente, crear_usuario, crear_categoria, jerarquia, consulta
):
    encargado = await _token(cliente, crear_usuario, "encargado")
    tecnico = await _token(cliente, crear_usuario, "tecnico")
    activo = await _activo(cliente, encargado, crear_categoria, jerarquia)
    datos = {
        "activo_id": activo["id"],
        "proveedor": "Proveedor original",
        "vigencia_inicio": str(date.today()),
        "vigencia_fin": str(date.today() + timedelta(days=20)),
        "condiciones": "Cobertura de fábrica",
    }
    primera = await cliente.post("/api/v1/garantias", headers=encargado, json=datos)
    assert primera.status_code == 201, primera.text
    segunda = await cliente.post(
        "/api/v1/garantias",
        headers=encargado,
        json={
            **datos,
            "proveedor": "Extensión",
            "vigencia_fin": str(date.today() + timedelta(days=60)),
        },
    )
    assert segunda.status_code == 201, segunda.text
    assert primera.json()["activo_id"] == segunda.json()["activo_id"]

    listado = await cliente.get(f"/api/v1/garantias?activo_id={activo['id']}", headers=tecnico)
    assert listado.status_code == 200
    assert listado.json()["total"] == 2
    assert [item["proveedor"] for item in listado.json()["items"]] == [
        "Proveedor original",
        "Extensión",
    ]

    denegada = await cliente.post("/api/v1/garantias", headers=tecnico, json=datos)
    assert denegada.status_code == 403
    actualizada = await cliente.put(
        f"/api/v1/garantias/{primera.json()['id']}",
        headers=encargado,
        json={
            **{k: v for k, v in datos.items() if k != "activo_id"},
            "proveedor": "Proveedor actualizado",
        },
    )
    assert actualizada.status_code == 200, actualizada.text
    assert actualizada.json()["proveedor"] == "Proveedor actualizado"
    assert consulta("SELECT count(*) FROM audit_logs WHERE accion='garantia_creada'")[0][0] == 2
    assert (
        consulta("SELECT count(*) FROM audit_logs WHERE accion='garantia_actualizada'")[0][0] == 1
    )

    por_vencer = await cliente.get("/api/v1/garantias/por-vencer?dias=30", headers=tecnico)
    assert por_vencer.status_code == 200
    assert len(por_vencer.json()) == 1


@pytest.mark.asyncio
async def test_garantias_validacion_y_reportes(cliente, crear_usuario, crear_categoria, jerarquia):
    esquema = await cliente.get("/openapi.json")
    assert esquema.status_code == 200
    rutas = esquema.json()["paths"]
    assert {"get", "post"} <= rutas["/api/v1/garantias"].keys()
    assert "put" in rutas["/api/v1/garantias/{garantia_id}"]
    encargado = await _token(cliente, crear_usuario, "encargado")
    auditor = await _token(cliente, crear_usuario, "auditor")
    activo = await _activo(cliente, encargado, crear_categoria, jerarquia, "SERIAL-GARANTIA-2")
    datos = {
        "activo_id": activo["id"],
        "proveedor": "Proveedor",
        "vigencia_inicio": str(date.today()),
        "vigencia_fin": str(date.today() + timedelta(days=20)),
    }
    creada = await cliente.post("/api/v1/garantias", headers=encargado, json=datos)
    assert creada.status_code == 201, creada.text
    invalida = await cliente.post(
        "/api/v1/garantias",
        headers=encargado,
        json={
            **datos,
            "vigencia_inicio": str(date.today() + timedelta(days=3)),
            "vigencia_fin": str(date.today()),
        },
    )
    assert invalida.status_code == 422

    reporte = await cliente.get(
        "/api/v1/auditoria/reportes/garantias?por_vencer=true", headers=auditor
    )
    assert reporte.status_code == 200, reporte.text
    assert reporte.json()["total"] == 1
    assert reporte.json()["items"][0]["serial"] == "SERIAL-GARANTIA-2"
    kpis = await cliente.get("/api/v1/auditoria/reportes/kpis", headers=auditor)
    assert kpis.status_code == 200
    assert kpis.json()["garantias_vencimiento"] == {"a_30_dias": 1, "a_60_dias": 0, "a_90_dias": 0}
    notificaciones = await cliente.get("/api/v1/auditoria/notificaciones", headers=auditor)
    assert any(item["tipo"] == "garantia_por_vencer" for item in notificaciones.json())
