"""Propuestas manuales: RBAC, revision humana, duplicados, lotes y auditoria real."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.models.documento import Documento
from app.models.propuesta import Propuesta
from tests.helpers import PASSWORD_PRUEBA, autorizacion, sesion_valida

RUTA = "/api/v1/propuestas"
CRITICOS = ["serial", "numero_factura", "valor_compra"]


@pytest.fixture
async def operador(cliente, crear_usuario, crear_categoria, jerarquia):
    usuario = crear_usuario("operador@propuestas.test", roles=("encargado",))
    _, token, _ = await sesion_valida(cliente, usuario["correo"], PASSWORD_PRUEBA)
    return {
        "headers": autorizacion(token),
        "usuario": usuario,
        "datos": {
            "categoria_id": str(
                crear_categoria("PRP", esquema={"ram": {"tipo": "numero", "requerido": True}})["id"]
            ),
            "datos": {
                "ubicacion_id": str(jerarquia["ubicacion"]["id"]),
                "marca": "Dell",
                "modelo": "X",
                "serial": " sn-prp ",
                "atributos": {"ram": 16},
            },
        },
    }


async def crear(cliente, operador, *, serial=None, datos=None):
    cuerpo = json.loads(json.dumps(datos or operador["datos"]))
    if serial is not None:
        cuerpo["datos"]["serial"] = serial
    respuesta = await cliente.post(RUTA, headers=operador["headers"], json=cuerpo)
    assert respuesta.status_code == 201, respuesta.text
    return respuesta.json()


async def revisar(cliente, operador, propuesta, campos=None):
    respuesta = await cliente.post(
        f"{RUTA}/{propuesta['id']}/revisar",
        headers=operador["headers"],
        json={"campos": campos or CRITICOS},
    )
    assert respuesta.status_code == 200, respuesta.text
    return respuesta.json()


async def aprobar(cliente, operador, propuesta, cuerpo=None):
    return await cliente.post(
        f"{RUTA}/{propuesta['id']}/aprobar", headers=operador["headers"], json=cuerpo or {}
    )


@pytest.mark.parametrize("rol", ["admin", "tecnico", "auditor"])
async def test_rbac_todas_las_rutas(cliente, crear_usuario, rol):
    correo = f"{rol}@propuestas.test"
    crear_usuario(correo, roles=(rol,))
    _, token, _ = await sesion_valida(cliente, correo, PASSWORD_PRUEBA)
    headers = autorizacion(token)
    pid = str(uuid4())
    casos = [
        ("GET", "", None),
        ("POST", "", {}),
        ("POST", "/aprobar-lote", {"propuesta_ids": [pid]}),
        ("GET", f"/{pid}", None),
        ("PUT", f"/{pid}", {}),
        ("GET", f"/{pid}/duplicados", None),
        ("POST", f"/{pid}/revisar", {"campos": CRITICOS}),
        ("POST", f"/{pid}/aprobar", {}),
        ("POST", f"/{pid}/rechazar", {"motivo": "Error"}),
        ("POST", f"/{pid}/duplicada", {"justificacion": "Repetida"}),
        ("POST", f"/{pid}/vincular", {"activo_id": pid, "justificacion": "Repetida"}),
    ]
    for metodo, sufijo, datos in casos:
        r = await cliente.request(metodo, RUTA + sufijo, headers=headers, json=datos)
        assert r.status_code == 403, (metodo, sufijo, r.text)
        assert r.headers["content-type"].startswith("application/problem+json")
    assert (await cliente.get(RUTA)).status_code == 401


async def test_borrador_revision_aprobacion_propia_y_terminalidad(cliente, operador, consulta):
    p = await crear(cliente, operador)
    assert p["estado"] == "pendiente" and p["origen"] == "manual"
    assert p["datos"]["serial"] == "SN-PRP" and not p["revision_campos"]
    assert consulta("SELECT count(*) FROM activos")[0][0] == 0
    assert (await aprobar(cliente, operador, p)).status_code == 409
    p = await revisar(cliente, operador, p, ["serial"])
    assert p["revision_campos"]["serial"]["revisado_por"] == str(operador["usuario"]["id"])
    assert (await aprobar(cliente, operador, p)).status_code == 409
    p = await revisar(cliente, operador, p)
    r = await aprobar(cliente, operador, p)
    assert r.status_code == 200, r.text
    p = r.json()
    assert (
        p["estado"] == "aprobada" and p["activo_creado_id"] and p["revisado_por"] == p["creado_por"]
    )
    activo = (
        await cliente.get(f"/api/v1/activos/{p['activo_creado_id']}", headers=operador["headers"])
    ).json()
    assert activo["estado"] == "disponible" and activo["codigo_interno"] == "TI-PRP-00001"
    assert activo["categoria_id"] == p["categoria_id"] and activo["serial"] == "SN-PRP"
    for accion, datos in [
        ("aprobar", {}),
        ("rechazar", {"motivo": "No"}),
        ("revisar", {"campos": CRITICOS}),
        ("duplicada", {"justificacion": "No"}),
        ("vincular", {"activo_id": activo["id"], "justificacion": "No"}),
    ]:
        assert (
            await cliente.post(
                f"{RUTA}/{p['id']}/{accion}", headers=operador["headers"], json=datos
            )
        ).status_code == 409
    assert (
        await cliente.put(f"{RUTA}/{p['id']}", headers=operador["headers"], json=operador["datos"])
    ).status_code == 409
    logs = consulta(
        "SELECT accion, actor_id, actor_correo, ip::text, detalle FROM "
        "audit_logs WHERE entidad_tipo='propuesta' ORDER BY ocurrido_en"
    )
    assert {fila[0] for fila in logs} >= {
        "propuesta_creada",
        "propuesta_revisada",
        "propuesta_aprobada",
    }
    assert all(str(fila[1]) == p["creado_por"] and fila[2] and fila[3] for fila in logs)
    assert consulta("SELECT count(*) FROM activos")[0][0] == 1


async def test_incompleta_rechazo_y_motivo(cliente, operador, consulta):
    p = await crear(cliente, operador, datos={"datos": {"marca": "Parcial"}})
    assert p["categoria_id"] is None and p["estado"] == "pendiente"
    r = await cliente.post(
        f"{RUTA}/{p['id']}/rechazar",
        headers=operador["headers"],
        json={"motivo": "Falta informacion"},
    )
    assert r.status_code == 409
    await revisar(cliente, operador, p)
    assert (await aprobar(cliente, operador, p)).status_code == 422
    for motivo in ["", "   ", "x" * 4001]:
        r = await cliente.post(
            f"{RUTA}/{p['id']}/rechazar", headers=operador["headers"], json={"motivo": motivo}
        )
        assert r.status_code == 422
    r = await cliente.post(
        f"{RUTA}/{p['id']}/rechazar",
        headers=operador["headers"],
        json={"motivo": "Datos incompletos"},
    )
    assert r.status_code == 200 and r.json()["estado"] == "rechazada"
    assert r.json()["motivo_rechazo"] == "Datos incompletos" and r.json()["revisado_en"]
    assert (await aprobar(cliente, operador, p)).status_code == 409
    assert consulta("SELECT count(*) FROM activos")[0][0] == 0


async def test_editar_invalida_revision_y_categoria(cliente, operador, crear_categoria):
    p = await crear(cliente, operador)
    p = await revisar(cliente, operador, p, [*CRITICOS, "marca", "atributos.ram"])
    datos = json.loads(json.dumps(operador["datos"]))
    datos["datos"]["serial"] = "NUEVO"
    r = await cliente.put(f"{RUTA}/{p['id']}", headers=operador["headers"], json=datos)
    assert r.status_code == 200, r.text
    p = r.json()
    assert "serial" not in p["revision_campos"] and "marca" in p["revision_campos"]
    assert p["revisado_por"] is None
    assert (await aprobar(cliente, operador, p)).status_code == 409
    datos["categoria_id"] = str(crear_categoria("OTR")["id"])
    r = await cliente.put(f"{RUTA}/{p['id']}", headers=operador["headers"], json=datos)
    assert "atributos.ram" not in r.json()["revision_campos"]
    await revisar(cliente, operador, p)
    assert (await aprobar(cliente, operador, p)).status_code == 200


@pytest.mark.parametrize("atributos", [{}, {"ram": "dieciseis"}, {"ram": True}])
async def test_validacion_dinamica_rollback(cliente, operador, consulta, atributos):
    operador["datos"]["datos"]["atributos"] = atributos
    p = await crear(cliente, operador)
    await revisar(cliente, operador, p)
    antes = consulta("SELECT count(*) FROM audit_logs")[0][0]
    r = await aprobar(cliente, operador, p)
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "atributos.ram"
    assert consulta("SELECT count(*) FROM activos")[0][0] == 0
    assert consulta("SELECT count(*) FROM contadores_activo")[0][0] == 0
    assert consulta("SELECT count(*) FROM audit_logs")[0][0] == antes


async def test_duplicados_vinculo_reapertura_forzado(cliente, operador, consulta):
    operador["datos"]["datos"].update(proveedor="Proveedor", numero_factura="F-1")
    primero = await crear(cliente, operador)
    await revisar(cliente, operador, primero)
    r = await aprobar(cliente, operador, primero)
    assert r.status_code == 200
    activo_id = r.json()["activo_creado_id"]
    p = await crear(cliente, operador, serial="OTRO")
    assert p["candidato_duplicado_id"] == activo_id
    d = await cliente.get(f"{RUTA}/{p['id']}/duplicados", headers=operador["headers"])
    assert {"tipo": "activo", "id": activo_id} in d.json()["items"]
    await revisar(cliente, operador, p)
    assert (await aprobar(cliente, operador, p)).status_code == 409
    assert (await aprobar(cliente, operador, p, {"forzar": True})).status_code == 422
    assert (
        await aprobar(cliente, operador, p, {"forzar": True, "justificacion": "  "})
    ).status_code == 422
    r = await cliente.post(
        f"{RUTA}/{p['id']}/vincular",
        headers=operador["headers"],
        json={"activo_id": activo_id, "justificacion": "Misma factura"},
    )
    assert (
        r.status_code == 200
        and r.json()["estado"] == "duplicada"
        and r.json()["activo_creado_id"] is None
    )
    assert (
        await aprobar(cliente, operador, p, {"forzar": True, "justificacion": "Otro equipo"})
    ).status_code == 409
    p = await revisar(cliente, operador, p)
    assert p["activo_vinculado_id"] is None
    r = await aprobar(
        cliente, operador, p, {"forzar": True, "justificacion": "Factura compartida, otro equipo"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["forzado"] and r.json()["activo_creado_id"] != activo_id
    assert consulta("SELECT count(*) FROM activos")[0][0] == 2
    assert {
        fila[0] for fila in consulta("SELECT accion FROM audit_logs WHERE entidad_tipo='propuesta'")
    } >= {"propuesta_vinculada", "propuesta_forzada"}
    p = await crear(cliente, operador, serial=" sn-prp ")
    await revisar(cliente, operador, p)
    antes = consulta("SELECT count(*) FROM audit_logs")[0][0]
    assert (
        await aprobar(cliente, operador, p, {"forzar": True, "justificacion": "No salta unicidad"})
    ).status_code == 409
    assert consulta("SELECT count(*) FROM audit_logs")[0][0] == antes
    assert consulta("SELECT ultimo_consecutivo FROM contadores_activo")[0][0] == 2
    operador["datos"]["datos"]["codigo_interno"] = "TI-PRP-00001"
    p = await crear(cliente, operador, serial="CODIGO-DUP")
    await revisar(cliente, operador, p)
    assert (
        await aprobar(cliente, operador, p, {"forzar": True, "justificacion": "Codigo repetido"})
    ).status_code == 409


async def test_marcar_duplicada_y_validaciones(cliente, operador):
    p = await crear(cliente, operador)
    for sufijo, datos in [
        ("duplicada", {"justificacion": " "}),
        ("vincular", {"justificacion": "", "activo_id": str(uuid4())}),
        ("revisar", {"campos": ["inexistente"]}),
        ("revisar", {"campos": ["serial", "serial"]}),
    ]:
        r = await cliente.post(
            f"{RUTA}/{p['id']}/{sufijo}", headers=operador["headers"], json=datos
        )
        assert r.status_code == 422, r.text
    r = await cliente.post(
        f"{RUTA}/{p['id']}/vincular",
        headers=operador["headers"],
        json={"justificacion": "No existe", "activo_id": str(uuid4())},
    )
    assert r.status_code == 404
    r = await cliente.post(
        f"{RUTA}/{p['id']}/duplicada",
        headers=operador["headers"],
        json={"justificacion": "Repetida"},
    )
    assert r.status_code == 200 and r.json()["estado"] == "duplicada"
    assert (await aprobar(cliente, operador, p)).status_code == 409
    await revisar(cliente, operador, p)
    assert (await aprobar(cliente, operador, p)).status_code == 200
    assert (await cliente.get(f"{RUTA}/{uuid4()}", headers=operador["headers"])).status_code == 404
    r = await cliente.get(RUTA + "?estado=aprobada&offset=0&limit=1", headers=operador["headers"])
    assert r.status_code == 200 and r.json()["total"] == 1 and len(r.json()["items"]) == 1
    assert (await cliente.get(RUTA + "?limit=101", headers=operador["headers"])).status_code == 422


async def test_lote_atomico_error_tardio_y_exito(cliente, operador, consulta):
    p1 = await crear(cliente, operador, serial="LOTE-A")
    operador["datos"]["datos"]["atributos"] = {}
    p2 = await crear(cliente, operador, serial="LOTE-B")
    # Poner el invalido ultimo segun el orden de bloqueo para verificar rollback del alta previa.
    if p2["id"] < p1["id"]:
        operador["datos"]["datos"]["atributos"] = {"ram": 16}
        r = await cliente.put(
            f"{RUTA}/{p2['id']}",
            headers=operador["headers"],
            json={**operador["datos"], "datos": {**operador["datos"]["datos"], "serial": "LOTE-B"}},
        )
        assert r.status_code == 200
        operador["datos"]["datos"]["atributos"] = {}
        r = await cliente.put(
            f"{RUTA}/{p1['id']}",
            headers=operador["headers"],
            json={**operador["datos"], "datos": {**operador["datos"]["datos"], "serial": "LOTE-A"}},
        )
        assert r.status_code == 200
    for p in [p1, p2]:
        await revisar(cliente, operador, p)
    ids = [p1["id"], p2["id"]]
    antes = consulta("SELECT count(*) FROM audit_logs")[0][0]
    r = await cliente.post(
        RUTA + "/aprobar-lote", headers=operador["headers"], json={"propuesta_ids": ids}
    )
    assert r.status_code == 422, r.text
    assert consulta("SELECT count(*) FROM activos")[0][0] == 0
    assert consulta("SELECT count(*) FROM contadores_activo")[0][0] == 0
    assert consulta("SELECT count(*) FROM audit_logs")[0][0] == antes
    assert {fila[0] for fila in consulta("SELECT estado FROM propuestas")} == {"en_revision"}
    for p in [p1, p2]:
        r = await cliente.get(f"{RUTA}/{p['id']}", headers=operador["headers"])
        datos = {"categoria_id": r.json()["categoria_id"], "datos": r.json()["datos"]}
        datos["datos"]["atributos"] = {"ram": 16}
        assert (
            await cliente.put(f"{RUTA}/{p['id']}", headers=operador["headers"], json=datos)
        ).status_code == 200
        await revisar(cliente, operador, p)
    assert (
        await cliente.post(
            RUTA + "/aprobar-lote",
            headers=operador["headers"],
            json={"propuesta_ids": [ids[0], ids[0]]},
        )
    ).status_code == 422
    r = await cliente.post(
        RUTA + "/aprobar-lote", headers=operador["headers"], json={"propuesta_ids": ids}
    )
    assert r.status_code == 200, r.text
    assert len(r.json()["items"]) == 2 and UUID(r.json()["lote_aprobacion_id"])
    assert all(
        p["estado"] == "aprobada" and p["lote_aprobacion_id"] == r.json()["lote_aprobacion_id"]
        for p in r.json()["items"]
    )
    assert consulta("SELECT ultimo_consecutivo FROM contadores_activo")[0][0] == 2

async def test_bandeja_y_detalle_incluyen_propuesta_ocr_y_documento(
    cliente, operador, motor_migrador
):
    documento = Documento(
        tipo="factura",
        fuente="sharepoint",
        clave_fuente="drive/item-ocr",
        enlace="https://tenant.sharepoint.com/documentos/factura.pdf",
        nombre="factura-ocr.pdf",
        mime_type="application/pdf",
        sha256=uuid4().hex + uuid4().hex,
        tamanio_bytes=512,
        registrado_por=operador["usuario"]["id"],
    )
    with Session(motor_migrador) as sesion:
        sesion.add(documento)
        sesion.flush()
        propuesta = Propuesta(
            origen="ocr",
            documento_id=documento.id,
            creado_por=operador["usuario"]["id"],
            datos={"modelo": "Laptop Latitude", "serial": "SN-OCR"},
            confianzas_campos={"modelo": 0.93, "serial": 0.72},
        )
        sesion.add(propuesta)
        sesion.commit()
        propuesta_id = propuesta.id
        documento_id = documento.id

    lista = await cliente.get(RUTA, headers=operador["headers"])
    assert lista.status_code == 200, lista.text
    item = next(fila for fila in lista.json()["items"] if fila["id"] == str(propuesta_id))
    assert item["origen"] == "ocr"
    assert item["documento"] == {
        "id": str(documento_id),
        "nombre": "factura-ocr.pdf",
        "enlace": "https://tenant.sharepoint.com/documentos/factura.pdf",
    }
    assert item["confianzas_campos"] == {"modelo": 0.93, "serial": 0.72}

    detalle = await cliente.get(f"{RUTA}/{propuesta_id}", headers=operador["headers"])
    assert detalle.status_code == 200, detalle.text
    assert detalle.json()["documento"]["id"] == str(documento_id)


async def test_edicion_ocr_invalida_confianza_de_valores_modificados(
    cliente, operador, motor_migrador
):
    documento = Documento(
        tipo="factura",
        fuente="sharepoint",
        clave_fuente="drive/item-ocr-edit",
        enlace="https://tenant.sharepoint.com/documentos/factura-edit.pdf",
        nombre="factura-edit.pdf",
        mime_type="application/pdf",
        sha256=uuid4().hex + uuid4().hex,
        tamanio_bytes=512,
        registrado_por=operador["usuario"]["id"],
    )
    with Session(motor_migrador) as sesion:
        sesion.add(documento)
        sesion.flush()
        propuesta = Propuesta(
            origen="ocr",
            documento_id=documento.id,
            creado_por=operador["usuario"]["id"],
            categoria_id=UUID(operador["datos"]["categoria_id"]),
            datos={
                "ubicacion_id": operador["datos"]["datos"]["ubicacion_id"],
                "marca": "Dell",
                "modelo": "Latitude",
                "serial": "SN-OCR",
            },
            confianzas_campos={"marca": 0.91, "modelo": 0.88, "serial": 0.64},
        )
        sesion.add(propuesta)
        sesion.commit()
        propuesta_id = propuesta.id

    actualizacion = {
        **operador["datos"],
        "datos": {
            **operador["datos"]["datos"],
            "marca": "Lenovo",
            "modelo": "ThinkPad",
            "serial": "SN-OCR",
        },
    }
    respuesta = await cliente.put(
        f"{RUTA}/{propuesta_id}", headers=operador["headers"], json=actualizacion
    )
    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.json()["confianzas_campos"] == {"serial": 0.64}

async def test_duplicado_entre_propuestas_y_revision_individual_lote(cliente, operador, consulta):
    p1 = await crear(cliente, operador, serial="IGUAL")
    p2 = await crear(cliente, operador, serial="igual")
    r = await cliente.get(f"{RUTA}/{p1['id']}/duplicados", headers=operador["headers"])
    assert {"tipo": "propuesta", "id": p2["id"]} in r.json()["items"]
    await revisar(cliente, operador, p1)
    assert (await aprobar(cliente, operador, p1)).status_code == 409
    r = await cliente.post(
        RUTA + "/aprobar-lote",
        headers=operador["headers"],
        json={
            "propuesta_ids": [p1["id"], p2["id"]],
            "forzar": True,
            "justificacion": "Revision individual obligatoria",
        },
    )
    assert r.status_code == 409
    await revisar(cliente, operador, p2)
    r = await cliente.post(
        RUTA + "/aprobar-lote",
        headers=operador["headers"],
        json={
            "propuesta_ids": [p1["id"], p2["id"]],
            "forzar": True,
            "justificacion": "No evita UNIQUE",
        },
    )
    assert r.status_code == 409
    assert consulta("SELECT count(*) FROM activos")[0][0] == 0


async def test_concurrencia_una_sola_aprobacion(cliente, operador, motor_app, consulta):
    from app.core.deps import ContextoUsuario
    from app.exceptions.errors import Conflicto
    from app.models.usuario import Usuario
    from app.schemas.propuesta import AprobarEntrada
    from app.services.propuesta_service import aprobar as servicio_aprobar

    p = await crear(cliente, operador)
    await revisar(cliente, operador, p)
    barrera = Barrier(2)

    def tarea():
        with Session(motor_app, expire_on_commit=False) as sesion:
            usuario = sesion.get(Usuario, operador["usuario"]["id"])
            contexto = ContextoUsuario(usuario=usuario, roles=["encargado"])
            barrera.wait(timeout=10)
            try:
                servicio_aprobar(
                    sesion,
                    propuesta_ids=[UUID(p["id"])],
                    datos=AprobarEntrada(),
                    contexto=contexto,
                    ip="127.0.0.1",
                )
                return 200
            except Conflicto:
                return 409

    with ThreadPoolExecutor(max_workers=2) as pool:
        resultados = list(pool.map(lambda _: tarea(), range(2)))
    assert sorted(resultados) == [200, 409]
    assert consulta("SELECT count(*) FROM activos")[0][0] == 1
    assert consulta("SELECT ultimo_consecutivo FROM contadores_activo")[0][0] == 1


async def test_terminalidad_y_auditoria_en_bd(cliente, operador, motor_migrador):
    from sqlalchemy import text

    p = await crear(cliente, operador)
    await revisar(cliente, operador, p)
    assert (await aprobar(cliente, operador, p)).status_code == 200
    with motor_migrador.connect() as conn:
        for sql in [
            "UPDATE propuestas SET estado='pendiente' WHERE id=:id",
            "DELETE FROM propuestas WHERE id=:id",
        ]:
            with pytest.raises(IntegrityError), conn.begin_nested():
                conn.execute(text(sql), {"id": UUID(p["id"])})
        with pytest.raises(DBAPIError), conn.begin_nested():
            conn.execute(
                text("UPDATE audit_logs SET detalle='{}' WHERE entidad_id=:id"),
                {"id": UUID(p["id"])},
            )


async def test_admin_mas_encargado_y_revocacion(cliente, crear_usuario, ejecutar):
    u = crear_usuario("acumulado@propuestas.test", roles=("admin", "encargado"))
    _, token, _ = await sesion_valida(cliente, u["correo"], PASSWORD_PRUEBA)
    headers = autorizacion(token)
    assert (await cliente.post(RUTA, headers=headers, json={})).status_code == 201
    ejecutar(
        "UPDATE usuarios_roles SET revocado_en=now(), revocado_por=:id WHERE usuario_id=:id "
        "AND rol_id=(SELECT id FROM roles WHERE codigo='encargado')",
        id=u["id"],
    )
    assert (await cliente.get(RUTA, headers=headers)).status_code == 403


async def test_contrato_openapi_exacto(aplicacion):
    contrato = json.loads(
        (Path(__file__).resolve().parents[1] / "openapi.json").read_text(encoding="utf-8")
    )
    assert contrato == aplicacion.openapi()
    rutas = {r for r in contrato["paths"] if r.startswith(RUTA)}
    assert len(rutas) == 9
    for ruta in rutas:
        for operacion in contrato["paths"][ruta].values():
            assert operacion["security"]
            assert "encargado" in operacion.get("description", "")
            for error in ["401", "403", "404", "409", "422"]:
                assert "application/problem+json" in operacion["responses"][error]["content"]


async def test_cambio_tipo_y_eliminacion_atributo_invalida_revision(cliente, operador):
    operador["datos"]["datos"]["atributos"].update(extra=None, bandera=True)
    p = await crear(cliente, operador)
    await revisar(cliente, operador, p, [*CRITICOS, "atributos.extra", "atributos.bandera"])
    operador["datos"]["datos"]["atributos"].pop("extra")
    operador["datos"]["datos"]["atributos"]["bandera"] = 1
    r = await cliente.put(f"{RUTA}/{p['id']}", headers=operador["headers"], json=operador["datos"])
    assert r.status_code == 200, r.text
    assert "atributos.extra" not in r.json()["revision_campos"]
    assert "atributos.bandera" not in r.json()["revision_campos"]
    assert "serial" in r.json()["revision_campos"]
    assert r.json()["revisado_por"] is None


async def test_fallo_auditoria_revierte_alta_decision_y_contador(
    cliente, operador, consulta, monkeypatch
):
    from app.exceptions.errors import ValidacionError
    from app.repositories import audit_repo

    p = await crear(cliente, operador)
    await revisar(cliente, operador, p)
    antes = consulta("SELECT count(*) FROM audit_logs")[0][0]
    registrar = audit_repo.registrar

    def fallar(sesion, **kwargs):
        if kwargs["accion"] == "propuesta_aprobada":
            raise ValidacionError(detail="Fallo controlado al auditar decision")
        return registrar(sesion, **kwargs)

    monkeypatch.setattr(audit_repo, "registrar", fallar)
    assert (await aprobar(cliente, operador, p)).status_code == 422
    assert consulta("SELECT count(*) FROM activos")[0][0] == 0
    assert consulta("SELECT count(*) FROM contadores_activo")[0][0] == 0
    assert consulta("SELECT count(*) FROM audit_logs")[0][0] == antes
    assert consulta("SELECT estado FROM propuestas")[0][0] == "en_revision"
