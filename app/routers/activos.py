"""Endpoints B2 de activos: listado, detalle, creacion y actualizacion.

Lectura permitida a los cuatro roles TI (inventario:ver); escritura solo a ``encargado``
(activos:crear, activos:editar). No existe DELETE ni baja ni cambio de estado.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.config.database import get_db
from app.core.deps import ContextoUsuario, ip_cliente, requerir_permiso
from app.schemas.activo import ActivoActualizar, ActivoCrear, ActivoSalida
from app.schemas.common import Pagina, problem_example
from app.services import activo_service

_LECTURA = requerir_permiso("inventario:ver")
_ESCRITURA_CREAR = requerir_permiso("activos:crear")
_ESCRITURA_EDITAR = requerir_permiso("activos:editar")

ContextoLectura = Annotated[ContextoUsuario, Depends(_LECTURA)]
ContextoCrear = Annotated[ContextoUsuario, Depends(_ESCRITURA_CREAR)]
ContextoEditar = Annotated[ContextoUsuario, Depends(_ESCRITURA_EDITAR)]
Sesion = Annotated[Session, Depends(get_db)]
Ip = Annotated[str | None, Depends(ip_cliente)]
Offset = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=100)]
CategoriaId = Annotated[uuid.UUID | None, Query(description="Filtrar por categoria (UUID)")]
Estado = Annotated[
    str | None,
    Query(
        description=(
            "Filtrar por estado (disponible, asignado, en mantenimiento, en traslado, de baja)"
        )
    ),
]
ActivoId = Annotated[uuid.UUID, Path(description="Identificador UUID del activo")]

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
        409, "conflicto", "Conflicto de estado", "Conflicto de integridad o validacion"
    ),
}


def _pagina(items, salida, total: int, offset: int, limit: int) -> Pagina:
    return Pagina(
        items=[salida.model_validate(item) for item in items],
        total=total,
        offset=offset,
        limit=limit,
    )


router = APIRouter(prefix="/api/v1/activos", tags=["Activos"])


@router.get("", response_model=Pagina[ActivoSalida], responses=_RESPUESTAS_LECTURA)
async def listar_activos(
    contexto: ContextoLectura,
    sesion: Sesion,
    categoria: CategoriaId = None,
    estado: Estado = None,
    offset: Offset = 0,
    limit: Limit = 20,
) -> Pagina[ActivoSalida]:
    """Lista activos con filtros opcionales por categoria y estado.

    La coleccion se pagina en memoria mientras el servicio no soporte paginacion
    en la consulta.
    """
    items = activo_service.listar(sesion, categoria_id=categoria, estado=estado)
    total = len(items)
    # Paginacion en memoria mientras el servicio no la soporte
    paginados = items[offset : offset + limit]
    return _pagina(paginados, ActivoSalida, total, offset, limit)


@router.get(
    "/{activo_id}",
    response_model=ActivoSalida,
    responses=_RESPUESTAS_DETALLE,
)
async def obtener_activo(
    contexto: ContextoLectura, sesion: Sesion, activo_id: ActivoId
) -> ActivoSalida:
    """Obtiene un activo por su identificador."""
    activo = activo_service.detalle(sesion, activo_id=activo_id)
    return ActivoSalida.model_validate(activo)


@router.post(
    "",
    response_model=ActivoSalida,
    status_code=201,
    responses=_RESPUESTAS_ESCRITURA,
)
async def crear_activo(
    datos: ActivoCrear,
    contexto: ContextoCrear,
    sesion: Sesion,
    ip: Ip,
) -> ActivoSalida:
    """Crea un nuevo activo. Requiere permiso activos:crear (solo encargado)."""
    activo = activo_service.crear(
        sesion=sesion,
        usuario_id=contexto.usuario.id,
        categoria_id=datos.categoria_id,
        ubicacion_id=datos.ubicacion_id,
        marca=datos.marca,
        modelo=datos.modelo,
        serial=datos.serial,
        codigo_externo=datos.codigo_externo,
        proveedor=datos.proveedor,
        numero_factura=datos.numero_factura,
        valor_compra=datos.valor_compra,
        fecha_adquisicion=datos.fecha_adquisicion,
        observaciones=datos.observaciones,
        atributos=datos.atributos,
        actor_correo=contexto.usuario.correo,
        ip=ip,
    )
    return ActivoSalida.model_validate(activo)


@router.put(
    "/{activo_id}",
    response_model=ActivoSalida,
    responses=_RESPUESTAS_ESCRITURA,
)
async def actualizar_activo(
    datos: ActivoActualizar,
    contexto: ContextoEditar,
    sesion: Sesion,
    activo_id: ActivoId,
    ip: Ip,
) -> ActivoSalida:
    """Actualiza un activo existente. Requiere permiso activos:editar (solo encargado)."""
    activo = activo_service.actualizar(
        sesion=sesion,
        usuario_id=contexto.usuario.id,
        activo_id=activo_id,
        marca=datos.marca,
        modelo=datos.modelo,
        serial=datos.serial,
        ubicacion_id=datos.ubicacion_id,
        codigo_externo=datos.codigo_externo,
        proveedor=datos.proveedor,
        numero_factura=datos.numero_factura,
        valor_compra=datos.valor_compra,
        fecha_adquisicion=datos.fecha_adquisicion,
        observaciones=datos.observaciones,
        atributos=datos.atributos,
        actor_correo=contexto.usuario.correo,
        ip=ip,
    )
    return ActivoSalida.model_validate(activo)


Routers = (router,)

__all__ = ["Routers"]
