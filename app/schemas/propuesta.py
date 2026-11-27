"""Contrato manual: borradores incompletos, revision explicita y decisiones."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

EstadoPropuesta = Literal["pendiente", "en_revision", "aprobada", "rechazada", "duplicada"]


class Entrada(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DatosPropuesta(Entrada):
    ubicacion_id: UUID | None = None
    marca: str | None = Field(default=None, max_length=255)
    modelo: str | None = Field(default=None, max_length=255)
    serial: str | None = Field(default=None, max_length=255)
    codigo_interno: str | None = Field(
        default=None,
        max_length=255,
        description="Referencia para detectar duplicados; el codigo del activo se "
        "genera y nunca se sobrescribe.",
    )
    codigo_externo: str | None = Field(default=None, max_length=255)
    proveedor: str | None = Field(default=None, max_length=255)
    numero_factura: str | None = Field(default=None, max_length=255)
    valor_compra: Decimal | None = Field(
        default=None, ge=0, max_digits=14, decimal_places=2, allow_inf_nan=False
    )
    fecha_adquisicion: date | None = None
    observaciones: str | None = Field(default=None, max_length=4000)
    atributos: dict[str, Any] = Field(default_factory=dict)

    @field_validator(
        "marca",
        "modelo",
        "serial",
        "codigo_interno",
        "codigo_externo",
        "proveedor",
        "numero_factura",
        "observaciones",
        mode="before",
    )
    @classmethod
    def texto(cls, valor):
        return valor.strip() or None if isinstance(valor, str) else valor

    @field_validator("serial", "codigo_interno")
    @classmethod
    def mayusculas(cls, valor):
        return valor.upper() if valor else valor


class PropuestaGuardar(Entrada):
    categoria_id: UUID | None = None
    datos: DatosPropuesta = Field(default_factory=DatosPropuesta)


class RevisionEntrada(Entrada):
    campos: list[str] = Field(
        min_length=1,
        description="Campos del valor actual: categoria_id, nombres de datos o "
        "atributos.<clave>. Los criticos serial, numero_factura y "
        "valor_compra siempre se revisan antes de aprobar, incluso si son "
        "nulos.",
    )


class Justificacion(Entrada):
    justificacion: str = Field(min_length=1, max_length=4000)

    @field_validator("justificacion")
    @classmethod
    def no_vacia(cls, valor):
        if not valor.strip():
            raise ValueError("La justificacion no puede estar vacia")
        return valor.strip()


class VincularEntrada(Justificacion):
    activo_id: UUID


class RechazarEntrada(Entrada):
    motivo: str = Field(min_length=1, max_length=4000)

    @field_validator("motivo")
    @classmethod
    def no_vacio(cls, valor):
        if not valor.strip():
            raise ValueError("El motivo no puede estar vacio")
        return valor.strip()


class AprobarEntrada(Entrada):
    forzar: bool = False
    justificacion: str | None = Field(
        default=None,
        max_length=4000,
        description="Obligatoria y no vacia si forzar=true; no permite omitir unicidades duras.",
    )


class AprobarLoteEntrada(AprobarEntrada):
    propuesta_ids: list[UUID] = Field(
        min_length=1,
        max_length=100,
        description="IDs distintos, previamente revisados individualmente; una "
        "transaccion y UUID de lote comun.",
    )


class RevisionCampo(BaseModel):
    revisado_por: UUID
    revisado_en: datetime


class DocumentoPropuestaFuente(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    nombre: str
    enlace: str | None


class PropuestaSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    estado: EstadoPropuesta
    origen: Literal["manual", "ocr"]
    documento: DocumentoPropuestaFuente | None = None
    confianzas_campos: dict[str, Annotated[float, Field(ge=0, le=1)]] = Field(
        default_factory=dict
    )
    categoria_id: UUID | None
    datos: DatosPropuesta
    revision_campos: dict[str, RevisionCampo]
    activo_creado_id: UUID | None
    candidato_duplicado_id: UUID | None
    activo_vinculado_id: UUID | None
    justificacion_vinculacion: str | None
    forzado: bool
    justificacion_forzado: str | None
    lote_aprobacion_id: UUID | None
    revisado_por: UUID | None
    revisado_en: datetime | None
    motivo_rechazo: str | None
    creado_por: UUID
    creado_en: datetime
    actualizado_en: datetime


class LoteSalida(BaseModel):
    lote_aprobacion_id: UUID
    items: list[PropuestaSalida]
