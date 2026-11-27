"""Alertas de 30/60/90 días para el siguiente mantenimiento preventivo."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from app.models.movimiento import Mantenimiento
from tests.helpers import PASSWORD_PRUEBA, autorizacion, sesion_valida


@pytest.mark.asyncio
async def test_alertas_preventivas_30_60_90_incluyen_mantenimientos_cerrados(
    cliente, crear_usuario, crear_categoria, jerarquia, motor_migrador
):
    operador = crear_usuario("preventivos@inventario.test", roles=("encargado",))
    visor = crear_usuario("panel-preventivos@inventario.test", roles=("auditor",))
    _, operador_token, _ = await sesion_valida(cliente, operador["correo"], PASSWORD_PRUEBA)
    _, visor_token, _ = await sesion_valida(cliente, visor["correo"], PASSWORD_PRUEBA)
    encargado = autorizacion(operador_token)
    auditor = autorizacion(visor_token)
    categoria = crear_categoria("MNT")
    respuesta_activo = await cliente.post(
        "/api/v1/activos",
        headers=encargado,
        json={
            "categoria_id": str(categoria["id"]),
            "ubicacion_id": str(jerarquia["ubicacion"]["id"]),
            "marca": "Dell",
            "modelo": "Latitude",
            "serial": "SERIAL-PREVENTIVOS",
        },
    )
    assert respuesta_activo.status_code == 201, respuesta_activo.text
    activo = respuesta_activo.json()

    ahora = datetime.now(UTC)
    with Session(motor_migrador) as sesion:
        for dias in (30, 60, 90):
            sesion.add(
                Mantenimiento(
                    activo_id=UUID(activo["id"]),
                    tipo="preventivo",
                    descripcion="Próxima revisión preventiva",
                    estado="cerrado",
                    estado_activo_previo="disponible",
                    fecha_inicio=ahora - timedelta(days=1),
                    fecha_cierre=ahora,
                    proveedor="Servicio TI",
                    tecnico=None,
                    costo=Decimal("0.00"),
                    proximo_mantenimiento=date.today() + timedelta(days=dias),
                    creado_por=operador["id"],
                    cerrado_por=operador["id"],
                )
            )
        sesion.commit()

    kpis = await cliente.get("/api/v1/auditoria/reportes/kpis", headers=auditor)
    assert kpis.status_code == 200, kpis.text
    assert kpis.json()["mantenimientos_preventivos_vencimiento"] == {
        "a_30_dias": 1,
        "a_60_dias": 1,
        "a_90_dias": 1,
    }

    avisos = await cliente.get("/api/v1/auditoria/notificaciones", headers=auditor)
    assert avisos.status_code == 200, avisos.text
    preventivos = [
        item for item in avisos.json() if item["tipo"] == "mantenimiento_preventivo_programado"
    ]
    assert len(preventivos) == 3
    assert {item["prioridad"] for item in preventivos} == {"alta", "media", "baja"}
