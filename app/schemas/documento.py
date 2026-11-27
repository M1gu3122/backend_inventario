"""Contratos de lectura y reproceso de documentos de SharePoint."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

EstadoDocumento = Literal["pendiente", "procesando", "procesado", "error"]
TipoDocumento = Literal["factura", "orden_compra", "acta", "certificado_garantia"]


class ConfiguracionDocumentalSalida(BaseModel):
    local: bool
    sharepoint: bool
    azure: bool
    paddle: bool


class DocumentoRegistroEntrada(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    fuente: Literal["local", "sharepoint"]
    clave: str = Field(min_length=1, max_length=1024)
    tipo: TipoDocumento


class DocumentoRegistroSalida(BaseModel):
    id: uuid.UUID
    creado: bool


class PropuestaDocumentoSalida(BaseModel):
    id: uuid.UUID
    estado: str
    datos: dict[str, Any]
    confianzas_campos: dict[str, float]
    creado_en: datetime

    model_config = ConfigDict(from_attributes=True)


class DocumentoSalida(BaseModel):
    id: uuid.UUID
    tipo: TipoDocumento
    fuente: Literal["local", "sharepoint"]
    clave_fuente: str
    enlace: str | None
    nombre: str
    mime_type: str
    sha256: str
    tamanio_bytes: int
    estado: EstadoDocumento
    intentos: int
    error: str | None
    paginas: int | None
    campos_documento: dict[str, Any]
    registrado_por: uuid.UUID
    procesando_en: datetime | None
    procesado_en: datetime | None
    creado_en: datetime
    actualizado_en: datetime

    model_config = ConfigDict(from_attributes=True)


class DocumentoDetalleSalida(DocumentoSalida):
    propuestas: list[PropuestaDocumentoSalida] = Field(default_factory=list)
