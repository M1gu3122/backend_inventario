from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.documento import Documento
from app.models.propuesta import Propuesta
from tests.helpers import PASSWORD_PRUEBA, autorizacion, sesion_valida

RUTA = "/api/v1/documentos"


def crear_documento(motor_migrador, actor_id, *, estado="pendiente", tipo="factura"):
    documento = Documento(
        tipo=tipo,
        fuente="sharepoint",
        clave_fuente=f"item-{uuid4()}",
        enlace=f"https://tenant.sharepoint.com/documentos/{uuid4()}.pdf",
        nombre="factura.pdf",
        mime_type="application/pdf",
        sha256=uuid4().hex + uuid4().hex,
        tamanio_bytes=128,
        estado=estado,
        registrado_por=actor_id,
    )
    with Session(motor_migrador) as sesion:
        sesion.add(documento)
        sesion.commit()
        return documento.id


async def auth(cliente, crear_usuario, correo, rol):
    usuario = crear_usuario(correo, roles=(rol,))
    _, token, _ = await sesion_valida(cliente, correo, PASSWORD_PRUEBA)
    return usuario, autorizacion(token)


async def test_alta_documental_requiere_admin_y_previene_duplicados(
    cliente, crear_usuario, tmp_path, monkeypatch
):
    from app.config.settings import get_settings
    from app.routers import documentos

    configuracion = get_settings().model_copy(update={"documentos_local_root": tmp_path})
    monkeypatch.setattr(documentos, "get_settings", lambda: configuracion)
    (tmp_path / "acta.pdf").write_bytes(b"%PDF-1.7 acta de prueba")
    _, encargado = await auth(cliente, crear_usuario, "registro-enc@documentos.test", "encargado")
    _, admin = await auth(cliente, crear_usuario, "registro-admin@documentos.test", "admin")
    datos = {"fuente": "local", "clave": "acta.pdf", "tipo": "acta"}

    assert (await cliente.get(RUTA + "/configuracion", headers=encargado)).status_code == 403
    assert (await cliente.post(RUTA, json=datos, headers=encargado)).status_code == 403
    estado = await cliente.get(RUTA + "/configuracion", headers=admin)
    assert estado.json() == {"local": True, "sharepoint": False, "azure": False, "paddle": False}

    alta = await cliente.post(RUTA, json=datos, headers=admin)
    assert alta.status_code == 202, alta.text
    assert alta.json()["creado"] is True
    documento_id = alta.json()["id"]
    repetida = await cliente.post(RUTA, json=datos, headers=admin)
    assert repetida.json() == {"id": documento_id, "creado": False}

    detalle = await cliente.get(f"{RUTA}/{documento_id}", headers=admin)
    assert detalle.json()["estado"] == "pendiente"
    assert detalle.json()["propuestas"] == []


@pytest.mark.parametrize(
    ("rol", "esperado"),
    [("admin", 200), ("encargado", 200), ("tecnico", 403), ("auditor", 403)],
)
async def test_lectura_documentos_restringida_por_rol(cliente, crear_usuario, rol, esperado):
    correo = f"{rol}@documentos.test"
    _, headers = await auth(cliente, crear_usuario, correo, rol)

    respuesta = await cliente.get(RUTA, headers=headers)

    assert respuesta.status_code == esperado


async def test_listado_filtra_estado_tipo_y_pagina(cliente, crear_usuario, motor_migrador):
    usuario, headers = await auth(cliente, crear_usuario, "admin-lista@documentos.test", "admin")
    crear_documento(motor_migrador, usuario["id"], estado="error", tipo="factura")
    crear_documento(motor_migrador, usuario["id"], estado="pendiente", tipo="acta")

    respuesta = await cliente.get(
        RUTA + "?estado=error&tipo=factura&offset=0&limit=1", headers=headers
    )

    assert respuesta.status_code == 200
    cuerpo = respuesta.json()
    assert cuerpo["total"] == 1
    assert len(cuerpo["items"]) == 1
    assert cuerpo["items"][0]["estado"] == "error"
    assert cuerpo["items"][0]["tipo"] == "factura"
    assert cuerpo["items"][0]["enlace"].startswith("https://")


async def test_detalle_incluye_propuestas_ocr_y_confianza_por_campo(
    cliente, crear_usuario, motor_migrador
):
    usuario, headers = await auth(cliente, crear_usuario, "admin-detalle@documentos.test", "admin")
    documento_id = crear_documento(motor_migrador, usuario["id"], estado="procesado")
    with Session(motor_migrador) as sesion:
        sesion.add(
            Propuesta(
                documento_id=documento_id,
                origen="ocr",
                datos={"serial": "SN-123"},
                confianzas_campos={"serial": 0.73},
                creado_por=usuario["id"],
            )
        )
        sesion.commit()

    respuesta = await cliente.get(f"{RUTA}/{documento_id}", headers=headers)

    assert respuesta.status_code == 200
    propuesta = respuesta.json()["propuestas"][0]
    assert propuesta["datos"]["serial"] == "SN-123"
    assert propuesta["confianzas_campos"]["serial"] == 0.73


async def test_admin_reprocesa_solo_documentos_error_y_audita(
    cliente, crear_usuario, motor_migrador
):
    usuario, headers = await auth(
        cliente, crear_usuario, "admin-reintento@documentos.test", "admin"
    )
    documento_id = crear_documento(motor_migrador, usuario["id"], estado="error")

    respuesta = await cliente.post(f"{RUTA}/{documento_id}/reprocesar", headers=headers)

    assert respuesta.status_code == 202
    assert respuesta.json()["estado"] == "pendiente"
    with motor_migrador.connect() as conexion:
        assert (
            conexion.scalar(
                text("SELECT accion FROM audit_logs WHERE entidad_id=:id"),
                {"id": documento_id},
            )
            == "documento_reintento"
        )
    conflicto = await cliente.post(f"{RUTA}/{documento_id}/reprocesar", headers=headers)
    assert conflicto.status_code == 409


async def test_reprocesar_es_solo_admin(cliente, crear_usuario, motor_migrador):
    usuario, headers = await auth(
        cliente, crear_usuario, "encargado-reintento@documentos.test", "encargado"
    )
    documento_id = crear_documento(motor_migrador, usuario["id"], estado="error")

    respuesta = await cliente.post(f"{RUTA}/{documento_id}/reprocesar", headers=headers)

    assert respuesta.status_code == 403
