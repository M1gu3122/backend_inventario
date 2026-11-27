"""Construye los adaptadores documentales a partir de la configuración del worker."""

from __future__ import annotations

import httpx

from app.config.settings import Settings
from app.documents.contracts import DocumentSource, OcrProvider
from app.documents.local_source import FuenteCarpetaLocal
from app.documents.ocr import AzureOCR, OCRConRespaldo, PaddleOCRLocal
from app.documents.sharepoint import FuenteSharePoint


def _credenciales_graph(settings: Settings) -> tuple[str, str, str, str, str]:
    return (
        settings.sharepoint_tenant_id,
        settings.sharepoint_client_id,
        settings.sharepoint_client_secret,
        settings.sharepoint_drive_id,
        settings.sharepoint_folder_id,
    )


def estado_configuracion(settings: Settings) -> dict[str, bool]:
    return {
        "local": bool(settings.documentos_local_root and settings.documentos_local_root.is_dir()),
        "sharepoint": all(_credenciales_graph(settings)),
        "azure": bool(settings.azure_ocr_endpoint and settings.azure_ocr_key),
        "paddle": settings.paddle_ocr_enabled,
    }


def fuentes_configuradas(settings: Settings, cliente: httpx.Client) -> dict[str, DocumentSource]:
    fuentes: dict[str, DocumentSource] = {}
    if settings.documentos_local_root:
        fuentes["local"] = FuenteCarpetaLocal(settings.documentos_local_root)
    graph = _credenciales_graph(settings)
    if any(graph):
        if not all(graph):
            raise ValueError("Configuración de SharePoint incompleta")
        fuentes["sharepoint"] = FuenteSharePoint(cliente, *graph)
    return fuentes


def ocr_configurado(settings: Settings, cliente: httpx.Client) -> OcrProvider | None:
    principal = None
    respaldo = None
    if settings.azure_ocr_endpoint or settings.azure_ocr_key:
        if not settings.azure_ocr_endpoint or not settings.azure_ocr_key:
            raise ValueError("Configuración OCR de Azure incompleta")
        principal = AzureOCR(cliente, settings.azure_ocr_endpoint, settings.azure_ocr_key)
    if settings.paddle_ocr_enabled:

        def predecir(ruta: str):
            nonlocal paddle
            if paddle is None:
                from paddleocr import PaddleOCR

                paddle = PaddleOCR(
                    device="cpu",
                    text_detection_model_name="PP-OCRv5_mobile_det",
                    text_recognition_model_name="latin_PP-OCRv5_mobile_rec",
                    use_doc_orientation_classify=False,
                    use_doc_unwarping=False,
                    use_textline_orientation=False,
                )
            return paddle.predict_iter(ruta)

        paddle = None
        respaldo = PaddleOCRLocal(predecir)
    if principal is not None and respaldo is not None:
        return OCRConRespaldo(principal, respaldo)
    return principal or respaldo
