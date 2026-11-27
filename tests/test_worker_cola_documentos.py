"""Exclusión, lease y cierre transaccional de documentos en el worker."""

from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.documents.contracts import (
    ContenidoDocumento,
    DocumentoOCR,
    ElementoPropuestoOCR,
)
from app.exceptions.errors import Conflicto
from app.models.audit_log import AuditLog
from app.models.documento import Documento
from app.models.propuesta import Propuesta
from app.workers.cola_documentos import (
    DURACION_LEASE_DOCUMENTO,
    marcar_error,
    marcar_procesado,
    procesar_siguiente,
    reclamar_siguiente,
    renovar_lease,
)

_CONTENIDO_PDF = b"%PDF-1.7" + b"x" * 120


def crear_documento(motor_migrador, actor_id, *, estado="pendiente", contenido=None):
    contenido_documento = contenido or _CONTENIDO_PDF + uuid4().bytes
    documento = Documento(
        tipo="factura",
        fuente="sharepoint",
        clave_fuente=f"worker/{uuid4()}",
        enlace=f"https://tenant.sharepoint.com/worker/{uuid4()}.pdf",
        nombre="factura.pdf",
        mime_type="application/pdf",
        sha256=hashlib.sha256(contenido_documento).hexdigest(),
        tamanio_bytes=len(contenido_documento),
        registrado_por=actor_id,
        estado=estado,
    )
    with Session(motor_migrador) as sesion:
        sesion.add(documento)
        sesion.commit()
        return documento.id


def test_dos_workers_reclaman_documentos_distintos(motor_migrador, crear_usuario):
    actor = crear_usuario("cola-paralela@pruebas.local")
    ids = [crear_documento(motor_migrador, actor["id"]) for _ in range(2)]

    def reclamar():
        with Session(motor_migrador) as sesion:
            return reclamar_siguiente(sesion)

    with ThreadPoolExecutor(max_workers=2) as ejecutor:
        reclamados = list(ejecutor.map(lambda _indice: reclamar(), range(2)))

    assert {reclamo.documento_id for reclamo in reclamados} == set(ids)
    with Session(motor_migrador) as sesion:
        documentos = sesion.query(Documento).filter(Documento.id.in_(ids)).all()
    assert all(doc.estado == "procesando" and doc.intentos == 1 for doc in documentos)


def test_lease_vencido_se_reclama_de_nuevo_y_aumenta_intentos(
    motor_migrador, crear_usuario
):
    actor = crear_usuario("cola-lease@pruebas.local")
    documento_id = crear_documento(motor_migrador, actor["id"])
    instante = utcnow()
    with Session(motor_migrador) as sesion:
        primer_reclamo = reclamar_siguiente(sesion, ahora=instante)
        assert primer_reclamo.documento_id == documento_id
    with Session(motor_migrador) as sesion:
        documento = sesion.get(Documento, documento_id)
        documento.procesando_en = instante - DURACION_LEASE_DOCUMENTO - timedelta(seconds=1)
        documento.error = "fallo anterior"
        sesion.commit()

    with Session(motor_migrador) as sesion:
        segundo_reclamo = reclamar_siguiente(sesion, ahora=instante)
        assert segundo_reclamo.documento_id == documento_id
    with Session(motor_migrador) as sesion:
        with pytest.raises(Conflicto):
            renovar_lease(sesion, primer_reclamo, ahora=instante)
    with Session(motor_migrador) as sesion:
        documento = sesion.get(Documento, documento_id)
        assert documento.estado == "procesando"
        assert documento.intentos == 2
        assert documento.error is None
        assert documento.procesando_en == instante


def test_lease_se_renueva_y_documento_puede_cerrarse_procesado(
    motor_migrador, crear_usuario, crear_categoria
):
    actor = crear_usuario("cola-exito@pruebas.local")
    categoria = crear_categoria("CMP")
    documento_id = crear_documento(motor_migrador, actor["id"])
    instante = utcnow()
    with Session(motor_migrador) as sesion:
        reclamo = reclamar_siguiente(sesion, ahora=instante)
        assert reclamo.documento_id == documento_id
    with Session(motor_migrador) as sesion:
        renovar_lease(sesion, reclamo, ahora=instante + timedelta(minutes=5))
    with Session(motor_migrador) as sesion:
        marcar_procesado(
            sesion,
            reclamo,
            resultado=DocumentoOCR(
                paginas=2,
                campos_documento={"proveedor": "Proveedor de prueba"},
                elementos=[
                    ElementoPropuestoOCR(
                        categoria_codigo="CMP",
                        datos={"marca": "Dell", "modelo": "Latitude", "serial": "SN-1"},
                        confianzas_campos={"serial": 0.92},
                    )
                ],
            ),
            ahora=instante + timedelta(minutes=6),
        )
    with Session(motor_migrador) as sesion:
        documento = sesion.get(Documento, documento_id)
        assert documento.estado == "procesado"
        assert documento.paginas == 2
        assert documento.campos_documento == {"proveedor": "Proveedor de prueba"}
        assert documento.procesando_en is None
        assert documento.procesado_en == instante + timedelta(minutes=6)
        propuesta = sesion.scalar(select(Propuesta).where(Propuesta.documento_id == documento_id))
        assert propuesta is not None
        assert propuesta.origen == "ocr"
        assert propuesta.estado == "pendiente"
        assert propuesta.categoria_id == categoria["id"]
        assert propuesta.datos["serial"] == "SN-1"
        assert propuesta.confianzas_campos == {"serial": 0.92}
        auditoria = sesion.scalar(
            select(AuditLog).where(
                AuditLog.accion == "documento_procesado",
                AuditLog.entidad_id == documento_id,
            )
        )
        assert auditoria.detalle == {
            "intento": 1,
            "paginas": 2,
            "propuestas_creadas": 1,
        }


def test_fallo_cierra_estado_y_limita_el_mensaje(motor_migrador, crear_usuario):
    actor = crear_usuario("cola-error@pruebas.local")
    documento_id = crear_documento(motor_migrador, actor["id"])
    with Session(motor_migrador) as sesion:
        reclamo = reclamar_siguiente(sesion)
        assert reclamo.documento_id == documento_id
    with Session(motor_migrador) as sesion:
        marcar_error(sesion, reclamo, "x" * 1200)
    with Session(motor_migrador) as sesion:
        documento = sesion.get(Documento, documento_id)
        assert documento.estado == "error"
        assert len(documento.error) == 1000
        assert documento.procesando_en is None
        auditoria = sesion.scalar(
            select(AuditLog).where(
                AuditLog.accion == "documento_error",
                AuditLog.entidad_id == documento_id,
            )
        )
        assert auditoria.detalle["intento"] == 1
        assert len(auditoria.detalle["error"]) == 1000


def test_procesar_siguiente_contratos_ocr_guarda_propuestas_pendientes(
    motor_migrador, crear_usuario, crear_categoria
):
    actor = crear_usuario("cola-procesador@pruebas.local")
    categoria = crear_categoria("CMP")
    documento_id = crear_documento(
        motor_migrador, actor["id"], contenido=_CONTENIDO_PDF
    )
    contenido_binario = _CONTENIDO_PDF
    with Session(motor_migrador) as sesion:
        documento = sesion.get(Documento, documento_id)
        clave = documento.clave_fuente
        hash_documento = documento.sha256

    class FuenteFalsa:
        def leer(self, clave_solicitada):
            assert clave_solicitada == clave
            return ContenidoDocumento(
                clave=clave,
                nombre="factura.pdf",
                mime_type="application/pdf",
                contenido=contenido_binario,
                sha256=hash_documento,
            )

    class ProveedorFalso:
        def extraer(self, contenido, tipo):
            assert contenido.contenido == contenido_binario
            assert tipo.value == "factura"
            return DocumentoOCR(
                paginas=1,
                campos_documento={"proveedor": "Proveedor de prueba"},
                elementos=[
                    ElementoPropuestoOCR(
                        categoria_codigo="CMP",
                        datos={"marca": "Dell", "modelo": "Latitude", "serial": "SN-2"},
                        confianzas_campos={"serial": 0.91},
                    )
                ],
            )

    estado = procesar_siguiente(
        lambda: Session(motor_migrador),
        fuentes={"sharepoint": FuenteFalsa()},
        proveedor=ProveedorFalso(),
    )

    assert estado == "procesado"
    with Session(motor_migrador) as sesion:
        documento = sesion.get(Documento, documento_id)
        propuesta = sesion.scalar(select(Propuesta).where(Propuesta.documento_id == documento_id))
        assert documento.estado == "procesado"
        assert documento.paginas == 1
        assert propuesta is not None
        assert propuesta.categoria_id == categoria["id"]
        assert propuesta.estado == "pendiente"
        assert propuesta.origen == "ocr"


def test_procesador_registra_error_sin_exponer_texto_del_proveedor(
    motor_migrador, crear_usuario
):
    actor = crear_usuario("cola-fuente-ausente@pruebas.local")
    documento_id = crear_documento(motor_migrador, actor["id"])

    estado = procesar_siguiente(
        lambda: Session(motor_migrador), fuentes={}, proveedor=object()
    )

    assert estado == "error"
    with Session(motor_migrador) as sesion:
        documento = sesion.get(Documento, documento_id)
        assert documento.estado == "error"
        assert "ValueError" in documento.error
