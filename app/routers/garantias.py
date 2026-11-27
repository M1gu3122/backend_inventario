"""Consulta y administración de garantías de activos."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.config.database import get_db
from app.core.deps import ContextoUsuario, ip_cliente, requerir_permiso
from app.schemas.common import Pagina, problem_example
from app.schemas.garantia import GarantiaActualizar, GarantiaCrear, GarantiaSalida
from app.services import garantia_service

ContextoLectura = Annotated[ContextoUsuario, Depends(requerir_permiso("inventario:ver"))]
ContextoEscritura = Annotated[ContextoUsuario, Depends(requerir_permiso("garantias:gestionar"))]
Sesion = Annotated[Session, Depends(get_db)]
Ip = Annotated[str | None, Depends(ip_cliente)]
Offset = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=100)]
GarantiaId = Annotated[uuid.UUID, Path(description="Identificador UUID de la garantía")]
RESPUESTAS = {
    401: problem_example(401, "sesion_invalida", "Sesión inválida", "Falta el token de acceso"),
    403: problem_example(403, "permiso_denegado", "Permiso denegado", "Permiso insuficiente"),
    404: problem_example(404, "no_encontrado", "No encontrado", "La garantía no existe"),
    422: problem_example(422, "validacion", "Solicitud inválida", "Los datos no son válidos"),
    409: problem_example(409, "conflicto", "Conflicto", "Conflicto de integridad"),
}
router = APIRouter(prefix="/api/v1/garantias", tags=["Garantías"])


@router.get("", response_model=Pagina[GarantiaSalida], responses=RESPUESTAS)
async def listar_garantias(
    contexto: ContextoLectura,
    sesion: Sesion,
    activo_id: Annotated[uuid.UUID | None, Query()] = None,
    vigencia_desde: date | None = None,
    vigencia_hasta: date | None = None,
    offset: Offset = 0,
    limit: Limit = 20,
) -> Pagina[GarantiaSalida]:
    items, total = garantia_service.listar(
        sesion,
        activo_id=activo_id,
        vigencia_desde=vigencia_desde,
        vigencia_hasta=vigencia_hasta,
        offset=offset,
        limit=limit,
    )
    return Pagina(
        items=[GarantiaSalida.model_validate(item) for item in items],
        total=total,
        offset=offset,
        limit=limit,
    )


@router.get("/por-vencer", response_model=list[GarantiaSalida], responses=RESPUESTAS)
async def garantias_por_vencer(
    contexto: ContextoLectura,
    sesion: Sesion,
    dias: Annotated[int, Query(ge=1, le=365)] = 30,
) -> list[GarantiaSalida]:
    return [
        GarantiaSalida.model_validate(item) for item in garantia_service.por_vencer(sesion, dias)
    ]


@router.get("/{garantia_id}", response_model=GarantiaSalida, responses=RESPUESTAS)
async def obtener_garantia(contexto: ContextoLectura, sesion: Sesion, garantia_id: GarantiaId):
    return GarantiaSalida.model_validate(garantia_service.detalle(sesion, garantia_id))


@router.post("", response_model=GarantiaSalida, status_code=201, responses=RESPUESTAS)
async def crear_garantia(datos: GarantiaCrear, contexto: ContextoEscritura, sesion: Sesion, ip: Ip):
    garantia = garantia_service.crear(
        sesion,
        datos=datos.model_dump(),
        usuario_id=contexto.usuario.id,
        actor=contexto.usuario.correo,
        ip=ip,
    )
    return GarantiaSalida.model_validate(garantia)


@router.put("/{garantia_id}", response_model=GarantiaSalida, responses=RESPUESTAS)
async def actualizar_garantia(
    datos: GarantiaActualizar,
    contexto: ContextoEscritura,
    sesion: Sesion,
    garantia_id: GarantiaId,
    ip: Ip,
):
    garantia = garantia_service.actualizar(
        sesion,
        garantia_id=garantia_id,
        datos=datos.model_dump(),
        usuario_id=contexto.usuario.id,
        actor=contexto.usuario.correo,
        ip=ip,
    )
    return GarantiaSalida.model_validate(garantia)
