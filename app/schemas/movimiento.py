"""Contratos de operaciones explicitas del ciclo de vida."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Texto = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
Corto = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class Observacion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    observacion: Texto


class AsignacionCrear(Observacion):
    empleado_id: UUID


class TrasladoCrear(Observacion):
    ubicacion_destino_id: UUID


class MantenimientoCrear(Observacion):
    tipo: Literal["preventivo", "correctivo"]
    fecha_inicio: datetime
    proveedor: Corto | None = None
    tecnico: Corto | None = None
    costo: Decimal = Field(ge=0, max_digits=14, decimal_places=2, allow_inf_nan=False)
    descripcion: Texto
    proximo_mantenimiento: date | None = None
    referencia_documental: Texto | None = Field(
        default=None, description="Referencia de solo lectura; no permite subir archivos."
    )

    @model_validator(mode="after")
    def validar(self) -> Self:
        if not self.proveedor and not self.tecnico:
            raise ValueError("Se requiere proveedor o tecnico")
        if self.fecha_inicio.tzinfo is None:
            raise ValueError("fecha_inicio requiere zona horaria")
        return self


class MantenimientoCerrar(Observacion):
    fecha_cierre: datetime

    @model_validator(mode="after")
    def validar(self) -> Self:
        if self.fecha_cierre.tzinfo is None:
            raise ValueError("fecha_cierre requiere zona horaria")
        return self


class BajaCrear(BaseModel):
    model_config = ConfigDict(extra="forbid")
    motivo: Texto
    fecha_baja: date


class MovimientoSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    activo_id: UUID
    tipo: Literal["asignacion", "devolucion", "traslado", "mantenimiento", "baja"]
    estado_anterior: str
    estado_nuevo: str
    ocurrido_en: datetime
    actor_id: UUID
    observacion: str
    ubicacion_origen_id: UUID | None
    ubicacion_destino_id: UUID | None
    asignacion_id: UUID | None
    traslado_id: UUID | None
    mantenimiento_id: UUID | None
    baja_id: UUID | None


class AsignacionSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    activo_id: UUID
    empleado_id: UUID
    ubicacion_id: UUID
    asignado_por: UUID
    asignada_en: datetime
    devuelta_en: datetime | None
    devuelto_por: UUID | None
    observaciones: str


class TrasladoSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    activo_id: UUID
    ubicacion_origen_id: UUID
    ubicacion_destino_id: UUID
    estado: Literal["abierto", "confirmado"]
    estado_activo_previo: str
    solicitado_por: UUID
    solicitado_en: datetime
    confirmado_por: UUID | None
    confirmado_en: datetime | None
    observacion: str


class MantenimientoSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    activo_id: UUID
    tipo: Literal["preventivo", "correctivo"]
    descripcion: str
    estado: Literal["abierto", "cerrado"]
    estado_activo_previo: str
    fecha_inicio: datetime
    fecha_cierre: datetime | None
    proveedor: str | None
    tecnico: str | None
    costo: Decimal
    proximo_mantenimiento: date | None
    referencia_documental: str | None
    creado_por: UUID
    cerrado_por: UUID | None
    creado_en: datetime
    actualizado_en: datetime


class BajaSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    activo_id: UUID
    motivo: str
    fecha_baja: date
    autorizada_por: UUID
    registrada_en: datetime
