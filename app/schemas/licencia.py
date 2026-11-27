"""Contratos Pydantic de licencias y asignaciones."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Texto = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
Observacion = Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=4000)]


class _Entrada(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Salida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    creado_en: datetime
    actualizado_en: datetime


# --- Licencias ---------------------------------------------------------------


class LicenciaCrear(_Entrada):
    producto: Texto
    proveedor: Texto
    asientos_totales: int = Field(ge=1, default=1)
    vigencia_inicio: date
    vigencia_fin: date
    costo: Decimal = Field(ge=0, default=0, max_digits=14, decimal_places=2, allow_inf_nan=False)
    observaciones: Observacion = None

    @model_validator(mode="after")
    def validar_vigencia(self) -> LicenciaCrear:
        if self.vigencia_fin < self.vigencia_inicio:
            raise ValueError("vigencia_fin debe ser posterior o igual a vigencia_inicio")
        return self


class LicenciaActualizar(_Entrada):
    producto: Texto
    proveedor: Texto
    asientos_totales: int = Field(ge=1)
    vigencia_inicio: date
    vigencia_fin: date
    costo: Decimal = Field(ge=0, max_digits=14, decimal_places=2, allow_inf_nan=False)
    observaciones: Observacion = None

    @model_validator(mode="after")
    def validar_vigencia(self) -> LicenciaActualizar:
        if self.vigencia_fin < self.vigencia_inicio:
            raise ValueError("vigencia_fin debe ser posterior o igual a vigencia_inicio")
        return self


class LicenciaSalida(_Salida):
    producto: str
    proveedor: str
    asientos_totales: int
    vigencia_inicio: date
    vigencia_fin: date
    costo: Decimal
    observaciones: str | None
    creado_por: UUID
    actualizado_por: UUID | None


# --- Asignaciones de licencias -----------------------------------------------


class LicenciaAsignar(_Entrada):
    licencia_id: UUID
    titular_tipo: Literal["empleado", "activo"]
    titular_id: UUID
    asientos: int = Field(ge=1, default=1)


class LicenciaLiberar(_Entrada):
    motivo: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class LicenciaAsignacionSalida(_Salida):
    licencia_id: UUID
    titular_tipo: Literal["empleado", "activo"]
    titular_id: UUID
    asientos: int
    asignado_por: UUID
    asignada_en: datetime
    liberada_en: datetime | None
    liberada_por: UUID | None
    motivo_liberacion: str | None
    # Usamos asignada_en como creado_en; actualizado_en es opcional
    creado_en: datetime | None = None
    actualizado_en: datetime | None = None


# --- Reportes de licencias ---------------------------------------------------


class LicenciaResumenSalida(_Salida):
    producto: str
    proveedor: str
    asientos_totales: int
    asientos_usados: int
    asientos_disponibles: int
    vigencia_inicio: date
    vigencia_fin: date
    costo: Decimal
    dias_para_vencer: int
    por_vencer: bool
    creado_en: datetime | None = None
    actualizado_en: datetime | None = None


__all__ = [
    "LicenciaCrear",
    "LicenciaActualizar",
    "LicenciaSalida",
    "LicenciaAsignar",
    "LicenciaLiberar",
    "LicenciaAsignacionSalida",
    "LicenciaResumenSalida",
]
