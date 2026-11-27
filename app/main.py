"""Punto de entrada de la API de INVENTARIO_IT (MVP Fase 1)."""

from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config.settings import get_settings
from app.exceptions.handlers import registrar_manejadores
from app.routers import (
    activos,
    auditoria,
    auth,
    catalogos,
    documentos,
    garantias,
    health,
    importacion,
    licencias,
    movimientos,
    propuestas,
    usuarios_admin,
)

DESCRIPCION = """
API de autenticacion, roles, catalogos, administracion de usuarios, activos,
licencias, importacion CSV, auditoria y reportes de INVENTARIO_IT.

Etapa B1: sedes, areas, ubicaciones, empleados, categorias, usuarios y roles.
Etapa B2: activos. Etapa B3: asignaciones y movimientos del ciclo de vida.
Etapa B4: licencias, importacion CSV, auditoria y reportes.
Los errores usan `application/problem+json` (RFC 7807).
Las rutas no llevan barra final y los catalogos solo se inactivan, nunca se borran.
"""


def create_app() -> FastAPI:
    settings = get_settings()
    aplicacion = FastAPI(
        title="INVENTARIO IT API",
        version="1.0.0",
        description=DESCRIPCION,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        redirect_slashes=False,
        openapi_tags=[
            {"name": "Salud", "description": "Sonda de disponibilidad."},
            {
                "name": "Documentos",
                "description": "Metadatos de referencia, resultados OCR y reproceso controlado.",
            },
            {"name": "Autenticacion", "description": "Sesion JWT con refresh rotativo."},
            {"name": "Sedes", "description": "Sedes; lectura TI, escritura admin."},
            {"name": "Areas", "description": "Areas por sede; lectura TI, escritura admin."},
            {
                "name": "Ubicaciones",
                "description": "Ubicaciones por area; lectura TI, escritura admin.",
            },
            {
                "name": "Empleados",
                "description": "Empleados del inventario; lectura TI, escritura admin.",
            },
            {
                "name": "Categorias",
                "description": "Categorias con esquema JSONB; lectura TI, escritura admin.",
            },
            {
                "name": "Activos",
                "description": "Activos del inventario; lectura TI, escritura encargado.",
            },
            {
                "name": "Licencias",
                "description": (
                    "Licencias con asientos, vigencia y costo; lectura TI, escritura encargado."
                ),
            },
            {
                "name": "Garantías",
                "description": "Garantías por activo; lectura TI y gestión del encargado.",
            },
            {
                "name": "Importación CSV",
                "description": "Importación con dry-run, validación y confirmación transaccional.",
            },
            {
                "name": "Auditoría y Reportes",
                "description": "Auditoría append-only y reportes básicos; solo admin/auditor.",
            },
            {
                "name": "Usuarios",
                "description": "Administracion de usuarios; solo admin.",
            },
            {"name": "Roles", "description": "Consulta de roles; solo admin."},
            {
                "name": "Propuestas",
                "description": (
                    "Propuestas manuales y revisión humana; lectura TI, revisión encargado."
                ),
            },
            {
                "name": "Movimientos",
                "description": (
                    "Ciclo de vida: asignación, devolución, traslado, mantenimiento, baja."
                ),
            },
        ],
    )
    aplicacion.add_middleware(
        CORSMiddleware,
        allow_origins=settings.origenes_permitidos,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Origin"],
    )
    registrar_manejadores(aplicacion)
    aplicacion.include_router(health.router)
    aplicacion.include_router(auth.router)
    for router in catalogos.Routers:
        aplicacion.include_router(router)
    for router in usuarios_admin.Routers:
        aplicacion.include_router(router)
    for router in activos.Routers:
        aplicacion.include_router(router)
    for router in licencias.Routers:
        aplicacion.include_router(router)
    aplicacion.include_router(garantias.router)
    for router in importacion.Routers:
        aplicacion.include_router(router)
    for router in auditoria.Routers:
        aplicacion.include_router(router)
    aplicacion.include_router(movimientos.router)
    aplicacion.include_router(propuestas.router)
    aplicacion.include_router(documentos.router)
    return aplicacion


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logging.getLogger("httpx").setLevel(logging.WARNING)

app = create_app()
