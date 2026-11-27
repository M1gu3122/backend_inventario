"""Contratos Pydantic para importación CSV."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ImportacionDryRunFila(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    numero_fila: int
    valida: bool
    datos: dict[str, Any] = Field(default_factory=dict)
    errores: list[str] = Field(default_factory=list)
    accion: str  # 'crear' | 'actualizar' | 'omitir'
    activo_existente_id: UUID | None = None


class ImportacionDryRunRespuesta(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    total_filas: int
    filas_validas: int
    filas_invalidas: int
    filas_crear: int
    filas_actualizar: int
    filas_omitir: int
    detalles: list[ImportacionDryRunFila]
    resumen_errores: dict[str, int] = Field(default_factory=dict)


class ImportacionConfirmar(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dry_run_id: str  # En implementación real, se guardaría el dry-run; aquí se reenvía
    sobrescribir_existentes: bool = False


class ImportacionConfirmarRespuesta(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    creados: int
    actualizados: int
    total_procesados: int
    errores: list[str] = Field(default_factory=list)


class ImportacionPlantillaRespuesta(BaseModel):
    contenido: str
    encoding: str = "utf-8"
    delimitador: str = ","


__all__ = [
    "ImportacionDryRunFila",
    "ImportacionDryRunRespuesta",
    "ImportacionConfirmar",
    "ImportacionConfirmarRespuesta",
    "ImportacionPlantillaRespuesta",
]
