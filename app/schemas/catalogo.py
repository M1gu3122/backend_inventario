"""Contrato Pydantic de catalogos B1 (sedes, areas, ubicaciones, empleados y categorias)."""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import validar_correo

TIPOS_ESQUEMA: frozenset[str] = frozenset({"texto", "numero", "booleano", "fecha"})
_CAMPOS_RESERVADOS = frozenset({"__proto__", "prototype", "constructor"})
_PATRON_CAMPO = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_CLAVES_DEFINICION = frozenset({"tipo", "requerido"})


def validar_esquema_campos(valor: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Valida definiciones JSON sin ejecutar expresiones ni SQL.

    Cada campo declara ``tipo`` (texto, numero, booleano o fecha) y opcionalmente
    ``requerido``. Los nombres son snake_case ASCII de hasta 64 caracteres y no
    pueden coincidir con nombres peligrosos de prototipo.
    """

    normalizado: dict[str, dict[str, Any]] = {}
    for nombre, definicion in valor.items():
        if not isinstance(nombre, str) or nombre in _CAMPOS_RESERVADOS:
            raise ValueError(f"Nombre de campo no permitido: {nombre!r}")
        if not _PATRON_CAMPO.match(nombre):
            raise ValueError(
                f"El campo {nombre!r} debe ser snake_case ASCII y comenzar con letra "
                "(maximo 64 caracteres)"
            )
        if not isinstance(definicion, dict):
            raise ValueError(f"La definicion de {nombre!r} debe ser un objeto")
        claves = set(definicion)
        if not claves.issubset(_CLAVES_DEFINICION):
            raise ValueError(f"La definicion de {nombre!r} solo admite 'tipo' y 'requerido'")
        tipo = definicion.get("tipo")
        if tipo not in TIPOS_ESQUEMA:
            raise ValueError(f"El tipo de {nombre!r} debe ser texto, numero, booleano o fecha")
        requerido = definicion.get("requerido", False)
        if not isinstance(requerido, bool):
            raise ValueError(f"'requerido' de {nombre!r} debe ser booleano")
        normalizado[nombre] = {"tipo": tipo, "requerido": requerido}
    return normalizado


class _Entrada(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class _Salida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    creado_en: datetime
    actualizado_en: datetime


# --- Sedes -----------------------------------------------------------------


class SedeCrear(_Entrada):
    codigo: str = Field(min_length=1, max_length=255)
    nombre: str = Field(min_length=1, max_length=255)
    direccion: str | None = Field(default=None, max_length=255)


class SedeActualizar(_Entrada):
    codigo: str = Field(min_length=1, max_length=255)
    nombre: str = Field(min_length=1, max_length=255)
    direccion: str | None = Field(max_length=255)
    activa: bool


class SedeSalida(_Salida):
    codigo: str
    nombre: str
    direccion: str | None
    activa: bool


# --- Areas -----------------------------------------------------------------


class AreaCrear(_Entrada):
    sede_id: uuid.UUID
    codigo: str = Field(min_length=1, max_length=255)
    nombre: str = Field(min_length=1, max_length=255)


class AreaActualizar(_Entrada):
    sede_id: uuid.UUID
    codigo: str = Field(min_length=1, max_length=255)
    nombre: str = Field(min_length=1, max_length=255)
    activa: bool


class AreaSalida(_Salida):
    sede_id: uuid.UUID
    codigo: str
    nombre: str
    activa: bool


# --- Ubicaciones -----------------------------------------------------------


class UbicacionCrear(_Entrada):
    area_id: uuid.UUID
    codigo: str = Field(min_length=1, max_length=255)
    nombre: str = Field(min_length=1, max_length=255)


class UbicacionActualizar(_Entrada):
    area_id: uuid.UUID
    codigo: str = Field(min_length=1, max_length=255)
    nombre: str = Field(min_length=1, max_length=255)
    activa: bool


class UbicacionSalida(_Salida):
    area_id: uuid.UUID
    codigo: str
    nombre: str
    activa: bool


# --- Empleados -------------------------------------------------------------


class EmpleadoCrear(_Entrada):
    documento: str = Field(min_length=1, max_length=255)
    nombre_completo: str = Field(min_length=1, max_length=255)
    ubicacion_id: uuid.UUID
    cargo: str = Field(min_length=1, max_length=255)
    correo: str | None = Field(default=None, max_length=254)

    @field_validator("correo", mode="before")
    @classmethod
    def _correo_vacio_a_null(cls, valor: str | None) -> str | None:
        if valor is None:
            return None
        texto = valor.strip()
        return None if texto == "" else validar_correo(texto)


class EmpleadoActualizar(_Entrada):
    documento: str = Field(min_length=1, max_length=255)
    nombre_completo: str = Field(min_length=1, max_length=255)
    ubicacion_id: uuid.UUID
    cargo: str = Field(min_length=1, max_length=255)
    correo: str | None = Field(max_length=254)
    activo: bool

    @field_validator("correo", mode="before")
    @classmethod
    def _correo_vacio_a_null(cls, valor: str | None) -> str | None:
        if valor is None:
            return None
        texto = valor.strip()
        return None if texto == "" else validar_correo(texto)


class EmpleadoSalida(_Salida):
    documento: str
    nombre_completo: str
    ubicacion_id: uuid.UUID
    cargo: str
    correo: str | None
    activo: bool


# --- Categorias ------------------------------------------------------------


class CategoriaCrear(_Entrada):
    codigo: str = Field(min_length=1, max_length=255, pattern=r"^[A-Za-z]+$")
    nombre: str = Field(min_length=1, max_length=255)
    esquema_campos: dict[str, Any] = Field(default_factory=dict)

    @field_validator("esquema_campos")
    @classmethod
    def _esquema_valido(cls, valor: dict[str, Any]) -> dict[str, Any]:
        return validar_esquema_campos(valor)


class CategoriaActualizar(_Entrada):
    codigo: str = Field(min_length=1, max_length=255, pattern=r"^[A-Za-z]+$")
    nombre: str = Field(min_length=1, max_length=255)
    esquema_campos: dict[str, Any]
    activa: bool

    @field_validator("esquema_campos")
    @classmethod
    def _esquema_valido(cls, valor: dict[str, Any]) -> dict[str, Any]:
        return validar_esquema_campos(valor)


class CategoriaSalida(_Salida):
    codigo: str
    nombre: str
    esquema_campos: dict[str, Any]
    activa: bool
