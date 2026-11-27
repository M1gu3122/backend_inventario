"""Contrato Pydantic de activos (B2): alta, actualizacion y salida."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

_MAX_TEXTO = 255
_MAX_OBSERVACION = 4000


def _texto_obligatorio(valor: str) -> str:
    if not isinstance(valor, str):
        return valor
    texto = valor.strip()
    if not texto:
        raise ValueError("El campo es obligatorio y no puede estar vacio")
    return texto


def _texto_opcional(valor: str | None) -> str | None:
    if valor is None or not isinstance(valor, str):
        return valor
    texto = valor.strip()
    return texto or None


class _Entrada(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ActivoCrear(_Entrada):
    categoria_id: UUID
    ubicacion_id: UUID
    marca: str = Field(min_length=1, max_length=_MAX_TEXTO)
    modelo: str = Field(min_length=1, max_length=_MAX_TEXTO)
    serial: str = Field(min_length=1, max_length=_MAX_TEXTO)
    codigo_externo: str | None = Field(default=None, max_length=_MAX_TEXTO)
    proveedor: str | None = Field(default=None, max_length=_MAX_TEXTO)
    numero_factura: str | None = Field(default=None, max_length=_MAX_TEXTO)
    valor_compra: Decimal | None = Field(
        default=None,
        ge=0,
        max_digits=14,
        decimal_places=2,
        allow_inf_nan=False,
    )
    fecha_adquisicion: date | None = None
    observaciones: str | None = Field(default=None, max_length=_MAX_OBSERVACION)
    atributos: dict[str, Any] = Field(default_factory=dict)

    @field_validator("marca", "modelo", mode="before")
    @classmethod
    def _normalizar_texto_obligatorio(cls, valor: str) -> str:
        return _texto_obligatorio(valor)

    @field_validator("serial", mode="before")
    @classmethod
    def _normalizar_serial(cls, valor: str) -> str:
        texto = _texto_obligatorio(valor)
        return texto.upper() if isinstance(texto, str) else texto

    @field_validator(
        "codigo_externo",
        "proveedor",
        "numero_factura",
        "observaciones",
        mode="before",
    )
    @classmethod
    def _normalizar_opcionales(cls, valor: str | None) -> str | None:
        return _texto_opcional(valor)


class ActivoActualizar(_Entrada):
    ubicacion_id: UUID
    marca: str = Field(min_length=1, max_length=_MAX_TEXTO)
    modelo: str = Field(min_length=1, max_length=_MAX_TEXTO)
    serial: str = Field(min_length=1, max_length=_MAX_TEXTO)
    codigo_externo: str | None = Field(max_length=_MAX_TEXTO)
    proveedor: str | None = Field(max_length=_MAX_TEXTO)
    numero_factura: str | None = Field(max_length=_MAX_TEXTO)
    valor_compra: Decimal | None = Field(
        ge=0,
        max_digits=14,
        decimal_places=2,
        allow_inf_nan=False,
    )
    fecha_adquisicion: date | None
    observaciones: str | None = Field(max_length=_MAX_OBSERVACION)
    atributos: dict[str, Any]

    @field_validator("marca", "modelo", mode="before")
    @classmethod
    def _normalizar_texto_obligatorio(cls, valor: str) -> str:
        return _texto_obligatorio(valor)

    @field_validator("serial", mode="before")
    @classmethod
    def _normalizar_serial(cls, valor: str) -> str:
        texto = _texto_obligatorio(valor)
        return texto.upper() if isinstance(texto, str) else texto

    @field_validator(
        "codigo_externo",
        "proveedor",
        "numero_factura",
        "observaciones",
        mode="before",
    )
    @classmethod
    def _normalizar_opcionales(cls, valor: str | None) -> str | None:
        return _texto_opcional(valor)


class ActivoSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    codigo_interno: str
    categoria_id: UUID
    ubicacion_id: UUID
    marca: str
    modelo: str
    serial: str
    estado: str
    codigo_externo: str | None
    proveedor: str | None
    numero_factura: str | None
    valor_compra: Decimal | None
    fecha_adquisicion: date | None
    observaciones: str | None
    atributos: dict[str, Any]
    creado_por: UUID
    actualizado_por: UUID | None
    creado_en: datetime
    actualizado_en: datetime


__all__ = ["ActivoActualizar", "ActivoCrear", "ActivoSalida"]
