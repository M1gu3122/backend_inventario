"""Casos de uso para registrar, consultar y actualizar garantías."""

from __future__ import annotations

import uuid
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.exceptions.errors import Conflicto
from app.models.garantia import Garantia
from app.repositories import garantia_repo


def listar(sesion: Session, **filtros):
    return garantia_repo.listar(sesion, **filtros)


def detalle(sesion: Session, garantia_id: uuid.UUID) -> Garantia:
    from app.exceptions.errors import NoEncontrado

    garantia = garantia_repo.obtener(sesion, garantia_id)
    if garantia is None:
        raise NoEncontrado(f"Garantía {garantia_id} no encontrada")
    return garantia


def crear(sesion: Session, *, datos: dict, usuario_id: uuid.UUID, actor: str, ip: str | None):
    try:
        garantia = garantia_repo.crear(
            sesion, datos=datos, usuario_id=usuario_id, actor=actor, ip=ip
        )
        sesion.commit()
        return garantia
    except IntegrityError as exc:
        sesion.rollback()
        raise Conflicto(
            "Activo o documento inexistente; no fue posible registrar la garantía"
        ) from exc


def actualizar(
    sesion: Session,
    *,
    garantia_id: uuid.UUID,
    datos: dict,
    usuario_id: uuid.UUID,
    actor: str,
    ip: str | None,
):
    try:
        garantia = garantia_repo.actualizar(
            sesion,
            garantia_id=garantia_id,
            datos=datos,
            usuario_id=usuario_id,
            actor=actor,
            ip=ip,
        )
        sesion.commit()
        return garantia
    except IntegrityError as exc:
        sesion.rollback()
        raise Conflicto(
            "No fue posible actualizar la garantía por un conflicto de integridad"
        ) from exc


def por_vencer(sesion: Session, dias: int = 30) -> list[Garantia]:
    hoy = date.today()
    return list(
        sesion.scalars(
            select(Garantia)
            .where(
                Garantia.vigencia_fin >= hoy, Garantia.vigencia_fin <= hoy + timedelta(days=dias)
            )
            .order_by(Garantia.vigencia_fin, Garantia.id)
        )
    )


def conteos_vencimiento(sesion: Session) -> dict[str, int]:
    hoy = date.today()
    limites = [hoy + timedelta(days=dias) for dias in (30, 60, 90)]
    resultado = []
    anterior = hoy - timedelta(days=1)
    for limite in limites:
        cantidad = (
            sesion.scalar(
                select(func.count())
                .select_from(Garantia)
                .where(
                    Garantia.vigencia_fin > anterior,
                    Garantia.vigencia_fin <= limite,
                )
            )
            or 0
        )
        resultado.append(cantidad)
        anterior = limite
    return dict(zip(("a_30_dias", "a_60_dias", "a_90_dias"), resultado, strict=True))
