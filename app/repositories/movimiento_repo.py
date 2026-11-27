"""Consultas B3; las escrituras se confirman juntas desde el servicio."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.movimiento import Asignacion, Movimiento


def asignacion_activa(sesion: Session, activo_id: UUID) -> Asignacion | None:
    return sesion.scalar(
        select(Asignacion).where(
            Asignacion.activo_id == activo_id, Asignacion.devuelta_en.is_(None)
        )
    )


def historial(sesion: Session, activo_id: UUID, offset: int, limit: int):
    filtro = Movimiento.activo_id == activo_id
    total = sesion.scalar(select(func.count()).select_from(Movimiento).where(filtro))
    items = list(
        sesion.scalars(
            select(Movimiento)
            .where(filtro)
            .order_by(Movimiento.ocurrido_en.desc(), Movimiento.id.desc())
            .offset(offset)
            .limit(limit)
        )
    )
    return items, total
