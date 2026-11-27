"""Errores de aplicacion traducidos a respuestas RFC 7807."""

from __future__ import annotations

from typing import Any


class ErrorAplicacion(Exception):
    """Error controlado de la API."""

    status_code: int = 500
    code: str = "error_interno"
    title: str = "Error interno"

    def __init__(
        self,
        detail: str | None = None,
        *,
        code: str | None = None,
        title: str | None = None,
        status_code: int | None = None,
        headers: dict[str, str] | None = None,
        errors: list[dict[str, str]] | None = None,
    ) -> None:
        self.detail = detail or self.title
        if code is not None:
            self.code = code
        if title is not None:
            self.title = title
        if status_code is not None:
            self.status_code = status_code
        self.headers = headers
        self.errors = errors
        super().__init__(self.detail)


class CredencialesInvalidas(ErrorAplicacion):
    status_code = 401
    code = "credenciales_invalidas"
    title = "Credenciales invalidas"

    def __init__(self) -> None:
        super().__init__("El correo o la contrasena no son correctos")


class SesionInvalida(ErrorAplicacion):
    status_code = 401
    code = "sesion_invalida"
    title = "Sesion invalida"

    def __init__(self, detail: str = "El token de acceso o de refresco no es valido") -> None:
        super().__init__(detail)


class PermisoDenegado(ErrorAplicacion):
    status_code = 403
    code = "permiso_denegado"
    title = "Permiso denegado"

    def __init__(self, detalle: str = "El usuario no tiene el permiso requerido") -> None:
        super().__init__(detalle)


class OrigenInvalido(ErrorAplicacion):
    status_code = 403
    code = "origen_invalido"
    title = "Origen no permitido"

    def __init__(self) -> None:
        super().__init__("El origen de la peticion no esta permitido")


class ValidacionError(ErrorAplicacion):
    status_code = 422
    code = "validacion"
    title = "Solicitud invalida"

    def __init__(
        self,
        errors: list[dict[str, str]] | None = None,
        detail: str = "La solicitud contiene campos invalidos",
    ) -> None:
        super().__init__(detail, errors=errors)


class CuentaBloqueada(ErrorAplicacion):
    status_code = 429
    code = "cuenta_bloqueada"
    title = "Cuenta bloqueada temporalmente"

    def __init__(self, segundos: int) -> None:
        segundos = max(1, int(segundos))
        super().__init__(
            f"La cuenta esta bloqueada. Reintente en {segundos} segundos.",
            headers={"Retry-After": str(segundos)},
        )


class NoEncontrado(ErrorAplicacion):
    status_code = 404
    code = "no_encontrado"
    title = "Recurso no encontrado"

    def __init__(self, detalle: str = "El recurso no existe") -> None:
        super().__init__(detalle)


class Conflicto(ErrorAplicacion):
    status_code = 409
    code = "conflicto"
    title = "Conflicto de estado"


class ErrorInterno(ErrorAplicacion):
    status_code = 500
    code = "error_interno"
    title = "Error interno"


def errores_validacion(lista: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Normaliza los errores de Pydantic al contrato ``[{field,message}]``."""

    normalizados: list[dict[str, str]] = []
    for error in lista:
        ubicacion = [
            str(parte) for parte in error.get("loc", ()) if parte not in ("body", "query", "path")
        ]
        campo = ".".join(ubicacion) or "body"
        normalizados.append({"field": campo, "message": str(error.get("msg", "Valor invalido"))})
    return normalizados
