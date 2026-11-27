"""Pruebas API para licencias y asignaciones."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from tests.helpers import PASSWORD_PRUEBA, autorizacion, sesion_valida


async def _token_de_rol(cliente, crear_usuario, rol: str) -> str:
    correo = f"{rol}@licencias.test"
    crear_usuario(correo, roles=(rol,))
    _, access, _ = await sesion_valida(cliente, correo, PASSWORD_PRUEBA)
    return access


def _crear_licencia(sesion: Session, usuario_id: uuid.UUID, **kwargs) -> uuid.UUID:
    from app.models.licencia import Licencia

    lic = Licencia(
        id=uuid.uuid4(),
        producto=kwargs.get("producto", "Office 365"),
        proveedor=kwargs.get("proveedor", "Microsoft"),
        asientos_totales=kwargs.get("asientos_totales", 10),
        vigencia_inicio=kwargs.get("vigencia_inicio", date.today()),
        vigencia_fin=kwargs.get("vigencia_fin", date.today() + timedelta(days=365)),
        costo=kwargs.get("costo", Decimal("1000000.00")),
        observaciones=kwargs.get("observaciones"),
        creado_por=usuario_id,
    )
    sesion.add(lic)
    sesion.commit()
    sesion.refresh(lic)
    return lic.id


@pytest.mark.asyncio
async def test_licencias_crud_y_permisos(cliente, admin, crear_usuario, crear_categoria, jerarquia):
    """Cuatro roles leen; solo encargado crea/edita."""
    tokens = {
        "admin": admin["access"],
        "encargado": await _token_de_rol(cliente, crear_usuario, "encargado"),
        "tecnico": await _token_de_rol(cliente, crear_usuario, "tecnico"),
        "auditor": await _token_de_rol(cliente, crear_usuario, "auditor"),
    }

    datos = {
        "producto": "Office 365",
        "proveedor": "Microsoft",
        "asientos_totales": 10,
        "vigencia_inicio": str(date.today()),
        "vigencia_fin": str(date.today() + timedelta(days=365)),
        "costo": "1000000.00",
        "observaciones": "Licencia corporativa",
    }

    # Solo encargado puede crear
    for rol, token in tokens.items():
        r = await cliente.post(
            "/api/v1/licencias",
            json=datos,
            headers=autorizacion(token),
        )
        if rol == "encargado":
            assert r.status_code == 201, r.text
            licencia_id = r.json()["id"]
        else:
            assert r.status_code == 403, f"{rol} debería recibir 403, recibió {r.status_code}"

    # Todos leen
    for token in tokens.values():
        r = await cliente.get("/api/v1/licencias", headers=autorizacion(token))
        assert r.status_code == 200
        assert any(item["id"] == licencia_id for item in r.json()["items"])

    # Solo encargado edita
    for rol, token in tokens.items():
        r = await cliente.put(
            f"/api/v1/licencias/{licencia_id}",
            json={**datos, "costo": "2000000.00"},
            headers=autorizacion(token),
        )
        if rol == "encargado":
            assert r.status_code == 200
            assert r.json()["costo"] == "2000000.00"
        else:
            assert r.status_code == 403


@pytest.mark.asyncio
async def test_licencias_validacion_vigencia(cliente, crear_usuario):
    """Validación de vigencia_fin >= vigencia_inicio."""
    token = await _token_de_rol(cliente, crear_usuario, "encargado")
    headers = autorizacion(token)

    datos = {
        "producto": "Test",
        "proveedor": "Test",
        "asientos_totales": 1,
        "vigencia_inicio": str(date.today() + timedelta(days=10)),
        "vigencia_fin": str(date.today()),  # Antes del inicio
        "costo": "100.00",
    }

    r = await cliente.post("/api/v1/licencias", json=datos, headers=headers)
    assert r.status_code == 422
    assert r.headers["content-type"].startswith("application/problem+json")


@pytest.mark.asyncio
async def test_licencias_resumen_y_por_vencer(cliente, crear_usuario, motor_app, jerarquia):
    """Endpoints de resumen y licencias por vencer."""
    token = await _token_de_rol(cliente, crear_usuario, "encargado")
    headers = autorizacion(token)

    # Crear licencias: una por vencer, una vigente, una vencida
    hoy = date.today()
    from app.models.licencia import Licencia

    with Session(motor_app) as sesion:
        # Usuario para creado_por
        user = sesion.execute(
            text("SELECT id FROM usuarios WHERE correo = :correo"),
            {"correo": "encargado@licencias.test"},
        ).scalar_one()

        sesion.add_all(
            [
                Licencia(
                    id=uuid.uuid4(),
                    producto="Por Vencer",
                    proveedor="Test",
                    asientos_totales=5,
                    vigencia_inicio=hoy - timedelta(days=300),
                    vigencia_fin=hoy + timedelta(days=15),
                    costo=Decimal("1000"),
                    creado_por=user,
                ),
                Licencia(
                    id=uuid.uuid4(),
                    producto="Vigente",
                    proveedor="Test",
                    asientos_totales=5,
                    vigencia_inicio=hoy - timedelta(days=300),
                    vigencia_fin=hoy + timedelta(days=200),
                    costo=Decimal("1000"),
                    creado_por=user,
                ),
                Licencia(
                    id=uuid.uuid4(),
                    producto="Vencida",
                    proveedor="Test",
                    asientos_totales=5,
                    vigencia_inicio=hoy - timedelta(days=400),
                    vigencia_fin=hoy - timedelta(days=10),
                    costo=Decimal("1000"),
                    creado_por=user,
                ),
            ]
        )
        sesion.commit()

    r = await cliente.get("/api/v1/licencias/resumen", headers=headers)
    assert r.status_code == 200
    resumen = r.json()
    assert len(resumen) == 3
    por_vencer = [lic for lic in resumen if lic["por_vencer"]]
    assert len(por_vencer) == 1
    assert por_vencer[0]["producto"] == "Por Vencer"

    r = await cliente.get("/api/v1/licencias/por-vencer?dias=30", headers=headers)
    assert r.status_code == 200
    items = r.json()
    assert len(items) == 1
    assert items[0]["producto"] == "Por Vencer"


@pytest.mark.asyncio
async def test_licencias_asignacion_y_liberacion(cliente, crear_usuario, jerarquia, motor_app):
    """Asignar y liberar licencias a empleados y activos."""
    token = await _token_de_rol(cliente, crear_usuario, "encargado")
    headers = autorizacion(token)
    empleado_id = jerarquia["empleado"]["id"]

    from app.models.licencia import Licencia

    with Session(motor_app) as sesion:
        user = sesion.execute(
            text("SELECT id FROM usuarios WHERE correo = :correo"),
            {"correo": "encargado@licencias.test"},
        ).scalar_one()

        lic = Licencia(
            id=uuid.uuid4(),
            producto="Adobe CC",
            proveedor="Adobe",
            asientos_totales=3,
            vigencia_inicio=date.today(),
            vigencia_fin=date.today() + timedelta(days=365),
            costo=Decimal("500000"),
            creado_por=user,
        )
        sesion.add(lic)
        sesion.commit()
        sesion.refresh(lic)
        licencia_id = lic.id

    # Asignar 2 asientos al empleado
    r = await cliente.post(
        f"/api/v1/licencias/{licencia_id}/asignaciones",
        json={
            "licencia_id": str(licencia_id),
            "titular_tipo": "empleado",
            "titular_id": str(empleado_id),
            "asientos": 2,
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    asignacion = r.json()
    assert asignacion["asientos"] == 2
    assert asignacion["titular_tipo"] == "empleado"

    # Asignar 1 asiento más al mismo empleado (debe sumar)
    r = await cliente.post(
        f"/api/v1/licencias/{licencia_id}/asignaciones",
        json={
            "licencia_id": str(licencia_id),
            "titular_tipo": "empleado",
            "titular_id": str(empleado_id),
            "asientos": 1,
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    assert r.json()["asientos"] == 3

    # Intentar asignar más de los disponibles (debe fallar)
    r = await cliente.post(
        f"/api/v1/licencias/{licencia_id}/asignaciones",
        json={
            "licencia_id": str(licencia_id),
            "titular_tipo": "empleado",
            "titular_id": str(empleado_id),
            "asientos": 1,
        },
        headers=headers,
    )
    assert r.status_code == 409

    # Liberar la asignación
    r = await cliente.post(
        f"/api/v1/licencias/asignaciones/{asignacion['id']}/liberar",
        json={"motivo": "Empleado se fue de la empresa"},
        headers=headers,
    )
    assert r.status_code == 200
    assert r.json()["liberada_en"] is not None
    assert r.json()["motivo_liberacion"] == "Empleado se fue de la empresa"

    # Verificar que los asientos quedaron libres
    r = await cliente.get(f"/api/v1/licencias/{licencia_id}/asignaciones", headers=headers)
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) == 0  # Solo activas


@pytest.mark.asyncio
async def test_licencias_asignacion_activo(
    cliente, crear_usuario, jerarquia, crear_categoria, motor_app
):
    """Asignar licencia a un activo."""
    token = await _token_de_rol(cliente, crear_usuario, "encargado")
    headers = autorizacion(token)

    from app.models.activo import Activo
    from app.models.licencia import Licencia

    with Session(motor_app) as sesion:
        user = sesion.execute(
            text("SELECT id FROM usuarios WHERE correo = :correo"),
            {"correo": "encargado@licencias.test"},
        ).scalar_one()

        cat = crear_categoria("SW", esquema={})
        activo = Activo(
            id=uuid.uuid4(),
            codigo_interno="TI-SW-00001",
            serial="SN-SW-001",
            categoria_id=cat["id"],
            ubicacion_id=jerarquia["ubicacion"]["id"],
            marca="Test",
            modelo="Test",
            estado="disponible",
            creado_por=user,
        )
        sesion.add(activo)

        lic = Licencia(
            id=uuid.uuid4(),
            producto="Windows Server",
            proveedor="Microsoft",
            asientos_totales=2,
            vigencia_inicio=date.today(),
            vigencia_fin=date.today() + timedelta(days=365),
            costo=Decimal("1000000"),
            creado_por=user,
        )
        sesion.add(lic)
        sesion.commit()
        sesion.refresh(activo)
        sesion.refresh(lic)
        activo_id = activo.id
        licencia_id = lic.id

    # Asignar al activo
    r = await cliente.post(
        f"/api/v1/licencias/{licencia_id}/asignaciones",
        json={
            "licencia_id": str(licencia_id),
            "titular_tipo": "activo",
            "titular_id": str(activo_id),
            "asientos": 1,
        },
        headers=headers,
    )
    assert r.status_code == 201
    assert r.json()["titular_tipo"] == "activo"

    # Intentar asignar a activo de baja (debe fallar)
    with Session(motor_app) as sesion:
        from app.models.movimiento import Baja

        baja = Baja(
            id=uuid.uuid4(),
            activo_id=activo_id,
            motivo="Fin de vida",
            fecha_baja=date.today(),
            autorizada_por=user,
            registrada_en=date.today(),
        )
        sesion.add(baja)
        activo_baja = sesion.get(Activo, activo_id)
        activo_baja.estado = "de baja"
        sesion.commit()

    r = await cliente.post(
        f"/api/v1/licencias/{licencia_id}/asignaciones",
        json={
            "licencia_id": str(licencia_id),
            "titular_tipo": "activo",
            "titular_id": str(activo_id),
            "asientos": 1,
        },
        headers=headers,
    )
    assert r.status_code == 409
