"""Interfaces y adaptadores locales para la captura documental."""

from app.documents.contracts import (
    MAXIMO_BYTES_DOCUMENTO,
    MAXIMO_PAGINAS_DOCUMENTO,
    UMBRAL_CONFIANZA_OCR,
    ConfianzaOCR,
    ContenidoDocumento,
    DocumentoOCR,
    DocumentSource,
    ElementoPropuestoOCR,
    OcrProvider,
    ReferenciaDocumento,
    TipoDocumento,
)
from app.documents.local_source import ErrorFuenteDocumento, FuenteCarpetaLocal

__all__ = [
    "ContenidoDocumento",
    "ConfianzaOCR",
    "DocumentSource",
    "DocumentoOCR",
    "ElementoPropuestoOCR",
    "ErrorFuenteDocumento",
    "FuenteCarpetaLocal",
    "MAXIMO_BYTES_DOCUMENTO",
    "MAXIMO_PAGINAS_DOCUMENTO",
    "OcrProvider",
    "ReferenciaDocumento",
    "TipoDocumento",
    "UMBRAL_CONFIANZA_OCR",
]
