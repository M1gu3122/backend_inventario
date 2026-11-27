"""Verificación de adaptadores sin acceder a cuentas externas."""

from __future__ import annotations

import hashlib

import httpx
import pytest

from app.documents.contracts import ContenidoDocumento, TipoDocumento
from app.documents.ocr import AzureOCR, OCRConRespaldo, PaddleOCRLocal, normalizar_azure
from app.documents.sharepoint import FuenteSharePoint

_PDF = b"%PDF-1.7 documento sintetico"


def test_sharepoint_lista_y_descarga_sin_reenviar_token():
    archivo = {
        "id": "doc",
        "name": "factura.pdf",
        "size": len(_PDF),
        "file": {},
        "webUrl": "https://ejemplo.sharepoint.com/factura.pdf",
        "parentReference": {"id": "folder"},
    }

    def servidor(request):
        if request.url.host == "login.microsoftonline.com":
            assert request.method == "POST"
            return httpx.Response(200, json={"access_token": "token-sintetico"})
        assert request.method == "GET"
        if request.url.host == "descarga.example.test":
            assert "Authorization" not in request.headers
            return httpx.Response(200, content=_PDF)
        assert request.headers["Authorization"] == "Bearer token-sintetico"
        if request.url.path.endswith("/children"):
            return httpx.Response(200, json={"value": [archivo]})
        if request.url.path.endswith("/content"):
            return httpx.Response(302, headers={"Location": "https://descarga.example.test/doc"})
        return httpx.Response(200, json=archivo)

    with httpx.Client(transport=httpx.MockTransport(servidor)) as cliente:
        fuente = FuenteSharePoint(cliente, "tenant", "app", "simulado", "drive", "folder")
        (referencia,) = fuente.listar()
        assert referencia.sha256 == hashlib.sha256(_PDF).hexdigest()
        assert fuente.leer("doc").contenido == _PDF


@pytest.mark.parametrize("estado", ["disponible", "limite", "sin_texto"])
def test_azure_normaliza_factura_y_paddle_respalda(estado):
    endpoint = "https://ocr.example.test"
    resultado = f"{endpoint}/documentintelligence/documentModels/prebuilt-invoice/analyzeResults/1"

    def servidor(request):
        if estado == "limite":
            return httpx.Response(429)
        if request.method == "POST":
            assert request.url.params["api-version"] == "2024-11-30"
            return httpx.Response(202, headers={"Operation-Location": resultado})
        if estado == "sin_texto":
            return httpx.Response(
                200, json={"status": "succeeded", "analyzeResult": {"pages": [{}]}}
            )
        return httpx.Response(
            200,
            json={
                "status": "succeeded",
                "analyzeResult": {
                    "pages": [{"lines": [{"content": "Serial: SN-1"}]}],
                    "documents": [
                        {
                            "fields": {
                                "InvoiceId": {"valueString": "FAC-1", "confidence": 0.82},
                                "Items": {
                                    "valueArray": [
                                        {
                                            "valueObject": {
                                                "Quantity": {"valueNumber": 2, "confidence": 0.99},
                                            }
                                        }
                                    ]
                                },
                            }
                        }
                    ],
                },
            },
        )

    with httpx.Client(transport=httpx.MockTransport(servidor)) as cliente:
        azure = AzureOCR(cliente, endpoint, "simulada")
        paddle = PaddleOCRLocal(
            lambda _: [
                {
                    "rec_texts": ["Factura: FAC-1", "Serial: SN-1"],
                    "rec_scores": [0.80, 0.89],
                }
            ]
        )
        contenido = ContenidoDocumento("doc", "doc.pdf", "application/pdf", _PDF, "")
        resultado_ocr = OCRConRespaldo(azure, paddle).extraer(contenido, TipoDocumento.FACTURA)
        assert resultado_ocr.elementos[0].datos["serial"] == "SN-1"
        assert resultado_ocr.campos_documento["numero_factura"] == "FAC-1"
        if estado == "disponible":
            assert resultado_ocr.campos_documento["lineas"][0]["cantidad"] == 2
            assert resultado_ocr.campos_documento["confianzas"]["numero_factura"] == 0.82
        else:
            assert resultado_ocr.elementos[0].confianzas_campos["serial"] == 0.89


@pytest.mark.parametrize(
    ("tipo", "texto", "campo", "valor"),
    [
        (TipoDocumento.ORDEN_COMPRA, "Orden de compra: OC-01", "numero_orden", "OC-01"),
        (TipoDocumento.ACTA, "Responsable: Ana Ruiz", "responsable", "Ana Ruiz"),
        (TipoDocumento.CERTIFICADO_GARANTIA, "Vigencia: 12 meses", "vigencia", "12 meses"),
    ],
)
def test_ocr_normaliza_rotulos_por_tipo(tipo, texto, campo, valor):
    resultado = normalizar_azure({"pages": [{"lines": [{"content": texto}]}]}, tipo)
    assert resultado.campos_documento[campo] == valor


def test_documento_local_se_registra_una_vez_y_genera_propuesta(tmp_path, motor_app, crear_usuario):
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.documents.contracts import DocumentoOCR, ElementoPropuestoOCR
    from app.documents.local_source import FuenteCarpetaLocal
    from app.documents.registro import registrar
    from app.models.documento import Documento
    from app.models.propuesta import Propuesta
    from app.workers.cola_documentos import procesar_siguiente

    correo = "admin-documental@pruebas.local"
    crear_usuario(correo, roles=("admin",))
    (tmp_path / "factura.pdf").write_bytes(_PDF)
    fuente = FuenteCarpetaLocal(tmp_path)
    (referencia,) = fuente.listar()
    with Session(motor_app) as sesion:
        datos = {
            "correo": correo,
            "fuente": "local",
            "referencia": referencia,
            "tipo": TipoDocumento.FACTURA,
        }
        documento_id, creado = registrar(sesion, **datos)
        assert creado
        assert registrar(sesion, **datos) == (documento_id, False)

    class Proveedor:
        def extraer(self, contenido, tipo):
            assert contenido.contenido == _PDF
            assert tipo == TipoDocumento.FACTURA
            return DocumentoOCR(
                paginas=1, elementos=[ElementoPropuestoOCR(datos={"serial": "SN-1"})]
            )

    assert (
        procesar_siguiente(
            lambda: Session(motor_app), fuentes={"local": fuente}, proveedor=Proveedor()
        )
        == "procesado"
    )
    with Session(motor_app) as sesion:
        assert sesion.get(Documento, documento_id).estado == "procesado"
        propuesta = sesion.scalar(select(Propuesta).where(Propuesta.documento_id == documento_id))
        assert propuesta.estado == "pendiente"
        assert propuesta.datos["serial"] == "SN-1"
