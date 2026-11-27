"""Operaciones REST B3; permisos acumulables y sin edicion generica."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.config.database import get_db
from app.core.deps import ContextoUsuario, ip_cliente, requerir_permiso
from app.models.movimiento import Asignacion, Baja, Mantenimiento, Traslado
from app.routers.activos import _RESPUESTAS_DETALLE, _RESPUESTAS_ESCRITURA
from app.schemas.common import Pagina
from app.schemas.movimiento import (
    AsignacionCrear,
    AsignacionSalida,
    BajaCrear,
    BajaSalida,
    MantenimientoCerrar,
    MantenimientoCrear,
    MantenimientoSalida,
    MovimientoSalida,
    Observacion,
    TrasladoCrear,
    TrasladoSalida,
)
from app.services import movimiento_service

Sesion = Annotated[Session, Depends(get_db)]
Lectura = Annotated[ContextoUsuario, Depends(requerir_permiso("inventario:ver"))]
Operador = Annotated[ContextoUsuario, Depends(requerir_permiso("movimientos:registrar"))]
Autoriza = Annotated[ContextoUsuario, Depends(requerir_permiso("bajas:autorizar"))]
Ip = Annotated[str | None, Depends(ip_cliente)]
router = APIRouter(prefix="/api/v1", tags=["Movimientos"])


@router.get(
    "/activos/{activo_id}/movimientos",
    response_model=Pagina[MovimientoSalida],
    responses=_RESPUESTAS_DETALLE,
)
def historial(
    activo_id: UUID,
    contexto: Lectura,
    sesion: Sesion,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    """Historial persistente, mas reciente primero; solo lectura para los cuatro roles."""
    items, total = movimiento_service.consultar_historial(sesion, activo_id, offset, limit)
    return Pagina[MovimientoSalida](
        items=[MovimientoSalida.model_validate(item) for item in items],
        total=total,
        offset=offset,
        limit=limit,
    )


@router.post(
    "/activos/{activo_id}/asignaciones",
    response_model=AsignacionSalida,
    status_code=201,
    responses=_RESPUESTAS_ESCRITURA,
)
def asignar(activo_id: UUID, datos: AsignacionCrear, contexto: Operador, sesion: Sesion, ip: Ip):
    """Exige ubicacion confirmada coincidente con el empleado; no reubica implicitamente."""
    return movimiento_service.operar(
        sesion,
        activo_id=activo_id,
        operacion="asignacion",
        datos=datos,
        actor=contexto.usuario,
        ip=ip,
    )


@router.post(
    "/activos/{activo_id}/devoluciones",
    response_model=AsignacionSalida,
    status_code=201,
    responses=_RESPUESTAS_ESCRITURA,
)
def devolver(activo_id: UUID, datos: Observacion, contexto: Operador, sesion: Sesion, ip: Ip):
    return movimiento_service.operar(
        sesion,
        activo_id=activo_id,
        operacion="devolucion",
        datos=datos,
        actor=contexto.usuario,
        ip=ip,
    )


@router.post(
    "/activos/{activo_id}/traslados",
    response_model=TrasladoSalida,
    status_code=201,
    responses=_RESPUESTAS_ESCRITURA,
)
def trasladar(activo_id: UUID, datos: TrasladoCrear, contexto: Operador, sesion: Sesion, ip: Ip):
    """Solo desde disponible sin asignacion activa; conserva origen hasta confirmar recepcion."""
    return movimiento_service.operar(
        sesion,
        activo_id=activo_id,
        operacion="traslado",
        datos=datos,
        actor=contexto.usuario,
        ip=ip,
    )


@router.post(
    "/activos/{activo_id}/traslados/{referencia_id}/confirmacion",
    response_model=TrasladoSalida,
    status_code=200,
    responses=_RESPUESTAS_ESCRITURA,
)
def confirmar(
    activo_id: UUID,
    datos: Observacion,
    contexto: Operador,
    sesion: Sesion,
    ip: Ip,
    referencia_id: UUID,
):
    """Confirma recepcion en destino y deja disponible, sin crear asignaciones."""
    return movimiento_service.operar(
        sesion,
        activo_id=activo_id,
        operacion="confirmacion",
        datos=datos,
        actor=contexto.usuario,
        ip=ip,
        referencia_id=referencia_id,
    )


@router.post(
    "/activos/{activo_id}/mantenimientos",
    response_model=MantenimientoSalida,
    status_code=201,
    responses=_RESPUESTAS_ESCRITURA,
)
def mantener(
    activo_id: UUID, datos: MantenimientoCrear, contexto: Operador, sesion: Sesion, ip: Ip
):
    return movimiento_service.operar(
        sesion,
        activo_id=activo_id,
        operacion="mantenimiento",
        datos=datos,
        actor=contexto.usuario,
        ip=ip,
    )


@router.post(
    "/activos/{activo_id}/mantenimientos/{referencia_id}/cierre",
    response_model=MantenimientoSalida,
    status_code=200,
    responses=_RESPUESTAS_ESCRITURA,
)
def cerrar(
    activo_id: UUID,
    datos: MantenimientoCerrar,
    contexto: Operador,
    sesion: Sesion,
    ip: Ip,
    referencia_id: UUID,
):
    return movimiento_service.operar(
        sesion,
        activo_id=activo_id,
        operacion="cierre",
        datos=datos,
        actor=contexto.usuario,
        ip=ip,
        referencia_id=referencia_id,
    )


@router.post(
    "/activos/{activo_id}/bajas",
    response_model=BajaSalida,
    status_code=201,
    responses=_RESPUESTAS_ESCRITURA,
)
def dar_baja(activo_id: UUID, datos: BajaCrear, contexto: Autoriza, sesion: Sesion, ip: Ip):
    return movimiento_service.operar(
        sesion, activo_id=activo_id, operacion="baja", datos=datos, actor=contexto.usuario, ip=ip
    )


@router.get(
    "/asignaciones/{identificador}", response_model=AsignacionSalida, responses=_RESPUESTAS_DETALLE
)
def consultar_asignaciones(identificador: UUID, contexto: Lectura, sesion: Sesion):
    return movimiento_service.consultar(sesion, Asignacion, identificador)


@router.get(
    "/traslados/{identificador}", response_model=TrasladoSalida, responses=_RESPUESTAS_DETALLE
)
def consultar_traslados(identificador: UUID, contexto: Lectura, sesion: Sesion):
    return movimiento_service.consultar(sesion, Traslado, identificador)


@router.get(
    "/mantenimientos/{identificador}",
    response_model=MantenimientoSalida,
    responses=_RESPUESTAS_DETALLE,
)
def consultar_mantenimientos(identificador: UUID, contexto: Lectura, sesion: Sesion):
    return movimiento_service.consultar(sesion, Mantenimiento, identificador)


@router.get("/bajas/{identificador}", response_model=BajaSalida, responses=_RESPUESTAS_DETALLE)
def consultar_bajas(identificador: UUID, contexto: Lectura, sesion: Sesion):
    return movimiento_service.consultar(sesion, Baja, identificador)


Routers = (router,)
