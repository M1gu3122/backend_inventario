"""Manejadores globales: todo error responde ``application/problem+json``."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.exceptions.errors import ErrorAplicacion, errores_validacion

logger = logging.getLogger("inventario_it.errores")

_TITULOS_HTTP = {
    400: "Solicitud invalida",
    401: "No autenticado",
    403: "Permiso denegado",
    404: "Recurso no encontrado",
    405: "Metodo no permitido",
    409: "Conflicto",
    415: "Medio no soportado",
    422: "Solicitud invalida",
    429: "Demasiadas solicitudes",
    500: "Error interno",
}


def _codigo_http(status: int) -> str:
    if status == 404:
        return "no_encontrado"
    if status == 405:
        return "metodo_no_permitido"
    if status == 401:
        return "sesion_invalida"
    if status == 403:
        return "permiso_denegado"
    if status == 429:
        return "demasiadas_solicitudes"
    return "error_http"


def respuesta_problema(
    request: Request,
    *,
    status: int,
    code: str,
    title: str,
    detail: str,
    headers: dict[str, str] | None = None,
    errors: list[dict[str, str]] | None = None,
) -> JSONResponse:
    cuerpo: dict[str, object] = {
        "type": "about:blank",
        "title": title,
        "status": status,
        "detail": detail,
        "instance": request.url.path,
        "code": code,
    }
    if errors:
        cuerpo["errors"] = errors
    return JSONResponse(
        content=cuerpo,
        status_code=status,
        media_type="application/problem+json",
        headers=headers,
    )


async def manejar_error_aplicacion(request: Request, exc: ErrorAplicacion) -> JSONResponse:
    return respuesta_problema(
        request,
        status=exc.status_code,
        code=exc.code,
        title=exc.title,
        detail=exc.detail,
        headers=exc.headers,
        errors=exc.errors,
    )


async def manejar_validacion(request: Request, exc: RequestValidationError) -> JSONResponse:
    return respuesta_problema(
        request,
        status=422,
        code="validacion",
        title="Solicitud invalida",
        detail="La solicitud contiene campos invalidos",
        errors=errores_validacion(list(exc.errors())),
    )


async def manejar_http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    status = exc.status_code
    return respuesta_problema(
        request,
        status=status,
        code=_codigo_http(status),
        title=_TITULOS_HTTP.get(status, "Error HTTP"),
        detail=str(exc.detail),
        headers=dict(exc.headers) if exc.headers else None,
    )


async def manejar_excepcion(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Error no controlado en %s %s", request.method, request.url.path, exc_info=exc)
    return respuesta_problema(
        request,
        status=500,
        code="error_interno",
        title="Error interno",
        detail="Ocurrio un error interno. Intente de nuevo mas tarde.",
    )


def registrar_manejadores(app: FastAPI) -> None:
    app.add_exception_handler(ErrorAplicacion, manejar_error_aplicacion)
    app.add_exception_handler(RequestValidationError, manejar_validacion)
    app.add_exception_handler(StarletteHTTPException, manejar_http)
    app.add_exception_handler(Exception, manejar_excepcion)
