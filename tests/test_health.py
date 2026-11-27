"""Salud y superficie publica del contrato."""

from __future__ import annotations

import json
from pathlib import Path

import httpx


async def test_health_responde_ok(cliente: httpx.AsyncClient) -> None:
    respuesta = await cliente.get("/health")
    assert respuesta.status_code == 200
    assert respuesta.json() == {"status": "ok"}


async def test_rutas_sin_barra_final(cliente: httpx.AsyncClient) -> None:
    assert (await cliente.get("/health/")).status_code == 404


async def test_openapi_expone_contrato_fase0_y_B1(aplicacion) -> None:
    esquema = aplicacion.openapi()
    rutas = set(esquema["paths"])
    # B0 routes
    assert "/health" in rutas
    assert "/api/v1/auth/login" in rutas
    assert "/api/v1/auth/refresh" in rutas
    assert "/api/v1/auth/me" in rutas
    assert "/api/v1/auth/logout" in rutas
    # B1 catalog routes
    assert "/api/v1/sedes" in rutas
    assert "/api/v1/areas" in rutas
    assert "/api/v1/ubicaciones" in rutas
    assert "/api/v1/empleados" in rutas
    assert "/api/v1/categorias" in rutas
    # B2/B3/B4 routes - check for collection endpoints
    assert "/api/v1/activos" in rutas
    assert "/api/v1/licencias" in rutas
    assert "/api/v1/importacion/plantilla" in rutas
    assert "/api/v1/importacion/dry-run" in rutas
    assert "/api/v1/importacion/confirmar" in rutas
    assert "/api/v1/auditoria/logs" in rutas
    assert "/api/v1/auditoria/reportes/kpis" in rutas
    assert not any(ruta.endswith("/") for ruta in rutas)
    assert esquema["info"]["version"] == "1.0.0"


async def test_docs_y_openapi_disponibles(cliente: httpx.AsyncClient) -> None:
    docs = await cliente.get("/docs")
    assert docs.status_code == 200
    esquema = await cliente.get("/openapi.json")
    assert esquema.status_code == 200
    assert "/api/v1/auth/login" in esquema.json()["paths"]


def test_exportacion_reproducible_de_openapi(tmp_path: Path) -> None:
    from app.core.openapi_export import main

    destino = tmp_path / "openapi.json"
    assert main(str(destino)) == 0
    contenido = json.loads(destino.read_text(encoding="utf-8"))
    assert contenido["openapi"].startswith("3.")
    assert "/health" in contenido["paths"]
