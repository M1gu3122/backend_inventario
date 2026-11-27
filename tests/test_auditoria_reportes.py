"""Pruebas API para auditoría y reportes básicos (RN-170 a RN-175)."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from tests.helpers import PASSWORD_PRUEBA, autorizacion, sesion_valida


async def _token_rol(cliente, crear_usuario, rol: str) -> str:
    correo = f"{rol}@auditoria.test"
    crear_usuario(correo, roles=(rol,))
    _, access, _ = await sesion_valida(cliente, correo, PASSWORD_PRUEBA)
    return access


@pytest.mark.asyncio
async def test_auditoria_solo_admin_y_auditor(cliente, crear_usuario):
    """Solo admin y auditor pueden consultar auditoría."""
    tokens = {
        "admin": await _token_rol(cliente, crear_usuario, "admin"),
        "auditor": await _token_rol(cliente, crear_usuario, "auditor"),
        "encargado": await _token_rol(cliente, crear_usuario, "encargado"),
        "tecnico": await _token_rol(cliente, crear_usuario, "tecnico"),
    }

    for rol, token in tokens.items():
        r = await cliente.get("/api/v1/auditoria/logs", headers=autorizacion(token))
        if rol in ("admin", "auditor"):
            assert r.status_code == 200, f"{rol} debería tener acceso"
        else:
            assert r.status_code == 403, f"{rol} no debería tener acceso, recibió {r.status_code}"


@pytest.mark.asyncio
async def test_auditoria_filtros(cliente, admin, motor_app):
    """Filtros de auditoría: acción, entidad, actor, fechas."""
    from app.models.audit_log import AuditLog

    headers = autorizacion(admin["access"])

    # Crear algunos logs de prueba
    with Session(motor_app) as sesion:
        user = sesion.execute(
            text("SELECT id FROM usuarios WHERE correo = :correo"),
            {"correo": "admin@inventario.local"},
        ).scalar_one()
        now = datetime.now()
        sesion.add_all(
            [
                AuditLog(
                    actor_id=user,
                    actor_correo="admin@inventario.local",
                    accion="activo_creado",
                    entidad_tipo="activo",
                    entidad_id=uuid.uuid4(),
                    detalle={"test": 1},
                    ip="127.0.0.1",
                    ocurrido_en=now - timedelta(days=2),
                ),
                AuditLog(
                    actor_id=user,
                    actor_correo="admin@inventario.local",
                    accion="activo_actualizado",
                    entidad_tipo="activo",
                    entidad_id=uuid.uuid4(),
                    detalle={"test": 2},
                    ip="127.0.0.1",
                    ocurrido_en=now - timedelta(days=1),
                ),
                AuditLog(
                    actor_id=None,
                    actor_correo=None,
                    accion="login_fallido",
                    entidad_tipo=None,
                    entidad_id=None,
                    detalle={"correo": "test@test.com"},
                    ip="127.0.0.1",
                    ocurrido_en=now,
                ),
            ]
        )
        sesion.commit()

    # Filtrar por acción
    r = await cliente.get("/api/v1/auditoria/logs?accion=activo_creado", headers=headers)
    assert r.status_code == 200
    data = r.json()
    assert data["total"] >= 1
    assert all(item["accion"] == "activo_creado" for item in data["items"])

    # Filtrar por actor
    r = await cliente.get(f"/api/v1/auditoria/logs?actor_id={user}", headers=headers)
    assert r.status_code == 200
    data = r.json()
    assert all(item["actor_id"] == str(user) for item in data["items"])

    # Filtrar por fechas
    desde = (now - timedelta(days=3)).isoformat()
    hasta = (now + timedelta(days=1)).isoformat()
    r = await cliente.get(f"/api/v1/auditoria/logs?desde={desde}&hasta={hasta}", headers=headers)
    assert r.status_code == 200
    data = r.json()
    assert data["total"] >= 2


@pytest.mark.asyncio
async def test_kpis_dashboard(cliente, crear_usuario, motor_app, admin, jerarquia, crear_categoria):
    """KPIs del dashboard (RN-170)."""
    from app.models.activo import Activo
    from app.models.licencia import Licencia
    from app.models.propuesta import Propuesta

    headers = autorizacion(admin["access"])

    with Session(motor_app) as sesion:
        user = sesion.execute(
            text("SELECT id FROM usuarios WHERE correo = :correo"),
            {"correo": "admin@inventario.local"},
        ).scalar_one()
        hoy = date.today()

        cat = crear_categoria("COM", esquema={})
        ubi = jerarquia["ubicacion"]["id"]

        sesion.add_all(
            [
                Activo(
                    id=uuid.uuid4(),
                    codigo_interno="TI-COM-00010",
                    serial="SN-KPI-01",
                    categoria_id=cat["id"],
                    ubicacion_id=ubi,
                    marca="Dell",
                    modelo="Test",
                    estado="disponible",
                    creado_por=user,
                ),
                Activo(
                    id=uuid.uuid4(),
                    codigo_interno="TI-COM-00011",
                    serial="SN-KPI-02",
                    categoria_id=cat["id"],
                    ubicacion_id=ubi,
                    marca="HP",
                    modelo="Test",
                    estado="asignado",
                    creado_por=user,
                ),
                Activo(
                    id=uuid.uuid4(),
                    codigo_interno="TI-COM-00012",
                    serial="SN-KPI-03",
                    categoria_id=cat["id"],
                    ubicacion_id=ubi,
                    marca="Lenovo",
                    modelo="Test",
                    estado="en mantenimiento",
                    creado_por=user,
                ),
                Activo(
                    id=uuid.uuid4(),
                    codigo_interno="TI-COM-00013",
                    serial="SN-KPI-04",
                    categoria_id=cat["id"],
                    ubicacion_id=ubi,
                    marca="Asus",
                    modelo="Test",
                    estado="de baja",
                    creado_por=user,
                ),
            ]
        )
        sesion.add(
            Licencia(
                id=uuid.uuid4(),
                producto="Office 365",
                proveedor="Microsoft",
                asientos_totales=10,
                vigencia_inicio=hoy - timedelta(days=300),
                vigencia_fin=hoy + timedelta(days=15),
                costo=Decimal("1000"),
                creado_por=user,
            )
        )
        sesion.add(
            Licencia(
                id=uuid.uuid4(),
                producto="Adobe CC",
                proveedor="Adobe",
                asientos_totales=5,
                vigencia_inicio=hoy - timedelta(days=300),
                vigencia_fin=hoy + timedelta(days=45),
                costo=Decimal("1000"),
                creado_por=user,
            )
        )
        sesion.add(
            Propuesta(
                id=uuid.uuid4(),
                estado="pendiente",
                origen="manual",
                datos={},
                revision_campos={},
                creado_por=user,
            )
        )
        sesion.commit()

    r = await cliente.get("/api/v1/auditoria/reportes/kpis", headers=headers)
    assert r.status_code == 200, r.text
    kpis = r.json()

    # Verificar estructura y valores
    assert "total_operativos" in kpis
    assert "asignados" in kpis
    assert "disponibles" in kpis
    assert "en_mantenimiento" in kpis
    assert "de_baja" in kpis
    assert "propuestas_pendientes" in kpis
    assert "licencias_vencimiento" in kpis

    # total_operativos no incluye de baja
    assert kpis["total_operativos"] == 3  # disponible + asignado + en mantenimiento
    assert kpis["de_baja"] == 1
    assert kpis["asignados"] == 1
    assert kpis["disponibles"] == 1
    assert kpis["en_mantenimiento"] == 1
    assert kpis["propuestas_pendientes"] == 1

    # Licencias por vencer
    assert kpis["licencias_vencimiento"]["a_30_dias"] == 1
    assert kpis["licencias_vencimiento"]["a_60_dias"] == 1
    assert kpis["licencias_vencimiento"]["a_90_dias"] == 0


@pytest.mark.asyncio
async def test_reporte_inventario(cliente, admin, motor_app):
    """Reporte de inventario por ubicación, categoría y estado (RN-171)."""
    headers = autorizacion(admin["access"])

    r = await cliente.get("/api/v1/auditoria/reportes/inventario", headers=headers)
    assert r.status_code == 200
    data = r.json()
    assert "items" in data
    assert "total" in data
    if data["total"] > 0:
        item = data["items"][0]
        assert "codigo_interno" in item
        assert "categoria" in item
        assert "ubicacion" in item
        assert "sede" in item["ubicacion"]
        assert "area" in item["ubicacion"]


@pytest.mark.asyncio
async def test_reporte_inventario_excluye_baja_por_defecto(
    cliente, admin, motor_app, jerarquia, crear_categoria
):
    """Inventario excluye activos de baja por defecto (RN-175)."""
    from app.models.activo import Activo

    headers = autorizacion(admin["access"])

    with Session(motor_app) as sesion:
        user = sesion.execute(
            text("SELECT id FROM usuarios WHERE correo = :correo"),
            {"correo": "admin@inventario.local"},
        ).scalar_one()
        cat = crear_categoria("COM", esquema={})
        ubi = jerarquia["ubicacion"]["id"]

        # Contar antes
        r = await cliente.get("/api/v1/auditoria/reportes/inventario", headers=headers)
        total_antes = r.json()["total"]

        # Agregar activo de baja
        sesion.add(
            Activo(
                id=uuid.uuid4(),
                codigo_interno="TI-COM-00099",
                serial="SN-BAJA-TEST",
                categoria_id=cat["id"],
                ubicacion_id=ubi,
                marca="Test",
                modelo="Test",
                estado="de baja",
                creado_por=user,
            )
        )
        sesion.commit()

        # Sin incluir baja
        r = await cliente.get("/api/v1/auditoria/reportes/inventario", headers=headers)
        assert r.json()["total"] == total_antes

        # Incluyendo baja
        r = await cliente.get(
            "/api/v1/auditoria/reportes/inventario?incluir_baja=true", headers=headers
        )
        assert r.json()["total"] == total_antes + 1


@pytest.mark.asyncio
async def test_reporte_activos_por_responsable(cliente, admin, motor_app):
    """Activos por responsable (RN-171)."""
    headers = autorizacion(admin["access"])

    r = await cliente.get("/api/v1/auditoria/reportes/activos-por-responsable", headers=headers)
    assert r.status_code == 200
    data = r.json()
    assert "items" in data


@pytest.mark.asyncio
async def test_reporte_historial_activo(cliente, admin, motor_app, jerarquia, crear_categoria):
    """Historial completo por activo (RN-171)."""
    from app.models.activo import Activo

    headers = autorizacion(admin["access"])

    with Session(motor_app) as sesion:
        user = sesion.execute(
            text("SELECT id FROM usuarios WHERE correo = :correo"),
            {"correo": "admin@inventario.local"},
        ).scalar_one()
        cat = crear_categoria("COM", esquema={})
        ubi = jerarquia["ubicacion"]["id"]

        activo = Activo(
            id=uuid.uuid4(),
            codigo_interno="TI-COM-00100",
            serial="SN-HIST-01",
            categoria_id=cat["id"],
            ubicacion_id=ubi,
            marca="Dell",
            modelo="Test",
            estado="disponible",
            creado_por=user,
        )
        sesion.add(activo)
        sesion.commit()
        activo_id = str(activo.id)

    r = await cliente.get(
        f"/api/v1/auditoria/reportes/historial-activo/{activo_id}", headers=headers
    )
    assert r.status_code == 200
    data = r.json()
    assert "items" in data


@pytest.mark.asyncio
async def test_reporte_licencias(cliente, admin, motor_app):
    """Reporte de licencias y garantías por vencer (RN-171)."""
    headers = autorizacion(admin["access"])

    r = await cliente.get("/api/v1/auditoria/reportes/licencias", headers=headers)
    assert r.status_code == 200
    data = r.json()
    assert "items" in data


@pytest.mark.asyncio
async def test_reporte_mantenimientos(cliente, admin, motor_app):
    """Reporte de mantenimientos (RN-171)."""
    headers = autorizacion(admin["access"])

    r = await cliente.get("/api/v1/auditoria/reportes/mantenimientos", headers=headers)
    assert r.status_code == 200
    data = r.json()
    assert "items" in data


@pytest.mark.asyncio
async def test_reporte_propuestas(cliente, admin, motor_app):
    """Reporte de propuestas (RN-171)."""
    headers = autorizacion(admin["access"])

    r = await cliente.get("/api/v1/auditoria/reportes/propuestas", headers=headers)
    assert r.status_code == 200
    data = r.json()
    assert "items" in data


@pytest.mark.asyncio
async def test_notificaciones_in_app(cliente, admin, motor_app):
    """Notificaciones in-app MVP (RN-173)."""
    headers = autorizacion(admin["access"])

    r = await cliente.get("/api/v1/auditoria/notificaciones", headers=headers)
    assert r.status_code == 200
    notificaciones = r.json()
    assert isinstance(notificaciones, list)
