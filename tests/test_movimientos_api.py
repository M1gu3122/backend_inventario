"""Pruebas API B3 con PostgreSQL real, permisos y atomicidad."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tests.helpers import PASSWORD_PRUEBA, autorizacion, sesion_valida


@pytest.fixture
async def caso(cliente, crear_usuario, jerarquia, crear_categoria, crear_ubicacion):
    usuario = crear_usuario("operador@b3.test", roles=("encargado",))
    _, token, _ = await sesion_valida(cliente, usuario["correo"], PASSWORD_PRUEBA)
    headers = autorizacion(token)
    categoria = crear_categoria("BTR")
    destino = crear_ubicacion(jerarquia["area"]["id"], "DESTINO")
    r = await cliente.post(
        "/api/v1/activos",
        headers=headers,
        json={
            "categoria_id": str(categoria["id"]),
            "ubicacion_id": str(jerarquia["ubicacion"]["id"]),
            "marca": "Dell",
            "modelo": "X",
            "serial": "B3-SERIAL",
        },
    )
    assert r.status_code == 201, r.text
    return {
        "id": r.json()["id"],
        "headers": headers,
        "usuario": usuario,
        "empleado": str(jerarquia["empleado"]["id"]),
        "origen": str(jerarquia["ubicacion"]["id"]),
        "destino": str(destino["id"]),
    }


async def _post(cliente, caso, ruta, datos=None, status=201):
    r = await cliente.post(
        f"/api/v1/activos/{caso['id']}/{ruta}",
        headers=caso["headers"],
        json=datos or {"observacion": "Operacion B3"},
    )
    assert r.status_code == status, r.text
    return r.json()


async def _estado(cliente, caso):
    r = await cliente.get(f"/api/v1/activos/{caso['id']}", headers=caso["headers"])
    assert r.status_code == 200
    return r.json()


def _mantenimiento():
    return {
        "observacion": "Revision programada",
        "tipo": "preventivo",
        "fecha_inicio": "2026-11-20T08:00:00Z",
        "tecnico": "Taller TI",
        "costo": "123.45",
        "descripcion": "Limpieza",
        "proximo_mantenimiento": "2027-01-20",
        "referencia_documental": "REF-LECTURA",
    }


@pytest.mark.parametrize("asignado", [False, True])
async def test_ciclo_mantenimiento_restaura_y_devuelve(cliente, caso, asignado, consulta):
    asignacion = None
    if asignado:
        asignacion = await _post(
            cliente,
            caso,
            "asignaciones",
            {"empleado_id": caso["empleado"], "observacion": "Entrega"},
        )
    mantenimiento = await _post(cliente, caso, "mantenimientos", _mantenimiento())
    assert mantenimiento["referencia_documental"] == "REF-LECTURA"
    assert mantenimiento["costo"] == "123.45"
    assert (await _estado(cliente, caso))["estado"] == "en mantenimiento"
    await _post(cliente, caso, "devoluciones", status=409)
    await _post(
        cliente,
        caso,
        f"mantenimientos/{mantenimiento['id']}/cierre",
        {"observacion": "Finalizado", "fecha_cierre": "2026-11-21T09:00:00Z"},
        status=200,
    )
    assert (await _estado(cliente, caso))["estado"] == ("asignado" if asignado else "disponible")
    if asignado:
        devuelta = await _post(cliente, caso, "devoluciones")
        assert devuelta["id"] == asignacion["id"]
        assert devuelta["devuelta_en"] and devuelta["devuelto_por"]
        assert (await _estado(cliente, caso))["estado"] == "disponible"
    baja = await _post(
        cliente, caso, "bajas", {"motivo": "Fin de vida", "fecha_baja": "2026-11-22"}
    )
    assert baja["autorizada_por"] == str(caso["usuario"]["id"])
    assert (await _estado(cliente, caso))["estado"] == "de baja"
    for ruta, datos in [
        ("asignaciones", {"empleado_id": caso["empleado"], "observacion": "Entrega"}),
        ("traslados", {"ubicacion_destino_id": caso["destino"], "observacion": "Mover"}),
        ("mantenimientos", _mantenimiento()),
        ("bajas", {"motivo": "Repetida", "fecha_baja": "2026-11-22"}),
    ]:
        await _post(cliente, caso, ruta, datos, status=409)
    h = await cliente.get(f"/api/v1/activos/{caso['id']}/movimientos", headers=caso["headers"])
    movimientos = h.json()["items"]
    assert h.json()["total"] == (5 if asignado else 3)
    auditorias = consulta(
        "SELECT detalle FROM audit_logs WHERE entidad_id=:id AND accion LIKE 'movimiento_%'",
        id=caso["id"],
    )
    assert {a.detalle["movimiento_id"] for a in auditorias} == {m["id"] for m in movimientos}
    assert all(m["actor_id"] == str(caso["usuario"]["id"]) for m in movimientos)
    for m in movimientos:
        campo, tabla = next(
            (campo, tabla)
            for campo, tabla in [
                ("asignacion_id", "asignaciones"),
                ("traslado_id", "traslados"),
                ("mantenimiento_id", "mantenimientos"),
                ("baja_id", "bajas"),
            ]
            if m[campo]
        )
        detalle = await cliente.get(f"/api/v1/{tabla}/{m[campo]}", headers=caso["headers"])
        assert detalle.status_code == 200
    pagina = await cliente.get(
        f"/api/v1/activos/{caso['id']}/movimientos?offset=1&limit=1", headers=caso["headers"]
    )
    assert len(pagina.json()["items"]) == 1


async def _editar_empleado(cliente, caso, admin, status=200, **cambios):
    r = await cliente.get(f"/api/v1/empleados/{caso['empleado']}", headers=caso["headers"])
    assert r.status_code == 200
    actual = r.json()
    datos = {
        campo: actual[campo]
        for campo in ("documento", "nombre_completo", "ubicacion_id", "cargo", "correo", "activo")
    }
    r = await cliente.put(
        f"/api/v1/empleados/{caso['empleado']}",
        headers=autorizacion(admin["access"]),
        json={**datos, **cambios},
    )
    assert r.status_code == status, r.text
    return r.json()


def _snapshot_politica(consulta):
    return tuple(
        consulta(sql)
        for sql in (
            "SELECT * FROM empleados ORDER BY id",
            "SELECT * FROM activos ORDER BY id",
            "SELECT * FROM asignaciones ORDER BY id",
            "SELECT * FROM traslados ORDER BY id",
            "SELECT * FROM movimientos ORDER BY id",
            "SELECT * FROM audit_logs ORDER BY id",
        )
    )


async def test_politica_a_devolver_cambiar_trasladar_confirmar_reasignar(
    cliente, caso, admin, consulta
):
    inicial = await _post(
        cliente,
        caso,
        "asignaciones",
        {"empleado_id": caso["empleado"], "observacion": "Entrega inicial"},
    )
    assert inicial["ubicacion_id"] == caso["origen"]
    antes = _snapshot_politica(consulta)
    for destino in (caso["origen"], caso["destino"]):
        await _post(
            cliente,
            caso,
            "traslados",
            {"ubicacion_destino_id": destino, "observacion": "No se traslada asignado"},
            status=409,
        )
    await _editar_empleado(
        cliente, caso, admin, status=409, ubicacion_id=caso["destino"], cargo="No debe persistir"
    )
    assert _snapshot_politica(consulta) == antes

    devuelta = await _post(cliente, caso, "devoluciones", {"observacion": "Devolver para reubicar"})
    assert devuelta["id"] == inicial["id"] and devuelta["devuelta_en"]
    activo = await _estado(cliente, caso)
    assert activo["estado"] == "disponible" and activo["ubicacion_id"] == caso["origen"]
    empleado = await _editar_empleado(cliente, caso, admin, ubicacion_id=caso["destino"])
    assert empleado["ubicacion_id"] == caso["destino"]
    assert (await _estado(cliente, caso))["ubicacion_id"] == caso["origen"]
    # RN-044: no se asigna ni se reubica implicitamente cuando las ubicaciones difieren.
    antes = _snapshot_politica(consulta)
    await _post(
        cliente,
        caso,
        "asignaciones",
        {"empleado_id": caso["empleado"], "observacion": "Aun en origen"},
        status=409,
    )
    assert _snapshot_politica(consulta) == antes

    traslado = await _post(
        cliente,
        caso,
        "traslados",
        {"ubicacion_destino_id": caso["destino"], "observacion": "Traslado explicito"},
    )
    assert traslado["estado_activo_previo"] == "disponible"
    activo = await _estado(cliente, caso)
    assert activo["estado"] == "en traslado" and activo["ubicacion_id"] == caso["origen"]
    assert not consulta("SELECT id FROM asignaciones WHERE devuelta_en IS NULL")
    await _post(
        cliente,
        caso,
        "asignaciones",
        {"empleado_id": caso["empleado"], "observacion": "Aun en transito"},
        status=409,
    )
    await _post(cliente, caso, "devoluciones", status=409)
    confirmado = await _post(cliente, caso, f"traslados/{traslado['id']}/confirmacion", status=200)
    assert confirmado["estado"] == "confirmado"
    activo = await _estado(cliente, caso)
    assert activo["estado"] == "disponible" and activo["ubicacion_id"] == caso["destino"]
    nueva = await _post(
        cliente,
        caso,
        "asignaciones",
        {"empleado_id": caso["empleado"], "observacion": "Reasignar en destino"},
    )
    assert nueva["id"] != inicial["id"] and nueva["ubicacion_id"] == caso["destino"]
    assert nueva["devuelta_en"] is None
    activo = await _estado(cliente, caso)
    assert activo["estado"] == "asignado" and activo["ubicacion_id"] == empleado["ubicacion_id"]
    assert len(consulta("SELECT id FROM asignaciones WHERE devuelta_en IS NULL")) == 1

    h = await cliente.get(f"/api/v1/activos/{caso['id']}/movimientos", headers=caso["headers"])
    assert h.status_code == 200 and h.json()["total"] == 5
    movimientos = list(reversed(h.json()["items"]))
    assert [m["tipo"] for m in movimientos] == [
        "asignacion",
        "devolucion",
        "traslado",
        "traslado",
        "asignacion",
    ]
    assert [(m["estado_anterior"], m["estado_nuevo"]) for m in movimientos] == [
        ("disponible", "asignado"),
        ("asignado", "disponible"),
        ("disponible", "en traslado"),
        ("en traslado", "disponible"),
        ("disponible", "asignado"),
    ]
    for m in movimientos[2:4]:
        assert m["ubicacion_origen_id"] == caso["origen"]
        assert m["ubicacion_destino_id"] == caso["destino"]
    auditorias = consulta(
        "SELECT actor_id, detalle FROM audit_logs WHERE entidad_id=:id "
        "AND accion LIKE 'movimiento_%'",
        id=caso["id"],
    )
    assert {a.detalle["movimiento_id"] for a in auditorias} == {m["id"] for m in movimientos}
    assert all(str(a.actor_id) == str(caso["usuario"]["id"]) for a in auditorias)
    cambios = consulta(
        "SELECT actor_id FROM audit_logs WHERE entidad_id=:id AND accion='catalogo_actualizado'",
        id=caso["empleado"],
    )
    assert len(cambios) == 1 and cambios[0].actor_id == admin["usuario"]["id"]
    antes = _snapshot_politica(consulta)
    await _editar_empleado(cliente, caso, admin, status=409, ubicacion_id=caso["origen"])
    assert _snapshot_politica(consulta) == antes


async def test_traslado_disponible_mantiene_origen_hasta_confirmacion(cliente, caso):
    traslado = await _post(
        cliente,
        caso,
        "traslados",
        {"ubicacion_destino_id": caso["destino"], "observacion": "Traslado"},
    )
    activo = await _estado(cliente, caso)
    assert activo["estado"] == "en traslado" and activo["ubicacion_id"] == caso["origen"]
    await _post(
        cliente,
        caso,
        "traslados",
        {"ubicacion_destino_id": caso["origen"], "observacion": "Segundo"},
        status=409,
    )
    await _post(cliente, caso, f"traslados/{traslado['id']}/confirmacion", status=200)
    activo = await _estado(cliente, caso)
    assert activo["estado"] == "disponible" and activo["ubicacion_id"] == caso["destino"]
    await _post(cliente, caso, f"traslados/{traslado['id']}/confirmacion", status=409)


@pytest.mark.parametrize(
    "roles", [("admin",), ("tecnico",), ("auditor",), ("encargado",), ("admin", "encargado")]
)
async def test_permisos_por_operacion(cliente, caso, crear_usuario, roles):
    correo = "-".join(roles) + "@permisos.b3"
    crear_usuario(correo, roles=roles)
    _, token, _ = await sesion_valida(cliente, correo, PASSWORD_PRUEBA)
    headers = autorizacion(token)
    lectura = await cliente.get(f"/api/v1/activos/{caso['id']}/movimientos", headers=headers)
    assert lectura.status_code == 200
    operador = bool({"encargado", "tecnico"} & set(roles))
    operaciones = [
        ("devoluciones", {"observacion": "x"}),
        ("traslados", {"observacion": "x", "ubicacion_destino_id": caso["origen"]}),
        ("traslados/" + str(uuid4()) + "/confirmacion", {"observacion": "x"}),
        (
            "mantenimientos/" + str(uuid4()) + "/cierre",
            {"observacion": "x", "fecha_cierre": "2026-11-22T12:00:00Z"},
        ),
    ]
    for ruta, datos in operaciones:
        r = await cliente.post(f"/api/v1/activos/{caso['id']}/{ruta}", headers=headers, json=datos)
        assert r.status_code == (409 if operador else 403), r.text
    r = await cliente.post(
        f"/api/v1/activos/{caso['id']}/asignaciones",
        headers=headers,
        json={"empleado_id": caso["empleado"], "observacion": "Entrega"},
    )
    assert r.status_code == (201 if operador else 403), r.text
    r = await cliente.post(
        f"/api/v1/activos/{caso['id']}/mantenimientos", headers=headers, json=_mantenimiento()
    )
    assert r.status_code == (201 if operador else 403), r.text
    # La baja exige encargado incluso cuando el activo no permite la transicion.
    r = await cliente.post(
        f"/api/v1/activos/{caso['id']}/bajas",
        headers=headers,
        json={"motivo": "Fin", "fecha_baja": "2026-11-22"},
    )
    assert r.status_code == (409 if "encargado" in roles else 403), r.text


async def test_baja_solo_encargado_y_sin_asignacion(cliente, caso, consulta):
    await _post(
        cliente, caso, "asignaciones", {"empleado_id": caso["empleado"], "observacion": "Entrega"}
    )
    await _post(cliente, caso, "bajas", {"motivo": "Fin", "fecha_baja": "2026-11-22"}, status=409)
    assert not consulta("SELECT id FROM bajas")
    assert (await _estado(cliente, caso))["estado"] == "asignado"


async def test_validacion_sin_mutaciones(cliente, caso, admin, consulta):
    def snapshot():
        return [
            consulta("SELECT estado, ubicacion_id FROM activos WHERE id=:id", id=caso["id"]),
            consulta("SELECT id FROM movimientos"),
            consulta("SELECT id FROM audit_logs"),
        ]

    await _editar_empleado(cliente, caso, admin, activo=False)
    antes = snapshot()
    await _post(
        cliente,
        caso,
        "asignaciones",
        {"empleado_id": str(uuid4()), "observacion": "Inexistente"},
        status=404,
    )
    await _post(
        cliente,
        caso,
        "asignaciones",
        {"empleado_id": caso["empleado"], "observacion": "Inactivo"},
        status=409,
    )
    await _post(cliente, caso, "devoluciones", status=409)
    await _post(
        cliente,
        caso,
        "traslados",
        {"ubicacion_destino_id": caso["origen"], "observacion": "Mismo"},
        status=409,
    )
    await _post(
        cliente,
        caso,
        "traslados",
        {"ubicacion_destino_id": str(uuid4()), "observacion": "Inexistente"},
        status=404,
    )
    for datos in [
        {"motivo": "  ", "fecha_baja": "2026-11-22"},
        {"motivo": "Fin"},
    ]:
        await _post(cliente, caso, "bajas", datos, status=422)
    for cambios in [
        {"tipo": "otro"},
        {"costo": "-1"},
        {"tecnico": None},
        {"descripcion": " "},
        {"fecha_inicio": "2026-11-22T12:00:00"},
        {"archivo": "contenido"},
    ]:
        await _post(cliente, caso, "mantenimientos", {**_mantenimiento(), **cambios}, status=422)
    assert snapshot() == antes
    no_existe = {**caso, "id": str(uuid4())}
    await _post(cliente, no_existe, "devoluciones", status=404)
    r = await cliente.get(f"/api/v1/activos/{no_existe['id']}/movimientos", headers=caso["headers"])
    assert r.status_code == 404
    for tabla in ("asignaciones", "traslados", "mantenimientos", "bajas"):
        r = await cliente.get(f"/api/v1/{tabla}/{uuid4()}", headers=caso["headers"])
        assert r.status_code == 404


async def test_fallo_auditoria_revierte_todo(cliente, caso, monkeypatch, consulta):
    from app.exceptions.errors import Conflicto
    from app.repositories import audit_repo

    def rechazar(*args, **kwargs):
        raise Conflicto("Fallo de auditoria simulado")

    monkeypatch.setattr(audit_repo, "registrar", rechazar)
    await _post(
        cliente,
        caso,
        "asignaciones",
        {"empleado_id": caso["empleado"], "observacion": "No debe persistir"},
        status=409,
    )
    assert (await _estado(cliente, caso))["estado"] == "disponible"
    assert not consulta("SELECT id FROM asignaciones")
    assert not consulta("SELECT id FROM movimientos")


async def test_cierre_invalido_referencia_y_doble_cierre(cliente, caso, consulta):
    mantenimiento = await _post(cliente, caso, "mantenimientos", _mantenimiento())
    datos = {"observacion": "Cerrar", "fecha_cierre": "2026-11-19T12:00:00Z"}
    await _post(cliente, caso, f"mantenimientos/{mantenimiento['id']}/cierre", datos, status=422)
    assert (await _estado(cliente, caso))["estado"] == "en mantenimiento"
    assert len(consulta("SELECT id FROM movimientos")) == 1
    datos["fecha_cierre"] = "2026-11-21T12:00:00Z"
    await _post(cliente, caso, f"mantenimientos/{uuid4()}/cierre", datos, status=404)
    await _post(cliente, caso, f"mantenimientos/{mantenimiento['id']}/cierre", datos, status=200)
    await _post(cliente, caso, f"mantenimientos/{mantenimiento['id']}/cierre", datos, status=409)


async def test_unicidad_y_concurrencia(cliente, caso, motor_app, consulta):
    from app.exceptions.errors import Conflicto
    from app.models.movimiento import Asignacion
    from app.models.usuario import Usuario
    from app.schemas.movimiento import AsignacionCrear
    from app.services.movimiento_service import operar

    barrera = Barrier(2)

    def asignar():
        with Session(motor_app) as sesion:
            actor = sesion.get(Usuario, caso["usuario"]["id"])
            barrera.wait(timeout=10)
            try:
                operar(
                    sesion,
                    activo_id=caso["id"],
                    operacion="asignacion",
                    actor=actor,
                    datos=AsignacionCrear(empleado_id=caso["empleado"], observacion="Concurrente"),
                )
                return 201
            except Conflicto:
                return 409

    with ThreadPoolExecutor(max_workers=2) as pool:
        resultados = list(pool.map(lambda _: asignar(), range(2)))
    assert sorted(resultados) == [201, 409]
    assert len(consulta("SELECT id FROM movimientos")) == 1
    with Session(motor_app) as sesion:
        asignacion = sesion.scalar(select(Asignacion))
        sesion.add(
            Asignacion(
                activo_id=asignacion.activo_id,
                empleado_id=asignacion.empleado_id,
                ubicacion_id=asignacion.ubicacion_id,
                asignado_por=asignacion.asignado_por,
                observaciones="Duplicada",
            )
        )
        with pytest.raises(IntegrityError) as exc:
            sesion.flush()
        assert exc.value.orig.sqlstate == "23505"
        assert exc.value.orig.diag.constraint_name == "ux_asignacion_activa"
        sesion.rollback()


def test_contrato_openapi(aplicacion):
    esquema = aplicacion.openapi()
    assert esquema == json.loads((Path(__file__).parents[1] / "openapi.json").read_text("utf-8"))
    rutas = esquema["paths"]
    base = "/api/v1/activos/{activo_id}"
    for ruta in ["asignaciones", "devoluciones", "traslados", "mantenimientos", "bajas"]:
        endpoint = rutas[f"{base}/{ruta}"]["post"]
        assert {"201", "401", "403", "404", "409", "422"} <= endpoint["responses"].keys()
        assert endpoint["security"]
        assert "delete" not in rutas[f"{base}/{ruta}"]
    assert "get" in rutas[f"{base}/movimientos"]
    assert (
        not {"estado"} & esquema["components"]["schemas"]["ActivoActualizar"]["properties"].keys()
    )


async def test_historia_append_only_y_baja_irreversible(cliente, caso, motor_migrador):

    await _post(cliente, caso, "bajas", {"motivo": "Fin", "fecha_baja": "2026-11-22"})
    for sql in [
        "UPDATE movimientos SET observacion='alterado'",
        "DELETE FROM movimientos",
        "UPDATE activos SET estado='disponible'",
    ]:
        with motor_migrador.begin() as conn:
            with pytest.raises(IntegrityError):
                conn.execute(text(sql))


@pytest.mark.parametrize("roles", [("encargado",), ("admin", "encargado")])
async def test_baja_permitida_con_roles_acumulados(cliente, caso, crear_usuario, roles):
    correo = "-".join(roles) + "@baja.b3"
    crear_usuario(correo, roles=roles)
    _, token, _ = await sesion_valida(cliente, correo, PASSWORD_PRUEBA)
    r = await cliente.post(
        f"/api/v1/activos/{caso['id']}/bajas",
        headers=autorizacion(token),
        json={"motivo": "Retiro autorizado", "fecha_baja": "2026-11-22"},
    )
    assert r.status_code == 201, r.text
    assert (await _estado(cliente, caso))["estado"] == "de baja"


async def test_auditoria_integridad_revierte_mutacion(cliente, caso, monkeypatch, consulta):
    from app.models.audit_log import AuditLog
    from app.repositories import audit_repo

    def rechazar(sesion, **kwargs):
        sesion.add(AuditLog(accion="accion_no_permitida"))
        sesion.flush()

    monkeypatch.setattr(audit_repo, "registrar", rechazar)
    await _post(cliente, caso, "mantenimientos", _mantenimiento(), status=409)
    assert (await _estado(cliente, caso))["estado"] == "disponible"
    assert not consulta("SELECT id FROM mantenimientos")
    assert not consulta("SELECT id FROM movimientos")


async def test_destino_inactivo_al_abrir_y_confirmar(cliente, caso, ejecutar, consulta):
    datos = {"observacion": "Mover", "ubicacion_destino_id": caso["destino"]}
    ejecutar("UPDATE ubicaciones SET activa=false WHERE id=:id", id=caso["destino"])
    await _post(cliente, caso, "traslados", datos, status=409)
    ejecutar("UPDATE ubicaciones SET activa=true WHERE id=:id", id=caso["destino"])
    traslado = await _post(cliente, caso, "traslados", datos)
    ejecutar("UPDATE ubicaciones SET activa=false WHERE id=:id", id=caso["destino"])
    await _post(cliente, caso, f"traslados/{traslado['id']}/confirmacion", status=409)
    activo = await _estado(cliente, caso)
    assert activo["estado"] == "en traslado"
    assert activo["ubicacion_id"] == caso["origen"]
    assert len(consulta("SELECT id FROM movimientos")) == 1
    await _post(cliente, caso, f"traslados/{uuid4()}/confirmacion", status=404)


@pytest.mark.parametrize("proceso", ["traslados", "mantenimientos"])
async def test_referencia_de_otro_activo_se_rechaza(cliente, caso, proceso, consulta):
    original = await _estado(cliente, caso)
    r = await cliente.post(
        "/api/v1/activos",
        headers=caso["headers"],
        json={
            "categoria_id": original["categoria_id"],
            "ubicacion_id": caso["origen"],
            "marca": "Dell",
            "modelo": "Y",
            "serial": "SEGUNDO-B3",
        },
    )
    assert r.status_code == 201
    otro = {**caso, "id": r.json()["id"]}
    datos = (
        _mantenimiento()
        if proceso == "mantenimientos"
        else {"observacion": "Mover", "ubicacion_destino_id": caso["destino"]}
    )
    primero = await _post(cliente, caso, proceso, datos)
    segundo = await _post(cliente, otro, proceso, datos)
    sufijo = "cierre" if proceso == "mantenimientos" else "confirmacion"
    cierre = {"observacion": "Cerrar"}
    if proceso == "mantenimientos":
        cierre["fecha_cierre"] = "2026-11-22T12:00:00Z"
    await _post(cliente, caso, f"{proceso}/{segundo['id']}/{sufijo}", cierre, status=404)
    assert len(consulta("SELECT id FROM movimientos")) == 2
    await _post(cliente, caso, f"{proceso}/{primero['id']}/{sufijo}", cierre, status=200)


@pytest.mark.parametrize("estado", ["en traslado", "en mantenimiento", "de baja"])
async def test_estado_impide_operaciones_incompatibles(cliente, caso, estado, consulta):
    if estado == "en traslado":
        await _post(
            cliente,
            caso,
            "traslados",
            {"observacion": "Mover", "ubicacion_destino_id": caso["destino"]},
        )
    elif estado == "en mantenimiento":
        await _post(cliente, caso, "mantenimientos", _mantenimiento())
    else:
        await _post(cliente, caso, "bajas", {"motivo": "Fin", "fecha_baja": "2026-11-22"})
    antes = consulta("SELECT id FROM audit_logs")
    for ruta, datos in [
        ("asignaciones", {"observacion": "Entrega", "empleado_id": caso["empleado"]}),
        ("devoluciones", {"observacion": "Devolver"}),
        ("traslados", {"observacion": "Mover", "ubicacion_destino_id": caso["destino"]}),
        ("mantenimientos", _mantenimiento()),
        ("bajas", {"motivo": "Fin", "fecha_baja": "2026-11-22"}),
    ]:
        await _post(cliente, caso, ruta, datos, status=409)
    assert consulta("SELECT id FROM audit_logs") == antes
    assert len(consulta("SELECT id FROM movimientos")) == 1


async def test_crud_no_altera_origen_en_transito(cliente, caso):
    await _post(
        cliente,
        caso,
        "traslados",
        {"observacion": "Mover", "ubicacion_destino_id": caso["destino"]},
    )
    original = await _estado(cliente, caso)
    r = await cliente.put(
        f"/api/v1/activos/{caso['id']}",
        headers=caso["headers"],
        json={
            "ubicacion_id": caso["destino"],
            "marca": "Modificada",
            "codigo_externo": None,
            "proveedor": None,
            "numero_factura": None,
            "valor_compra": None,
            "fecha_adquisicion": None,
            "observaciones": None,
            "modelo": original["modelo"],
            "serial": original["serial"],
            "atributos": {},
        },
    )
    assert r.status_code == 409, r.text
    actual = await _estado(cliente, caso)
    assert actual["ubicacion_id"] == caso["origen"]
    assert actual["marca"] == original["marca"]


@pytest.mark.parametrize("mantenimiento", [False, True])
async def test_ubicacion_empleado_bloqueada_por_cualquier_asignacion_activa(
    cliente, caso, admin, consulta, mantenimiento
):
    original = await _estado(cliente, caso)
    r = await cliente.post(
        "/api/v1/activos",
        headers=caso["headers"],
        json={
            "categoria_id": original["categoria_id"],
            "ubicacion_id": caso["origen"],
            "marca": "Dell",
            "modelo": "Segundo",
            "serial": "SEGUNDO-POLITICA-A",
        },
    )
    assert r.status_code == 201
    otro = {**caso, "id": r.json()["id"]}
    for activo in (caso, otro):
        await _post(
            cliente,
            activo,
            "asignaciones",
            {"empleado_id": caso["empleado"], "observacion": "Entrega"},
        )
    await _post(cliente, caso, "devoluciones")
    if mantenimiento:
        await _post(cliente, otro, "mantenimientos", _mantenimiento())
    antes = _snapshot_politica(consulta)
    await _editar_empleado(cliente, caso, admin, status=409, ubicacion_id=caso["destino"])
    assert _snapshot_politica(consulta) == antes
    # Cambiar otros datos, manteniendo ubicacion, sigue permitido.
    empleado = await _editar_empleado(cliente, caso, admin, cargo="Cargo revisado")
    assert empleado["cargo"] == "Cargo revisado"
    assert empleado["ubicacion_id"] == caso["origen"]


async def test_asignacion_y_cambio_ubicacion_empleado_concurrentes_api(
    cliente, caso, admin, aplicacion, consulta
):
    import asyncio

    import httpx

    r = await cliente.get(f"/api/v1/empleados/{caso['empleado']}", headers=caso["headers"])
    actual = r.json()
    datos = {
        k: actual[k]
        for k in ("documento", "nombre_completo", "ubicacion_id", "cargo", "correo", "activo")
    }
    datos["ubicacion_id"] = caso["destino"]
    barrera = Barrier(2)

    def peticion(asignar):
        async def ejecutar():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=aplicacion), base_url="http://testserver"
            ) as http:
                if asignar:
                    return await http.post(
                        f"/api/v1/activos/{caso['id']}/asignaciones",
                        headers=caso["headers"],
                        json={"empleado_id": caso["empleado"], "observacion": "Concurrente"},
                    )
                return await http.put(
                    f"/api/v1/empleados/{caso['empleado']}",
                    headers=autorizacion(admin["access"]),
                    json=datos,
                )

        barrera.wait(timeout=10)
        return asyncio.run(ejecutar())

    with ThreadPoolExecutor(max_workers=2) as pool:
        asignar, cambiar = pool.submit(peticion, True), pool.submit(peticion, False)
        respuestas = asignar.result(timeout=15), cambiar.result(timeout=15)
    estados = [r.status_code for r in respuestas]
    assert estados in ([201, 409], [409, 200]), [r.text for r in respuestas]
    activo = await _estado(cliente, caso)
    r = await cliente.get(f"/api/v1/empleados/{caso['empleado']}", headers=caso["headers"])
    empleado = r.json()
    if estados[0] == 201:
        assert activo["estado"] == "asignado"
        assert activo["ubicacion_id"] == empleado["ubicacion_id"] == caso["origen"]
        assert len(consulta("SELECT id FROM asignaciones WHERE devuelta_en IS NULL")) == 1
        assert len(consulta("SELECT id FROM movimientos")) == 1
        assert not consulta("SELECT id FROM audit_logs WHERE accion='catalogo_actualizado'")
    else:
        assert activo["estado"] == "disponible" and activo["ubicacion_id"] == caso["origen"]
        assert empleado["ubicacion_id"] == caso["destino"]
        assert not consulta("SELECT id FROM asignaciones")
        assert not consulta("SELECT id FROM movimientos")
        assert len(consulta("SELECT id FROM audit_logs WHERE accion='catalogo_actualizado'")) == 1
