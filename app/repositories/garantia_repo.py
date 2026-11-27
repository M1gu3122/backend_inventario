"""Consultas y persistencia de garantías."""

from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.exceptions.errors import NoEncontrado
from app.models.garantia import Garantia
from app.repositories.audit_repo import registrar as audit_registrar


def listar(
    sesion: Session,
    *,
    activo_id: uuid.UUID | None = None,
    vigencia_desde: date | None = None,
    vigencia_hasta: date | None = None,
    offset: int = 0,
    limit: int = 20,
) -> tuple[list[Garantia], int]:
    stmt = select(Garantia)
    count = select(func.count()).select_from(Garantia)
    if activo_id:
        stmt, count = (
            stmt.where(Garantia.activo_id == activo_id),
            count.where(Garantia.activo_id == activo_id),
        )
    if vigencia_desde:
        stmt, count = (
            stmt.where(Garantia.vigencia_fin >= vigencia_desde),
            count.where(Garantia.vigencia_fin >= vigencia_desde),
        )
    if vigencia_hasta:
        stmt, count = (
            stmt.where(Garantia.vigencia_inicio <= vigencia_hasta),
            count.where(Garantia.vigencia_inicio <= vigencia_hasta),
        )
    items = list(
        sesion.scalars(
            stmt.order_by(Garantia.vigencia_fin, Garantia.id).offset(offset).limit(limit)
        )
    )
    return items, sesion.scalar(count) or 0


def obtener(sesion: Session, garantia_id: uuid.UUID) -> Garantia | None:
    return sesion.get(Garantia, garantia_id)


def crear(
    sesion: Session, *, datos: dict, usuario_id: uuid.UUID, actor: str, ip: str | None
) -> Garantia:
    garantia = Garantia(id=uuid.uuid4(), **datos, creado_por=usuario_id)
    sesion.add(garantia)
    sesion.flush()
    audit_registrar(
        sesion=sesion,
        accion="garantia_creada",
        actor_id=usuario_id,
        actor_correo=actor,
        entidad_tipo="garantia",
        entidad_id=garantia.id,
        detalle={"activo_id": str(garantia.activo_id), "proveedor": garantia.proveedor},
        ip=ip,
    )
    return garantia


def actualizar(
    sesion: Session,
    *,
    garantia_id: uuid.UUID,
    datos: dict,
    usuario_id: uuid.UUID,
    actor: str,
    ip: str | None,
) -> Garantia:
    garantia = sesion.scalar(select(Garantia).where(Garantia.id == garantia_id).with_for_update())
    if garantia is None:
        raise NoEncontrado(f"Garantía {garantia_id} no encontrada")
    cambios = {}
    for campo, valor in datos.items():
        antes = getattr(garantia, campo)
        if antes != valor:
            cambios[campo] = {
                "antes": str(antes) if antes is not None else None,
                "despues": str(valor) if valor is not None else None,
            }
            setattr(garantia, campo, valor)
    if cambios:
        garantia.actualizado_por = usuario_id
        garantia.actualizado_en = utcnow()
        sesion.flush()
        audit_registrar(
            sesion=sesion,
            accion="garantia_actualizada",
            actor_id=usuario_id,
            actor_correo=actor,
            entidad_tipo="garantia",
            entidad_id=garantia.id,
            detalle=cambios,
            ip=ip,
        )
    return garantia
