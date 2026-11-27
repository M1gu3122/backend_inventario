"""Servicio de lógica de negocio para licencias y asignaciones.

Reglas contractuales (RN-150 a RN-152):
- Licencia: producto/proveedor, asientos, vigencia y costo.
- Asignación a empleados o activos sin superar asientos totales.
- Liberación solo explícita y auditada; devolver hardware no libera.
- Permitir varios asientos por titular (sumar a asignación existente).
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.exceptions.errors import Conflicto, NoEncontrado, ValidacionError
from app.models.licencia import Licencia
from app.repositories import licencia_repo


def listar(
    sesion: Session,
    *,
    vigencia_desde: date | None = None,
    vigencia_hasta: date | None = None,
    solo_vigentes: bool = False,
    offset: int = 0,
    limit: int = 20,
) -> tuple[list[Licencia], int]:
    """Lista licencias con filtros y paginación."""
    return licencia_repo.listar_licencias(
        sesion,
        vigencia_desde=vigencia_desde,
        vigencia_hasta=vigencia_hasta,
        solo_vigentes=solo_vigentes,
        offset=offset,
        limit=limit,
    )


def detalle(sesion: Session, *, licencia_id: uuid.UUID) -> Licencia:
    """Obtiene una licencia por ID."""
    licencia = licencia_repo.obtener_licencia(sesion, licencia_id)
    if licencia is None:
        raise NoEncontrado(f"Licencia {licencia_id} no encontrada")
    return licencia


def crear(
    sesion: Session,
    *,
    usuario_id: uuid.UUID,
    producto: str,
    proveedor: str,
    asientos_totales: int,
    vigencia_inicio: date,
    vigencia_fin: date,
    costo: Decimal,
    observaciones: str | None = None,
    actor_correo: str | None = None,
    ip: str | None = None,
) -> Licencia:
    """Crea una nueva licencia."""
    if vigencia_fin < vigencia_inicio:
        raise ValidacionError(
            errors=[
                {"field": "vigencia_fin", "message": "Debe ser posterior o igual a vigencia_inicio"}
            ]
        )

    try:
        licencia = licencia_repo.crear_licencia(
            sesion=sesion,
            producto=producto,
            proveedor=proveedor,
            asientos_totales=asientos_totales,
            vigencia_inicio=vigencia_inicio,
            vigencia_fin=vigencia_fin,
            costo=costo,
            observaciones=observaciones,
            creado_por=usuario_id,
            actor_correo=actor_correo,
            ip=ip,
        )
        sesion.commit()
    except IntegrityError as exc:
        sesion.rollback()
        raise Conflicto("No fue posible crear la licencia por un conflicto de integridad") from exc
    return licencia


def actualizar(
    sesion: Session,
    *,
    usuario_id: uuid.UUID,
    licencia_id: uuid.UUID,
    producto: str | None = None,
    proveedor: str | None = None,
    asientos_totales: int | None = None,
    vigencia_inicio: date | None = None,
    vigencia_fin: date | None = None,
    costo: Decimal | None = None,
    observaciones: str | None = None,
    actor_correo: str | None = None,
    ip: str | None = None,
) -> Licencia:
    """Actualiza una licencia existente."""
    if vigencia_inicio is not None and vigencia_fin is not None and vigencia_fin < vigencia_inicio:
        raise ValidacionError(
            errors=[
                {"field": "vigencia_fin", "message": "Debe ser posterior o igual a vigencia_inicio"}
            ]
        )

    try:
        licencia = licencia_repo.actualizar_licencia(
            sesion=sesion,
            licencia_id=licencia_id,
            producto=producto,
            proveedor=proveedor,
            asientos_totales=asientos_totales,
            vigencia_inicio=vigencia_inicio,
            vigencia_fin=vigencia_fin,
            costo=costo,
            observaciones=observaciones,
            actualizado_por=usuario_id,
            actor_correo=actor_correo,
            ip=ip,
        )
        sesion.commit()
    except IntegrityError as exc:
        sesion.rollback()
        raise Conflicto(
            "No fue posible actualizar la licencia por un conflicto de integridad"
        ) from exc
    return licencia


def listar_asignaciones(
    sesion: Session,
    *,
    licencia_id: uuid.UUID | None = None,
    titular_tipo: str | None = None,
    titular_id: uuid.UUID | None = None,
    solo_activas: bool = True,
    offset: int = 0,
    limit: int = 20,
) -> tuple[list, int]:
    """Lista asignaciones de licencias con filtros."""
    return licencia_repo.listar_asignaciones(
        sesion,
        licencia_id=licencia_id,
        titular_tipo=titular_tipo,
        titular_id=titular_id,
        solo_activas=solo_activas,
        offset=offset,
        limit=limit,
    )


def obtener_asignacion(sesion: Session, *, asignacion_id: uuid.UUID):
    """Obtiene una asignación por ID."""
    asignacion = licencia_repo.obtener_asignacion(sesion, asignacion_id)
    if asignacion is None:
        raise NoEncontrado(f"Asignación {asignacion_id} no encontrada")
    return asignacion


def asignar(
    sesion: Session,
    *,
    usuario_id: uuid.UUID,
    licencia_id: uuid.UUID,
    titular_tipo: str,
    titular_id: uuid.UUID,
    asientos: int,
    actor_correo: str | None = None,
    ip: str | None = None,
) -> Any:
    """Asigna asientos de una licencia a un empleado o activo."""
    if titular_tipo not in ("empleado", "activo"):
        raise ValidacionError(
            errors=[{"field": "titular_tipo", "message": "Debe ser 'empleado' o 'activo'"}]
        )
    if asientos < 1:
        raise ValidacionError(errors=[{"field": "asientos", "message": "Debe ser mayor a 0"}])

    try:
        asignacion = licencia_repo.asignar_licencia(
            sesion=sesion,
            licencia_id=licencia_id,
            titular_tipo=titular_tipo,
            titular_id=titular_id,
            asientos=asientos,
            asignado_por=usuario_id,
            actor_correo=actor_correo,
            ip=ip,
        )
        sesion.commit()
    except IntegrityError as exc:
        sesion.rollback()
        raise Conflicto(
            "No fue posible asignar la licencia por un conflicto de integridad"
        ) from exc
    return asignacion


def liberar(
    sesion: Session,
    *,
    usuario_id: uuid.UUID,
    asignacion_id: uuid.UUID,
    motivo: str,
    actor_correo: str | None = None,
    ip: str | None = None,
) -> Any:
    """Libera una asignación de licencia (explícita y auditada)."""
    if not motivo or not motivo.strip():
        raise ValidacionError(
            errors=[{"field": "motivo", "message": "El motivo de liberación es obligatorio"}]
        )

    try:
        asignacion = licencia_repo.liberar_licencia(
            sesion=sesion,
            asignacion_id=asignacion_id,
            liberada_por=usuario_id,
            motivo=motivo,
            actor_correo=actor_correo,
            ip=ip,
        )
        sesion.commit()
    except IntegrityError as exc:
        sesion.rollback()
        raise Conflicto(
            "No fue posible liberar la licencia por un conflicto de integridad"
        ) from exc
    return asignacion


def obtener_resumen_licencias(sesion: Session) -> list[dict[str, Any]]:
    """Obtiene resumen de licencias para dashboard/reportes."""
    return licencia_repo.obtener_resumen_licencias(sesion)


def obtener_licencias_por_vencer(sesion: Session, dias: int = 30) -> list[Licencia]:
    """Obtiene licencias que vencen en los próximos N días."""
    return licencia_repo.obtener_licencias_por_vencer(sesion, dias)
