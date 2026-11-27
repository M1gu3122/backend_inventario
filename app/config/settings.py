"""Configuracion tipada leida desde variables de entorno.

Contrato de fase 0 (docs/ACUERDOS-IMPLEMENTACION.md):

* ``DATABASE_URL``: conexion de la API (rol ``inventario_app``, psycopg sync).
* ``MIGRATION_DATABASE_URL``: conexion del migrador (rol ``inventario_migrador``).
* ``APP_ENV``: ``demo`` | ``test`` | ``production``.
* ``JWT_SECRET``: obligatorio, sin valor por defecto inseguro.
* ``ALLOWED_ORIGINS``: origenes permitidos separados por comas.
* ``COOKIE_SECURE``: ``true``/``false``.
* ``DEMO_PASSWORD``: usada solo por el seed de demostracion.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

AppEnv = Literal["demo", "test", "production"]


class Settings(BaseSettings):
    """Configuracion inmutable de la aplicacion."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: AppEnv = "production"
    database_url: str = Field(min_length=1)
    migration_database_url: str | None = None
    jwt_secret: str = Field(min_length=32)
    allowed_origins: str = "http://localhost:5173,http://localhost:3000"
    cookie_secure: bool = True
    demo_password: str | None = None
    documentos_local_root: Path | None = None
    sharepoint_tenant_id: str = ""
    sharepoint_client_id: str = ""
    sharepoint_client_secret: str = Field(default="", repr=False)
    sharepoint_drive_id: str = ""
    sharepoint_folder_id: str = ""
    azure_ocr_endpoint: str = ""
    azure_ocr_key: str = Field(default="", repr=False)
    paddle_ocr_enabled: bool = False

    access_token_expire_seconds: int = 900
    refresh_token_expire_days: int = 7
    jwt_algorithm: str = "HS256"

    @field_validator("database_url", "migration_database_url")
    @classmethod
    def _normalizar_url(cls, valor: str | None) -> str | None:
        if valor is None:
            return None
        valor = valor.strip()
        if not valor:
            raise ValueError("La URL de base de datos no puede estar vacia")
        if not valor.startswith(("postgresql://", "postgresql+psycopg://")):
            raise ValueError(
                "La URL de base de datos debe usar PostgreSQL con psycopg 3 "
                "('postgresql+psycopg://...'). No se admite SQLite ni otro motor."
            )
        if valor.startswith("postgresql://"):
            return "postgresql+psycopg://" + valor[len("postgresql://") :]
        return valor

    @field_validator("allowed_origins")
    @classmethod
    def _origenes_no_vacios(cls, valor: str) -> str:
        if not any(parte.strip() for parte in valor.split(",")):
            raise ValueError("ALLOWED_ORIGINS debe declarar al menos un origen")
        return valor

    @model_validator(mode="after")
    def _produccion_exige_cookie_segura(self) -> Settings:
        if self.app_env == "production" and not self.cookie_secure:
            raise ValueError("COOKIE_SECURE debe ser true cuando APP_ENV=production")
        return self

    @property
    def origenes_permitidos(self) -> list[str]:
        return [origen.strip() for origen in self.allowed_origins.split(",") if origen.strip()]

    @property
    def refresh_token_expire_seconds(self) -> int:
        return self.refresh_token_expire_days * 24 * 60 * 60


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Devuelve la configuracion (cacheada) del proceso actual."""

    return Settings()
