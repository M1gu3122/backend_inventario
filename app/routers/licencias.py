"""Endpoints de licencias y asignaciones.

Lectura permitida a los cuatro roles TI (inventario:ver); escritura
solo a ``encargado`` (licencias:gestionar). Asignación/liberación
requiere movimientos:registrar.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.config.database import get_db
from app.core.deps import ContextoUsuario, ip_cliente, requerir_permiso
from app.exceptions.errors import ValidacionError
from app.schemas.common import Pagina, problem_example
from app.schemas.licencia import (
    LicenciaActualizar,
    LicenciaAsignacionSalida,
    LicenciaAsignar,
    LicenciaCrear,
    LicenciaLiberar,
    LicenciaResumenSalida,
    LicenciaSalida,
)
from app.services import licencia_service

_LECTURA = requerir_permiso("inventario:ver")
_ESCRITURA = requerir_permiso("licencias:gestionar")
_OPERADOR = requerir_permiso("movimientos:registrar")

ContextoLectura = Annotated[ContextoUsuario, Depends(_LECTURA)]
ContextoEscritura = Annotated[ContextoUsuario, Depends(_ESCRITURA)]
ContextoOperador = Annotated[ContextoUsuario, Depends(_OPERADOR)]
Sesion = Annotated[Session, Depends(get_db)]
Ip = Annotated[str | None, Depends(ip_cliente)]
Offset = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=100)]
LicenciaId = Annotated[uuid.UUID, Path(description="Identificador UUID de la licencia")]
AsignacionId = Annotated[uuid.UUID, Path(description="Identificador UUID de la asignación")]

_RESPUESTAS_LECTURA = {
    401: problem_example(401, "sesion_invalida", "Sesión inválida", "Falta el token de acceso"),
    403: problem_example(
        403, "permiso_denegado", "Permiso denegado", "El usuario no tiene el permiso requerido"
    ),
    422: problem_example(
        422, "validacion", "Solicitud inválida", "La solicitud contiene campos inválidos"
    ),
}
_RESPUESTAS_DETALLE = {
    **_RESPUESTAS_LECTURA,
    404: problem_example(404, "no_encontrado", "Recurso no encontrado", "El recurso no existe"),
}
_RESPUESTAS_ESCRITURA = {
    **_RESPUESTAS_DETALLE,
    409: problem_example(
        409, "conflicto", "Conflicto de estado", "Conflicto de integridad o validación"
    ),
}


def _pagina(items, salida, total: int, offset: int, limit: int) -> Pagina:
    return Pagina(
        items=[salida.model_validate(item) for item in items],
        total=total,
        offset=offset,
        limit=limit,
    )


router = APIRouter(prefix="/api/v1/licencias", tags=["Licencias"])


@router.get("", response_model=Pagina[LicenciaSalida], responses=_RESPUESTAS_LECTURA)
async def listar_licencias(
    contexto: ContextoLectura,
    sesion: Sesion,
    vigencia_desde: str | None = Query(
        None, description="Filtrar por vigencia fin desde (YYYY-MM-DD)"
    ),
    vigencia_hasta: str | None = Query(
        None, description="Filtrar por vigencia fin hasta (YYYY-MM-DD)"
    ),
    solo_vigentes: bool = Query(False, description="Solo licencias vigentes hoy"),
    offset: Offset = 0,
    limit: Limit = 20,
) -> Pagina[LicenciaSalida]:
    """Lista licencias con filtros opcionales por vigencia."""
    from datetime import date

    vd = date.fromisoformat(vigencia_desde) if vigencia_desde else None
    vh = date.fromisoformat(vigencia_hasta) if vigencia_hasta else None
    items, total = licencia_service.listar(
        sesion,
        vigencia_desde=vd,
        vigencia_hasta=vh,
        solo_vigentes=solo_vigentes,
        offset=offset,
        limit=limit,
    )
    return _pagina(items, LicenciaSalida, total, offset, limit)


@router.get("/resumen", response_model=list[LicenciaResumenSalida], responses=_RESPUESTAS_LECTURA)
async def resumen_licencias(
    contexto: ContextoLectura, sesion: Sesion
) -> list[LicenciaResumenSalida]:
    """Resumen de licencias para dashboard:

    asientos totales/usados/disponibles y días para vencer."""
    resumen = licencia_service.obtener_resumen_licencias(sesion)
    return [LicenciaResumenSalida(**r) for r in resumen]


@router.get("/por-vencer", response_model=list[LicenciaSalida], responses=_RESPUESTAS_LECTURA)
async def licencias_por_vencer(
    contexto: ContextoLectura,
    sesion: Sesion,
    dias: Annotated[
        int, Query(ge=1, le=365, description="Días hacia adelante para buscar vencimientos")
    ] = 30,
) -> list[LicenciaSalida]:
    """Licencias que vencen en los próximos N días (alerta de dashboard)."""
    licencias = licencia_service.obtener_licencias_por_vencer(sesion, dias)
    return [LicenciaSalida.model_validate(licencia) for licencia in licencias]


@router.get(
    "/{licencia_id}",
    response_model=LicenciaSalida,
    responses=_RESPUESTAS_DETALLE,
)
async def obtener_licencia(
    contexto: ContextoLectura, sesion: Sesion, licencia_id: LicenciaId
) -> LicenciaSalida:
    """Obtiene una licencia por su identificador."""
    licencia = licencia_service.detalle(sesion, licencia_id=licencia_id)
    return LicenciaSalida.model_validate(licencia)


@router.post(
    "",
    response_model=LicenciaSalida,
    status_code=201,
    responses=_RESPUESTAS_ESCRITURA,
)
async def crear_licencia(
    datos: LicenciaCrear,
    contexto: ContextoEscritura,
    sesion: Sesion,
    ip: Ip,
) -> LicenciaSalida:
    """Crea una nueva licencia. Requiere permiso licencias:gestionar (solo encargado)."""
    from decimal import Decimal

    licencia = licencia_service.crear(
        sesion=sesion,
        usuario_id=contexto.usuario.id,
        producto=datos.producto,
        proveedor=datos.proveedor,
        asientos_totales=datos.asientos_totales,
        vigencia_inicio=datos.vigencia_inicio,
        vigencia_fin=datos.vigencia_fin,
        costo=Decimal(str(datos.costo)),
        observaciones=datos.observaciones,
        actor_correo=contexto.usuario.correo,
        ip=ip,
    )
    return LicenciaSalida.model_validate(licencia)


@router.put(
    "/{licencia_id}",
    response_model=LicenciaSalida,
    responses=_RESPUESTAS_ESCRITURA,
)
async def actualizar_licencia(
    datos: LicenciaActualizar,
    contexto: ContextoEscritura,
    sesion: Sesion,
    licencia_id: LicenciaId,
    ip: Ip,
) -> LicenciaSalida:
    """Actualiza una licencia existente. Requiere permiso licencias:gestionar (solo encargado)."""
    from decimal import Decimal

    licencia = licencia_service.actualizar(
        sesion=sesion,
        usuario_id=contexto.usuario.id,
        licencia_id=licencia_id,
        producto=datos.producto,
        proveedor=datos.proveedor,
        asientos_totales=datos.asientos_totales,
        vigencia_inicio=datos.vigencia_inicio,
        vigencia_fin=datos.vigencia_fin,
        costo=Decimal(str(datos.costo)),
        observaciones=datos.observaciones,
        actor_correo=contexto.usuario.correo,
        ip=ip,
    )
    return LicenciaSalida.model_validate(licencia)


# --- Asignaciones de licencias -----------------------------------------------


@router.get(
    "/{licencia_id}/asignaciones",
    response_model=Pagina[LicenciaAsignacionSalida],
    responses=_RESPUESTAS_LECTURA,
)
async def listar_asignaciones_licencia(
    contexto: ContextoLectura,
    sesion: Sesion,
    licencia_id: LicenciaId,
    titular_tipo: str | None = Query(
        None, description="Filtrar por tipo de titular (empleado|activo)"
    ),
    titular_id: Annotated[uuid.UUID | None, Query(description="Filtrar por ID de titular")] = None,
    solo_activas: bool = Query(True, description="Solo asignaciones no liberadas"),
    offset: Offset = 0,
    limit: Limit = 20,
) -> Pagina[LicenciaAsignacionSalida]:
    """Lista asignaciones de una licencia."""
    items, total = licencia_service.listar_asignaciones(
        sesion,
        licencia_id=licencia_id,
        titular_tipo=titular_tipo,
        titular_id=titular_id,
        solo_activas=solo_activas,
        offset=offset,
        limit=limit,
    )
    return _pagina(items, LicenciaAsignacionSalida, total, offset, limit)


@router.post(
    "/{licencia_id}/asignaciones",
    response_model=LicenciaAsignacionSalida,
    status_code=201,
    responses=_RESPUESTAS_ESCRITURA,
)
async def asignar_licencia(
    licencia_id: LicenciaId,
    datos: LicenciaAsignar,
    contexto: ContextoOperador,
    sesion: Sesion,
    ip: Ip,
) -> LicenciaAsignacionSalida:
    """Asigna asientos de una licencia a un empleado o activo.
    Permite múltiples asientos por titular (suma a asignación existente)."""
    if datos.licencia_id != licencia_id:
        raise ValidacionError(
            errors=[
                {
                    "field": "licencia_id",
                    "message": "El licencia_id de la ruta y del cuerpo deben coincidir",
                }
            ]
        )

    asignacion = licencia_service.asignar(
        sesion=sesion,
        usuario_id=contexto.usuario.id,
        licencia_id=licencia_id,
        titular_tipo=datos.titular_tipo,
        titular_id=datos.titular_id,
        asientos=datos.asientos,
        actor_correo=contexto.usuario.correo,
        ip=ip,
    )
    return LicenciaAsignacionSalida.model_validate(asignacion)


@router.post(
    "/asignaciones/{asignacion_id}/liberar",
    response_model=LicenciaAsignacionSalida,
    status_code=200,
    responses=_RESPUESTAS_ESCRITURA,
)
async def liberar_licencia(
    asignacion_id: AsignacionId,
    datos: LicenciaLiberar,
    contexto: ContextoOperador,
    sesion: Sesion,
    ip: Ip,
) -> LicenciaAsignacionSalida:
    """Libera una asignación de licencia (explícita y auditada).
    Devolver hardware no libera automáticamente la licencia."""
    asignacion = licencia_service.liberar(
        sesion=sesion,
        usuario_id=contexto.usuario.id,
        asignacion_id=asignacion_id,
        motivo=datos.motivo,
        actor_correo=contexto.usuario.correo,
        ip=ip,
    )
    return LicenciaAsignacionSalida.model_validate(asignacion)


Routers = (router,)

__all__ = ["Routers"]
