"""Regression gates for CSV atomicity, license seats and phase-one contracts."""

from datetime import date, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import inspect, text

from tests.helpers import PASSWORD_PRUEBA, autorizacion, sesion_valida

CSV_HEADER = "categoria_codigo,ubicacion_codigo,marca,modelo,serial\n"


@pytest.fixture
async def operador(cliente, crear_usuario, crear_categoria, jerarquia):
    usuario = crear_usuario("operador@verification.test", roles=("encargado",))
    _, token, _ = await sesion_valida(cliente, usuario["correo"], PASSWORD_PRUEBA)
    return {
        "usuario": usuario,
        "headers": autorizacion(token),
        "categoria": crear_categoria("VER"),
        "jerarquia": jerarquia,
    }


def _csv(operador, rows):
    ubicacion = operador["jerarquia"]["ubicacion"]["codigo"]
    return (CSV_HEADER + "".join(f"VER,{ubicacion},{row}\n" for row in rows)).encode()


async def _import(cliente, operador, contenido, endpoint="confirmar", **data):
    return await cliente.post(
        f"/api/v1/importacion/{endpoint}",
        files={"archivo": ("verification.csv", contenido, "text/csv")},
        data=data,
        headers=operador["headers"],
    )


async def test_csv_revalidation_rejects_changed_catalog_without_writes(
    cliente, operador, ejecutar, consulta
):
    contenido = _csv(operador, ["Dell,Latitude,REVALIDATE"])
    preview = await _import(cliente, operador, contenido, "dry-run")
    assert preview.status_code == 200
    assert preview.json()["filas_validas"] == 1
    assert consulta("SELECT count(*) FROM activos")[0][0] == 0
    ejecutar("UPDATE categorias SET activa=false WHERE id=:id", id=operador["categoria"]["id"])
    result = await _import(cliente, operador, contenido)
    assert result.status_code == 409
    assert consulta("SELECT count(*) FROM activos")[0][0] == 0
    assert consulta("SELECT count(*) FROM audit_logs WHERE accion='activo_creado'")[0][0] == 0


async def test_csv_mixed_valid_and_invalid_rows_never_partially_write(cliente, operador, consulta):
    contenido = _csv(operador, ["Dell,Latitude,VALID", ",Latitude,INVALID"])
    preview = await _import(cliente, operador, contenido, "dry-run")
    assert preview.status_code == 200
    data = preview.json()
    assert (data["filas_validas"], data["filas_invalidas"]) == (1, 1)
    assert data["detalles"][1]["numero_fila"] == 3
    assert any("marca" in error for error in data["detalles"][1]["errores"])
    assert (await _import(cliente, operador, contenido)).status_code == 409
    assert consulta("SELECT count(*) FROM activos")[0][0] == 0


async def test_csv_database_error_rolls_back_assets_counter_and_audit(cliente, operador, consulta):
    # Both rows validate independently, then the second hits the normalized unique index.
    contenido = _csv(operador, ["Dell,Latitude,DUPLICATE", "HP,EliteBook,duplicate"])
    response = await _import(cliente, operador, contenido)
    assert response.status_code == 409
    assert consulta("SELECT count(*) FROM activos")[0][0] == 0
    assert consulta("SELECT count(*) FROM contadores_activo")[0][0] == 0
    assert consulta("SELECT count(*) FROM audit_logs WHERE accion='activo_creado'")[0][0] == 0
    retry = await _import(cliente, operador, _csv(operador, ["Dell,Latitude,RETRY"]))
    assert retry.status_code == 200, retry.text
    assert consulta("SELECT codigo_interno FROM activos")[0][0] == "TI-VER-00001"


@pytest.mark.parametrize("contenido", [b"", b"serial\nONLY\n", CSV_HEADER.encode()])
async def test_csv_invalid_file_returns_problem(cliente, operador, contenido):
    response = await _import(cliente, operador, contenido, "dry-run")
    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")


@pytest.fixture
async def licencia(cliente, operador):
    data = {
        "producto": "Verification Suite",
        "proveedor": "Local",
        "asientos_totales": 2,
        "vigencia_inicio": str(date.today()),
        "vigencia_fin": str(date.today() + timedelta(days=5)),
        "costo": "100.00",
    }
    response = await cliente.post("/api/v1/licencias", json=data, headers=operador["headers"])
    assert response.status_code == 201, response.text
    return response.json()


async def _assign(cliente, operador, licencia, **overrides):
    data = {
        "licencia_id": licencia["id"],
        "titular_tipo": "empleado",
        "titular_id": str(operador["jerarquia"]["empleado"]["id"]),
        "asientos": 1,
    }
    return await cliente.post(
        f"/api/v1/licencias/{licencia['id']}/asignaciones",
        json={**data, **overrides},
        headers=operador["headers"],
    )


async def test_license_repeated_release_is_conflict_and_audit_is_atomic(
    cliente, operador, licencia, consulta
):
    assigned = await _assign(cliente, operador, licencia, asientos=2)
    assert assigned.status_code == 201, assigned.text
    assignment = assigned.json()
    assert assignment["creado_en"] and assignment["actualizado_en"]
    denied = await _assign(cliente, operador, licencia)
    assert denied.status_code == 409
    url = f"/api/v1/licencias/asignaciones/{assignment['id']}/liberar"
    empty = await cliente.post(url, json={"motivo": " "}, headers=operador["headers"])
    assert empty.status_code == 422
    released = await cliente.post(url, json={"motivo": " Retiro "}, headers=operador["headers"])
    assert released.status_code == 200, released.text
    assert released.json()["motivo_liberacion"] == "Retiro"
    repeated = await cliente.post(url, json={"motivo": "Otra vez"}, headers=operador["headers"])
    assert repeated.status_code == 409
    rows = consulta(
        "SELECT accion, detalle, actor_id FROM audit_logs WHERE entidad_id=:id "
        "ORDER BY ocurrido_en",
        id=assignment["id"],
    )
    assert [row.accion for row in rows] == ["licencia_asignada", "licencia_liberada"]
    assert rows[-1].detalle["asientos_liberados"] == 2
    assert rows[-1].actor_id == operador["usuario"]["id"]
    renewed = await _assign(cliente, operador, licencia, asientos=2)
    assert renewed.status_code == 201
    assert renewed.json()["id"] != assignment["id"]
    listing = await cliente.get(
        f"/api/v1/licencias/{licencia['id']}/asignaciones",
        params={
            "solo_activas": "false",
            "titular_tipo": "empleado",
            "titular_id": str(operador["jerarquia"]["empleado"]["id"]),
        },
        headers=operador["headers"],
    )
    assert listing.json()["total"] == 2


async def test_license_shrink_below_usage_has_no_partial_update(cliente, operador, licencia):
    assert (await _assign(cliente, operador, licencia, asientos=2)).status_code == 201
    update = {
        key: licencia[key]
        for key in (
            "producto",
            "proveedor",
            "asientos_totales",
            "vigencia_inicio",
            "vigencia_fin",
            "costo",
        )
    }
    update.update(producto="Should rollback", asientos_totales=1)
    response = await cliente.put(
        f"/api/v1/licencias/{licencia['id']}", json=update, headers=operador["headers"]
    )
    assert response.status_code == 409
    detail = await cliente.get(f"/api/v1/licencias/{licencia['id']}", headers=operador["headers"])
    assert detail.json()["producto"] == licencia["producto"]
    assert detail.json()["asientos_totales"] == 2


async def test_license_path_body_mismatch_is_validation_problem(cliente, operador, licencia):
    response = await _assign(cliente, operador, licencia, licencia_id=str(uuid4()))
    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")


@pytest.mark.parametrize("rol", ["admin", "auditor", "encargado", "tecnico"])
async def test_all_audit_reports_and_write_roles(cliente, crear_usuario, aplicacion, rol):
    correo = f"{rol}@matrix.test"
    crear_usuario(correo, roles=(rol,))
    _, token, _ = await sesion_valida(cliente, correo, PASSWORD_PRUEBA)
    headers = autorizacion(token)
    paths = aplicacion.openapi()["paths"]
    for path in paths:
        if path.startswith("/api/v1/auditoria") and "{" not in path:
            response = await cliente.get(path, headers=headers)
            assert response.status_code == (200 if rol in ("admin", "auditor") else 403), path
    for endpoint in ("dry-run", "confirmar"):
        response = await cliente.post(
            f"/api/v1/importacion/{endpoint}",
            files={"archivo": ("empty.csv", b"", "text/csv")},
            headers=headers,
        )
        assert response.status_code == (422 if rol == "encargado" else 403)
    response = await cliente.post(
        f"/api/v1/licencias/{uuid4()}/asignaciones",
        json={
            "licencia_id": str(uuid4()),
            "titular_tipo": "empleado",
            "titular_id": str(uuid4()),
            "asientos": 1,
        },
        headers=headers,
    )
    assert response.status_code == (422 if rol in ("tecnico", "encargado") else 403)


def test_head_0009_document_privileges_and_phase1_openapi(motor_migrador, aplicacion):
    with motor_migrador.connect() as connection:
        assert connection.scalar(text("SHOW server_version_num")).startswith("16")
        assert (
            connection.scalar(text("SELECT version_num FROM alembic_version"))
            == "0009_documentos_sharepoint"
        )
        columns = {
            column["name"]: column
            for column in inspect(connection).get_columns("licencias_asignaciones")
        }
        assert not columns["creado_en"]["nullable"]
        assert not columns["actualizado_en"]["nullable"]
        assert "documentos" in inspect(connection).get_table_names()
        assert "enlace" in {
            column["name"] for column in inspect(connection).get_columns("documentos")
        }
        for table in ("licencias", "licencias_asignaciones", "documentos"):
            for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE"):
                granted = connection.scalar(
                    text("SELECT has_table_privilege('inventario_app', :table, :privilege)"),
                    {"table": table, "privilege": privilege},
                )
                assert granted == (privilege in ("SELECT", "INSERT", "UPDATE"))
    schema = aplicacion.openapi()
    for path, method in (
        ("/api/v1/importacion/dry-run", "post"),
        ("/api/v1/importacion/confirmar", "post"),
        ("/api/v1/licencias", "post"),
        ("/api/v1/licencias/asignaciones/{asignacion_id}/liberar", "post"),
        ("/api/v1/auditoria/logs", "get"),
        ("/api/v1/auditoria/reportes/kpis", "get"),
    ):
        operation = schema["paths"][path][method]
        assert operation["security"]
        assert "422" in operation["responses"]
    assert (
        "multipart/form-data"
        in schema["paths"]["/api/v1/importacion/confirmar"]["post"]["requestBody"]["content"]
    )
    for name in (
        "LicenciaCrear",
        "LicenciaAsignar",
        "LicenciaAsignacionSalida",
        "ImportacionDryRunRespuesta",
        "ImportacionConfirmarRespuesta",
    ):
        assert name in schema["components"]["schemas"]


async def test_hardware_return_preserves_license_until_explicit_release(
    cliente, operador, licencia, consulta
):
    response = await cliente.post(
        "/api/v1/activos",
        headers=operador["headers"],
        json={
            "categoria_id": str(operador["categoria"]["id"]),
            "ubicacion_id": str(operador["jerarquia"]["ubicacion"]["id"]),
            "marca": "Dell",
            "modelo": "Hardware",
            "serial": "RETURN-LICENSE",
        },
    )
    assert response.status_code == 201, response.text
    asset_id = response.json()["id"]
    response = await cliente.post(
        f"/api/v1/activos/{asset_id}/asignaciones",
        headers=operador["headers"],
        json={
            "empleado_id": str(operador["jerarquia"]["empleado"]["id"]),
            "observacion": "Entrega",
        },
    )
    assert response.status_code == 201, response.text
    assigned = await _assign(
        cliente, operador, licencia, titular_tipo="activo", titular_id=asset_id
    )
    assert assigned.status_code == 201, assigned.text
    response = await cliente.post(
        f"/api/v1/activos/{asset_id}/devoluciones",
        headers=operador["headers"],
        json={"observacion": "Devuelto"},
    )
    assert response.status_code == 201, response.text
    rows = consulta(
        "SELECT asientos, liberada_en FROM licencias_asignaciones WHERE id=:id",
        id=assigned.json()["id"],
    )
    assert rows[0].asientos == 1 and rows[0].liberada_en is None
    assert consulta("SELECT count(*) FROM audit_logs WHERE accion='licencia_liberada'")[0][0] == 0


async def test_concurrent_license_assignments_cannot_overbook(
    operador, licencia, motor_app, consulta
):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from sqlalchemy.orm import Session

    from app.exceptions.errors import Conflicto
    from app.services import licencia_service

    barrier = Barrier(2)

    def reserve():
        with Session(motor_app) as session:
            barrier.wait(timeout=10)
            try:
                licencia_service.asignar(
                    session,
                    usuario_id=operador["usuario"]["id"],
                    licencia_id=UUID(licencia["id"]),
                    titular_tipo="empleado",
                    titular_id=operador["jerarquia"]["empleado"]["id"],
                    asientos=2,
                )
                return "assigned"
            except Conflicto:
                session.rollback()
                return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: reserve(), range(2)))
    assert sorted(results) == ["assigned", "conflict"]
    assert (
        consulta("SELECT sum(asientos) FROM licencias_asignaciones WHERE liberada_en IS NULL")[0][0]
        == 2
    )
    assert consulta("SELECT count(*) FROM audit_logs WHERE accion='licencia_asignada'")[0][0] == 1
