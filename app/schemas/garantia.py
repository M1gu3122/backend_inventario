"""Contratos de entrada y salida para garantías."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

Texto = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
Condiciones = Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=4000)]


class GarantiaCrear(BaseModel):
    model_config = ConfigDict(extra="forbid")

    activo_id: UUID
    proveedor: Texto
    vigencia_inicio: date
    vigencia_fin: date
    condiciones: Condiciones = None
    documento_id: UUID | None = None

    @model_validator(mode="after")
    def validar_vigencia(self) -> GarantiaCrear:
        if self.vigencia_fin < self.vigencia_inicio:
            raise ValueError("vigencia_fin debe ser posterior o igual a vigencia_inicio")
        return self


class GarantiaActualizar(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proveedor: Texto
    vigencia_inicio: date
    vigencia_fin: date
    condiciones: Condiciones = None
    documento_id: UUID | None = None

    @model_validator(mode="after")
    def validar_vigencia(self) -> GarantiaActualizar:
        if self.vigencia_fin < self.vigencia_inicio:
            raise ValueError("vigencia_fin debe ser posterior o igual a vigencia_inicio")
        return self


class GarantiaSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    activo_id: UUID
    proveedor: str
    vigencia_inicio: date
    vigencia_fin: date
    condiciones: str | None
    documento_id: UUID | None
    creado_por: UUID
    actualizado_por: UUID | None
    creado_en: datetime
    actualizado_en: datetime
