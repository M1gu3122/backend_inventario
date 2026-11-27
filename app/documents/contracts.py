"""Contratos independientes del origen y del proveedor OCR."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

MAXIMO_BYTES_DOCUMENTO = 4 * 1024 * 1024
MAXIMO_PAGINAS_DOCUMENTO = 2
UMBRAL_CONFIANZA_OCR = 0.85
ConfianzaOCR = Annotated[float, Field(ge=0, le=1)]


class TipoDocumento(StrEnum):
    FACTURA = "factura"
    ORDEN_COMPRA = "orden_compra"
    ACTA = "acta"
    CERTIFICADO_GARANTIA = "certificado_garantia"


@dataclass(frozen=True)
class ContenidoDocumento:
    clave: str
    nombre: str
    mime_type: str
    contenido: bytes
    sha256: str
    enlace: str | None = None


@dataclass(frozen=True)
class ReferenciaDocumento:
    clave: str
    nombre: str
    mime_type: str
    tamanio_bytes: int
    sha256: str
    enlace: str | None = None


class ElementoPropuestoOCR(BaseModel):
    """Un candidato de activo extraido; siempre requiere revision humana."""

    model_config = ConfigDict(extra="forbid")

    categoria_codigo: str | None = Field(default=None, max_length=255)
    datos: dict[str, Any] = Field(default_factory=dict)
    confianzas_campos: dict[str, ConfianzaOCR] = Field(default_factory=dict)


class DocumentoOCR(BaseModel):
    """Resultado normalizado de cualquier proveedor OCR."""

    model_config = ConfigDict(extra="forbid")

    paginas: int = Field(ge=1, le=MAXIMO_PAGINAS_DOCUMENTO)
    elementos: list[ElementoPropuestoOCR] = Field(default_factory=list)
    campos_documento: dict[str, Any] = Field(default_factory=dict)


class OcrProvider(Protocol):
    """Proveedor intercambiable; las implementaciones no aprueban propuestas."""

    def extraer(
        self, contenido: ContenidoDocumento, tipo: TipoDocumento
    ) -> DocumentoOCR: ...


class DocumentSource(Protocol):
    """Fuente de solo lectura; la implementación no sube ni modifica archivos."""

    def listar(self) -> list[ReferenciaDocumento]: ...

    def leer(self, clave: str) -> ContenidoDocumento: ...
