"""Endpoints de autenticacion del contrato de fase 0."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Request, Response
from sqlalchemy.orm import Session

from app.config.database import get_db
from app.config.settings import get_settings
from app.core.deps import (
    ContextoUsuario,
    agente_cliente,
    ip_cliente,
    usuario_autenticado,
    validar_origen,
)
from app.schemas.auth import LoginRequest, SesionSalida, UsuarioSalida
from app.schemas.common import problem_example
from app.services import auth_service

router = APIRouter(prefix="/api/v1/auth", tags=["Autenticacion"])

COOKIE_REFRESH = "refresh_token"
COOKIE_PATH = "/api/v1/auth"

_RESPUESTAS_ERROR = {
    401: problem_example(401, "sesion_invalida", "Sesion invalida", "Credenciales no validas"),
    403: problem_example(403, "origen_invalido", "Origen no permitido", "Origen no permitido"),
    422: problem_example(422, "validacion", "Solicitud invalida", "Campos invalidos"),
    429: problem_example(429, "cuenta_bloqueada", "Cuenta bloqueada", "Reintente mas tarde"),
}


def _escribir_cookie_refresh(respuesta: Response, resultado: auth_service.ResultadoSesion) -> None:
    settings = get_settings()
    respuesta.set_cookie(
        key=COOKIE_REFRESH,
        value=resultado.refresh_token,
        max_age=settings.refresh_token_expire_seconds,
        expires=resultado.expira_refresh,
        path=COOKIE_PATH,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )


def _borrar_cookie_refresh(respuesta: Response) -> None:
    settings = get_settings()
    respuesta.delete_cookie(
        key=COOKIE_REFRESH,
        path=COOKIE_PATH,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )


@router.post(
    "/login",
    response_model=SesionSalida,
    summary="Inicia sesion con correo y contrasena",
    responses=_RESPUESTAS_ERROR,
)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    sesion: Annotated[Session, Depends(get_db)],
) -> SesionSalida:
    resultado = auth_service.login(
        sesion,
        email=payload.email,
        password=payload.password,
        ip=ip_cliente(request),
        user_agent=agente_cliente(request),
    )
    _escribir_cookie_refresh(response, resultado)
    return resultado.salida()


@router.post(
    "/refresh",
    response_model=SesionSalida,
    summary="Rota el refresh token y emite una sesion nueva",
    responses=_RESPUESTAS_ERROR,
)
def refresh(
    request: Request,
    response: Response,
    _origen: Annotated[None, Depends(validar_origen)],
    sesion: Annotated[Session, Depends(get_db)],
    refresh_token: Annotated[str | None, Cookie(alias=COOKIE_REFRESH)] = None,
) -> SesionSalida:
    resultado = auth_service.refrescar(
        sesion,
        token_plano=refresh_token,
        ip=ip_cliente(request),
        user_agent=agente_cliente(request),
    )
    _escribir_cookie_refresh(response, resultado)
    return resultado.salida()


@router.get(
    "/me",
    response_model=UsuarioSalida,
    summary="Devuelve el usuario autenticado y sus roles vigentes",
    responses={401: problem_example(401, "sesion_invalida", "Sesion invalida", "Token invalido")},
)
def me(contexto: Annotated[ContextoUsuario, Depends(usuario_autenticado)]) -> UsuarioSalida:
    return contexto.perfil()


@router.post(
    "/logout",
    status_code=204,
    response_class=Response,
    summary="Revoca el refresh token de la cookie; idempotente y sin access",
    responses={
        403: problem_example(403, "origen_invalido", "Origen no permitido", "Origen no permitido")
    },
)
def logout(
    request: Request,
    _origen: Annotated[None, Depends(validar_origen)],
    sesion: Annotated[Session, Depends(get_db)],
    refresh_token: Annotated[str | None, Cookie(alias=COOKIE_REFRESH)] = None,
) -> Response:
    auth_service.cerrar_sesion(sesion, token_plano=refresh_token, ip=ip_cliente(request))
    respuesta = Response(status_code=204)
    _borrar_cookie_refresh(respuesta)
    return respuesta


__all__ = ["router"]
