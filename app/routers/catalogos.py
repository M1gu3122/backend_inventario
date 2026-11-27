"""Endpoints B1 de catalogos: sedes, areas, ubicaciones, empleados y categorias.

Lectura permitida a los cuatro roles TI; escritura solo a ``admin``.
No existe DELETE fisico: la inactivacion se hace con PUT y ``activa``/``activo``.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.config.database import get_db
from app.core.deps import ContextoUsuario, ip_cliente, requerir_permiso
from app.schemas.catalogo import (
    AreaActualizar,
    AreaCrear,
    AreaSalida,
    CategoriaActualizar,
    CategoriaCrear,
    CategoriaSalida,
    EmpleadoActualizar,
    EmpleadoCrear,
    EmpleadoSalida,
    SedeActualizar,
    SedeCrear,
    SedeSalida,
    UbicacionActualizar,
    UbicacionCrear,
    UbicacionSalida,
)
from app.schemas.common import Pagina, problem_example
from app.services import catalogo_service
from app.services.catalogo_service import AREAS, CATEGORIAS, EMPLEADOS, SEDES, UBICACIONES

_LECTURA = requerir_permiso("inventario:ver")
_ESCRITURA = requerir_permiso("catalogos:gestionar")

ContextoLectura = Annotated[ContextoUsuario, Depends(_LECTURA)]
ContextoEscritura = Annotated[ContextoUsuario, Depends(_ESCRITURA)]
Sesion = Annotated[Session, Depends(get_db)]
Ip = Annotated[str | None, Depends(ip_cliente)]
Q = Annotated[str | None, Query(max_length=255)]
Offset = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=100)]
RecursoId = Annotated[uuid.UUID, Path(description="Identificador UUID del recurso")]

_RESPUESTAS_LECTURA = {
    401: problem_example(401, "sesion_invalida", "Sesion invalida", "Falta el token de acceso"),
    403: problem_example(
        403,
        "permiso_denegado",
        "Permiso denegado",
        "El usuario no tiene el permiso requerido",
    ),
    422: problem_example(
        422, "validacion", "Solicitud invalida", "La solicitud contiene campos invalidos"
    ),
}
_RESPUESTAS_DETALLE = {
    **_RESPUESTAS_LECTURA,
    404: problem_example(404, "no_encontrado", "Recurso no encontrado", "El recurso no existe"),
}
_RESPUESTAS_ESCRITURA = {
    **_RESPUESTAS_DETALLE,
    409: problem_example(
        409, "conflicto", "Conflicto de estado", "Conflicto de integridad o jerarquia"
    ),
}


def _pagina(items, salida, total: int, offset: int, limit: int) -> Pagina:
    return Pagina(
        items=[salida.model_validate(item) for item in items],
        total=total,
        offset=offset,
        limit=limit,
    )


# --- Sedes -----------------------------------------------------------------

router_sedes = APIRouter(prefix="/api/v1/sedes", tags=["Sedes"])


@router_sedes.get("", response_model=Pagina[SedeSalida], responses=_RESPUESTAS_LECTURA)
async def listar_sedes(
    contexto: ContextoLectura,
    sesion: Sesion,
    q: Q = None,
    activo: bool | None = None,
    offset: Offset = 0,
    limit: Limit = 20,
) -> Pagina[SedeSalida]:
    items, total = catalogo_service.listar(
        sesion, SEDES, q=q, activo=activo, padre_id=None, offset=offset, limit=limit
    )
    return _pagina(items, SedeSalida, total, offset, limit)


@router_sedes.get(
    "/{recurso_id}",
    response_model=SedeSalida,
    responses=_RESPUESTAS_DETALLE,
)
async def obtener_sede(
    contexto: ContextoLectura, sesion: Sesion, recurso_id: RecursoId
) -> SedeSalida:
    return SedeSalida.model_validate(catalogo_service.obtener(sesion, SEDES, recurso_id))


@router_sedes.post(
    "",
    response_model=SedeSalida,
    status_code=201,
    responses=_RESPUESTAS_ESCRITURA,
)
async def crear_sede(
    datos: SedeCrear,
    contexto: ContextoEscritura,
    sesion: Sesion,
    ip: Ip,
) -> SedeSalida:
    return SedeSalida.model_validate(
        catalogo_service.crear(
            sesion,
            SEDES,
            datos.model_dump(),
            actor_id=contexto.usuario.id,
            actor_correo=contexto.usuario.correo,
            ip=ip,
        )
    )


@router_sedes.put(
    "/{recurso_id}",
    response_model=SedeSalida,
    responses=_RESPUESTAS_ESCRITURA,
)
async def actualizar_sede(
    datos: SedeActualizar,
    contexto: ContextoEscritura,
    sesion: Sesion,
    recurso_id: RecursoId,
    ip: Ip,
) -> SedeSalida:
    return SedeSalida.model_validate(
        catalogo_service.actualizar(
            sesion,
            SEDES,
            recurso_id,
            datos.model_dump(),
            actor_id=contexto.usuario.id,
            actor_correo=contexto.usuario.correo,
            ip=ip,
        )
    )


# --- Areas -----------------------------------------------------------------


router_areas = APIRouter(prefix="/api/v1/areas", tags=["Areas"])


@router_areas.get("", response_model=Pagina[AreaSalida], responses=_RESPUESTAS_LECTURA)
async def listar_areas(
    contexto: ContextoLectura,
    sesion: Sesion,
    q: Q = None,
    activo: bool | None = None,
    sede_id: uuid.UUID | None = None,
    offset: Offset = 0,
    limit: Limit = 20,
) -> Pagina[AreaSalida]:
    items, total = catalogo_service.listar(
        sesion, AREAS, q=q, activo=activo, padre_id=sede_id, offset=offset, limit=limit
    )
    return _pagina(items, AreaSalida, total, offset, limit)


@router_areas.get(
    "/{recurso_id}",
    response_model=AreaSalida,
    responses=_RESPUESTAS_DETALLE,
)
async def obtener_area(
    contexto: ContextoLectura, sesion: Sesion, recurso_id: RecursoId
) -> AreaSalida:
    return AreaSalida.model_validate(catalogo_service.obtener(sesion, AREAS, recurso_id))


@router_areas.post(
    "",
    response_model=AreaSalida,
    status_code=201,
    responses=_RESPUESTAS_ESCRITURA,
)
async def crear_area(
    datos: AreaCrear,
    contexto: ContextoEscritura,
    sesion: Sesion,
    ip: Ip,
) -> AreaSalida:
    return AreaSalida.model_validate(
        catalogo_service.crear(
            sesion,
            AREAS,
            datos.model_dump(),
            actor_id=contexto.usuario.id,
            actor_correo=contexto.usuario.correo,
            ip=ip,
        )
    )


@router_areas.put(
    "/{recurso_id}",
    response_model=AreaSalida,
    responses=_RESPUESTAS_ESCRITURA,
)
async def actualizar_area(
    datos: AreaActualizar,
    contexto: ContextoEscritura,
    sesion: Sesion,
    recurso_id: RecursoId,
    ip: Ip,
) -> AreaSalida:
    return AreaSalida.model_validate(
        catalogo_service.actualizar(
            sesion,
            AREAS,
            recurso_id,
            datos.model_dump(),
            actor_id=contexto.usuario.id,
            actor_correo=contexto.usuario.correo,
            ip=ip,
        )
    )


# --- Ubicaciones -----------------------------------------------------------


router_ubicaciones = APIRouter(prefix="/api/v1/ubicaciones", tags=["Ubicaciones"])


@router_ubicaciones.get("", response_model=Pagina[UbicacionSalida], responses=_RESPUESTAS_LECTURA)
async def listar_ubicaciones(
    contexto: ContextoLectura,
    sesion: Sesion,
    q: Q = None,
    activo: bool | None = None,
    area_id: uuid.UUID | None = None,
    offset: Offset = 0,
    limit: Limit = 20,
) -> Pagina[UbicacionSalida]:
    items, total = catalogo_service.listar(
        sesion,
        UBICACIONES,
        q=q,
        activo=activo,
        padre_id=area_id,
        offset=offset,
        limit=limit,
    )
    return _pagina(items, UbicacionSalida, total, offset, limit)


@router_ubicaciones.get(
    "/{recurso_id}",
    response_model=UbicacionSalida,
    responses=_RESPUESTAS_DETALLE,
)
async def obtener_ubicacion(
    contexto: ContextoLectura, sesion: Sesion, recurso_id: RecursoId
) -> UbicacionSalida:
    return UbicacionSalida.model_validate(catalogo_service.obtener(sesion, UBICACIONES, recurso_id))


@router_ubicaciones.post(
    "",
    response_model=UbicacionSalida,
    status_code=201,
    responses=_RESPUESTAS_ESCRITURA,
)
async def crear_ubicacion(
    datos: UbicacionCrear,
    contexto: ContextoEscritura,
    sesion: Sesion,
    ip: Ip,
) -> UbicacionSalida:
    return UbicacionSalida.model_validate(
        catalogo_service.crear(
            sesion,
            UBICACIONES,
            datos.model_dump(),
            actor_id=contexto.usuario.id,
            actor_correo=contexto.usuario.correo,
            ip=ip,
        )
    )


@router_ubicaciones.put(
    "/{recurso_id}",
    response_model=UbicacionSalida,
    responses=_RESPUESTAS_ESCRITURA,
)
async def actualizar_ubicacion(
    datos: UbicacionActualizar,
    contexto: ContextoEscritura,
    sesion: Sesion,
    recurso_id: RecursoId,
    ip: Ip,
) -> UbicacionSalida:
    return UbicacionSalida.model_validate(
        catalogo_service.actualizar(
            sesion,
            UBICACIONES,
            recurso_id,
            datos.model_dump(),
            actor_id=contexto.usuario.id,
            actor_correo=contexto.usuario.correo,
            ip=ip,
        )
    )


# --- Empleados -------------------------------------------------------------


router_empleados = APIRouter(prefix="/api/v1/empleados", tags=["Empleados"])


@router_empleados.get("", response_model=Pagina[EmpleadoSalida], responses=_RESPUESTAS_LECTURA)
async def listar_empleados(
    contexto: ContextoLectura,
    sesion: Sesion,
    q: Q = None,
    activo: bool | None = None,
    ubicacion_id: uuid.UUID | None = None,
    offset: Offset = 0,
    limit: Limit = 20,
) -> Pagina[EmpleadoSalida]:
    items, total = catalogo_service.listar(
        sesion,
        EMPLEADOS,
        q=q,
        activo=activo,
        padre_id=ubicacion_id,
        offset=offset,
        limit=limit,
    )
    return _pagina(items, EmpleadoSalida, total, offset, limit)


@router_empleados.get(
    "/{recurso_id}",
    response_model=EmpleadoSalida,
    responses=_RESPUESTAS_DETALLE,
)
async def obtener_empleado(
    contexto: ContextoLectura, sesion: Sesion, recurso_id: RecursoId
) -> EmpleadoSalida:
    return EmpleadoSalida.model_validate(catalogo_service.obtener(sesion, EMPLEADOS, recurso_id))


@router_empleados.post(
    "",
    response_model=EmpleadoSalida,
    status_code=201,
    responses=_RESPUESTAS_ESCRITURA,
)
async def crear_empleado(
    datos: EmpleadoCrear,
    contexto: ContextoEscritura,
    sesion: Sesion,
    ip: Ip,
) -> EmpleadoSalida:
    return EmpleadoSalida.model_validate(
        catalogo_service.crear(
            sesion,
            EMPLEADOS,
            datos.model_dump(),
            actor_id=contexto.usuario.id,
            actor_correo=contexto.usuario.correo,
            ip=ip,
        )
    )


@router_empleados.put(
    "/{recurso_id}",
    response_model=EmpleadoSalida,
    responses=_RESPUESTAS_ESCRITURA,
)
async def actualizar_empleado(
    datos: EmpleadoActualizar,
    contexto: ContextoEscritura,
    sesion: Sesion,
    recurso_id: RecursoId,
    ip: Ip,
) -> EmpleadoSalida:
    """Cambiar ubicacion exige no tener asignaciones activas; los rechazos no mutan datos."""
    return EmpleadoSalida.model_validate(
        catalogo_service.actualizar(
            sesion,
            EMPLEADOS,
            recurso_id,
            datos.model_dump(),
            actor_id=contexto.usuario.id,
            actor_correo=contexto.usuario.correo,
            ip=ip,
        )
    )


# --- Categorias ------------------------------------------------------------


router_categorias = APIRouter(prefix="/api/v1/categorias", tags=["Categorias"])


@router_categorias.get("", response_model=Pagina[CategoriaSalida], responses=_RESPUESTAS_LECTURA)
async def listar_categorias(
    contexto: ContextoLectura,
    sesion: Sesion,
    q: Q = None,
    activo: bool | None = None,
    offset: Offset = 0,
    limit: Limit = 20,
) -> Pagina[CategoriaSalida]:
    items, total = catalogo_service.listar(
        sesion,
        CATEGORIAS,
        q=q,
        activo=activo,
        padre_id=None,
        offset=offset,
        limit=limit,
    )
    return _pagina(items, CategoriaSalida, total, offset, limit)


@router_categorias.get(
    "/{recurso_id}",
    response_model=CategoriaSalida,
    responses=_RESPUESTAS_DETALLE,
)
async def obtener_categoria(
    contexto: ContextoLectura, sesion: Sesion, recurso_id: RecursoId
) -> CategoriaSalida:
    return CategoriaSalida.model_validate(catalogo_service.obtener(sesion, CATEGORIAS, recurso_id))


@router_categorias.post(
    "",
    response_model=CategoriaSalida,
    status_code=201,
    responses=_RESPUESTAS_ESCRITURA,
)
async def crear_categoria(
    datos: CategoriaCrear,
    contexto: ContextoEscritura,
    sesion: Sesion,
    ip: Ip,
) -> CategoriaSalida:
    return CategoriaSalida.model_validate(
        catalogo_service.crear(
            sesion,
            CATEGORIAS,
            datos.model_dump(),
            actor_id=contexto.usuario.id,
            actor_correo=contexto.usuario.correo,
            ip=ip,
        )
    )


@router_categorias.put(
    "/{recurso_id}",
    response_model=CategoriaSalida,
    responses=_RESPUESTAS_ESCRITURA,
)
async def actualizar_categoria(
    datos: CategoriaActualizar,
    contexto: ContextoEscritura,
    sesion: Sesion,
    recurso_id: RecursoId,
    ip: Ip,
) -> CategoriaSalida:
    return CategoriaSalida.model_validate(
        catalogo_service.actualizar(
            sesion,
            CATEGORIAS,
            recurso_id,
            datos.model_dump(),
            actor_id=contexto.usuario.id,
            actor_correo=contexto.usuario.correo,
            ip=ip,
        )
    )


Routers = (
    router_sedes,
    router_areas,
    router_ubicaciones,
    router_empleados,
    router_categorias,
)

__all__ = ["Routers"]
