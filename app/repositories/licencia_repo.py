"""Repository CRUD para licencias y asignaciones."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.exceptions.errors import Conflicto, NoEncontrado
from app.models.activo import Activo
from app.models.catalogo import Empleado
from app.models.licencia import Licencia, LicenciaAsignacion
from app.repositories.audit_repo import registrar as audit_registrar


def listar_licencias(
    sesion: Session,
    *,
    vigencia_desde: date | None = None,
    vigencia_hasta: date | None = None,
    solo_vigentes: bool = False,
    offset: int = 0,
    limit: int = 20,
) -> tuple[list[Licencia], int]:
    """Lista licencias con filtros opcionales y paginación."""
    stmt = select(Licencia)
    count_stmt = select(func.count()).select_from(Licencia)

    if vigencia_desde is not None:
        stmt = stmt.where(Licencia.vigencia_fin >= vigencia_desde)
        count_stmt = count_stmt.where(Licencia.vigencia_fin >= vigencia_desde)
    if vigencia_hasta is not None:
        stmt = stmt.where(Licencia.vigencia_inicio <= vigencia_hasta)
        count_stmt = count_stmt.where(Licencia.vigencia_inicio <= vigencia_hasta)
    if solo_vigentes:
        hoy = date.today()
        stmt = stmt.where(Licencia.vigencia_inicio <= hoy, Licencia.vigencia_fin >= hoy)
        count_stmt = count_stmt.where(Licencia.vigencia_inicio <= hoy, Licencia.vigencia_fin >= hoy)

    stmt = stmt.order_by(Licencia.vigencia_fin, Licencia.id).offset(offset).limit(limit)
    items = list(sesion.scalars(stmt).unique())
    total = sesion.scalar(count_stmt) or 0
    return items, total


def obtener_licencia(sesion: Session, licencia_id: uuid.UUID) -> Licencia | None:
    """Obtiene una licencia por su ID."""
    return sesion.get(Licencia, licencia_id)


def obtener_licencia_para_actualizar(sesion: Session, licencia_id: uuid.UUID) -> Licencia | None:
    """Obtiene una licencia por su ID bloqueando la fila para actualización."""
    from sqlalchemy import select

    stmt = (
        select(Licencia)
        .where(Licencia.id == licencia_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return sesion.scalars(stmt).one_or_none()


def crear_licencia(
    sesion: Session,
    *,
    producto: str,
    proveedor: str,
    asientos_totales: int,
    vigencia_inicio: date,
    vigencia_fin: date,
    costo: Decimal,
    observaciones: str | None,
    creado_por: uuid.UUID,
    actor_correo: str | None = None,
    ip: str | None = None,
) -> Licencia:
    """Crea una nueva licencia."""
    licencia = Licencia(
        id=uuid.uuid4(),
        producto=producto.strip(),
        proveedor=proveedor.strip(),
        asientos_totales=asientos_totales,
        vigencia_inicio=vigencia_inicio,
        vigencia_fin=vigencia_fin,
        costo=costo,
        observaciones=observaciones.strip() if observaciones else None,
        creado_por=creado_por,
    )
    sesion.add(licencia)

    audit_registrar(
        sesion=sesion,
        accion="licencia_creada",
        actor_id=creado_por,
        actor_correo=actor_correo,
        entidad_tipo="licencia",
        entidad_id=licencia.id,
        detalle={"producto": licencia.producto, "proveedor": licencia.proveedor},
        ip=ip,
    )

    sesion.flush()
    return licencia


def actualizar_licencia(
    sesion: Session,
    *,
    licencia_id: uuid.UUID,
    producto: str | None = None,
    proveedor: str | None = None,
    asientos_totales: int | None = None,
    vigencia_inicio: date | None = None,
    vigencia_fin: date | None = None,
    costo: Decimal | None = None,
    observaciones: str | None = None,
    actualizado_por: uuid.UUID | None = None,
    actor_correo: str | None = None,
    ip: str | None = None,
) -> Licencia:
    """Actualiza una licencia existente."""
    licencia = obtener_licencia_para_actualizar(sesion, licencia_id)
    if licencia is None:
        raise NoEncontrado(f"Licencia {licencia_id} no encontrada")

    cambios: dict[str, Any] = {}

    if producto is not None:
        nuevo = producto.strip()
        if nuevo != licencia.producto:
            cambios["producto"] = {"antes": licencia.producto, "despues": nuevo}
            licencia.producto = nuevo

    if proveedor is not None:
        nuevo = proveedor.strip()
        if nuevo != licencia.proveedor:
            cambios["proveedor"] = {"antes": licencia.proveedor, "despues": nuevo}
            licencia.proveedor = nuevo

    if asientos_totales is not None and asientos_totales != licencia.asientos_totales:
        # Validar que no haya más asientos asignados que el nuevo total
        asientos_usados = _contar_asientos_usados(sesion, licencia_id)
        if asientos_usados > asientos_totales:
            raise Conflicto(
                f"No se puede reducir asientos a {asientos_totales}: "
                f"hay {asientos_usados} asientos asignados"
            )
        cambios["asientos_totales"] = {
            "antes": licencia.asientos_totales,
            "despues": asientos_totales,
        }
        licencia.asientos_totales = asientos_totales

    if vigencia_inicio is not None and vigencia_inicio != licencia.vigencia_inicio:
        cambios["vigencia_inicio"] = {
            "antes": str(licencia.vigencia_inicio),
            "despues": str(vigencia_inicio),
        }
        licencia.vigencia_inicio = vigencia_inicio

    if vigencia_fin is not None and vigencia_fin != licencia.vigencia_fin:
        cambios["vigencia_fin"] = {
            "antes": str(licencia.vigencia_fin),
            "despues": str(vigencia_fin),
        }
        licencia.vigencia_fin = vigencia_fin

    if costo is not None and costo != licencia.costo:
        cambios["costo"] = {"antes": str(licencia.costo), "despues": str(costo)}
        licencia.costo = costo

    if observaciones is not None:
        nuevo = observaciones.strip() or None
        if nuevo != licencia.observaciones:
            cambios["observaciones"] = {"antes": licencia.observaciones, "despues": nuevo}
            licencia.observaciones = nuevo

    if actualizado_por is not None:
        licencia.actualizado_por = actualizado_por

    licencia.actualizado_en = utcnow()

    if cambios:
        audit_registrar(
            sesion=sesion,
            accion="licencia_actualizada",
            actor_id=actualizado_por,
            actor_correo=actor_correo,
            entidad_tipo="licencia",
            entidad_id=licencia.id,
            detalle=cambios,
            ip=ip,
        )

    sesion.flush()
    return licencia


def _contar_asientos_usados(sesion: Session, licencia_id: uuid.UUID) -> int:
    """Cuenta asientos asignados actualmente (no liberados)."""
    stmt = select(func.coalesce(func.sum(LicenciaAsignacion.asientos), 0)).where(
        LicenciaAsignacion.licencia_id == licencia_id,
        LicenciaAsignacion.liberada_en.is_(None),
    )
    return sesion.scalar(stmt) or 0


def _contar_asientos_para_titular(
    sesion: Session, licencia_id: uuid.UUID, titular_tipo: str, titular_id: uuid.UUID
) -> int:
    """Cuenta asientos ya asignados a un titular específico."""
    stmt = select(func.coalesce(func.sum(LicenciaAsignacion.asientos), 0)).where(
        LicenciaAsignacion.licencia_id == licencia_id,
        LicenciaAsignacion.titular_tipo == titular_tipo,
        LicenciaAsignacion.titular_id == titular_id,
        LicenciaAsignacion.liberada_en.is_(None),
    )
    return sesion.scalar(stmt) or 0


def listar_asignaciones(
    sesion: Session,
    *,
    licencia_id: uuid.UUID | None = None,
    titular_tipo: str | None = None,
    titular_id: uuid.UUID | None = None,
    solo_activas: bool = True,
    offset: int = 0,
    limit: int = 20,
) -> tuple[list[LicenciaAsignacion], int]:
    """Lista asignaciones de licencias con filtros."""
    stmt = select(LicenciaAsignacion)
    count_stmt = select(func.count()).select_from(LicenciaAsignacion)

    if licencia_id is not None:
        stmt = stmt.where(LicenciaAsignacion.licencia_id == licencia_id)
        count_stmt = count_stmt.where(LicenciaAsignacion.licencia_id == licencia_id)
    if titular_tipo is not None:
        stmt = stmt.where(LicenciaAsignacion.titular_tipo == titular_tipo)
        count_stmt = count_stmt.where(LicenciaAsignacion.titular_tipo == titular_tipo)
    if titular_id is not None:
        stmt = stmt.where(LicenciaAsignacion.titular_id == titular_id)
        count_stmt = count_stmt.where(LicenciaAsignacion.titular_id == titular_id)
    if solo_activas:
        stmt = stmt.where(LicenciaAsignacion.liberada_en.is_(None))
        count_stmt = count_stmt.where(LicenciaAsignacion.liberada_en.is_(None))

    stmt = (
        stmt.order_by(LicenciaAsignacion.asignada_en.desc(), LicenciaAsignacion.id)
        .offset(offset)
        .limit(limit)
    )
    items = list(sesion.scalars(stmt).unique())
    total = sesion.scalar(count_stmt) or 0
    return items, total


def obtener_asignacion(sesion: Session, asignacion_id: uuid.UUID) -> LicenciaAsignacion | None:
    """Obtiene una asignación por su ID."""
    return sesion.get(LicenciaAsignacion, asignacion_id)


def obtener_asignacion_activa_para_titular(
    sesion: Session, licencia_id: uuid.UUID, titular_tipo: str, titular_id: uuid.UUID
) -> LicenciaAsignacion | None:
    """Obtiene la asignación activa de un titular para una licencia."""
    stmt = select(LicenciaAsignacion).where(
        LicenciaAsignacion.licencia_id == licencia_id,
        LicenciaAsignacion.titular_tipo == titular_tipo,
        LicenciaAsignacion.titular_id == titular_id,
        LicenciaAsignacion.liberada_en.is_(None),
    )
    return sesion.scalars(stmt).one_or_none()


def asignar_licencia(
    sesion: Session,
    *,
    licencia_id: uuid.UUID,
    titular_tipo: str,
    titular_id: uuid.UUID,
    asientos: int,
    asignado_por: uuid.UUID,
    actor_correo: str | None = None,
    ip: str | None = None,
) -> LicenciaAsignacion:
    """Asigna asientos de una licencia a un empleado o activo."""
    licencia = obtener_licencia_para_actualizar(sesion, licencia_id)
    if licencia is None:
        raise NoEncontrado(f"Licencia {licencia_id} no encontrada")

    # Validar titular
    if titular_tipo == "empleado":
        titular = sesion.get(Empleado, titular_id)
        if titular is None:
            raise NoEncontrado(f"Empleado {titular_id} no encontrado")
        if not titular.activo:
            raise Conflicto("El empleado debe estar activo")
    elif titular_tipo == "activo":
        titular = sesion.get(Activo, titular_id)
        if titular is None:
            raise NoEncontrado(f"Activo {titular_id} no encontrado")
        if titular.estado == "de baja":
            raise Conflicto("No se puede asignar licencia a un activo de baja")
    else:
        raise ValueError(f"Tipo de titular no válido: {titular_tipo}")

    # Verificar disponibilidad de asientos
    asientos_usados = _contar_asientos_usados(sesion, licencia_id)

    if asientos_usados + asientos > licencia.asientos_totales:
        raise Conflicto(
            f"Asientos insuficientes: disponibles {licencia.asientos_totales - asientos_usados}, "
            f"solicitados {asientos}"
        )

    # Verificar si ya tiene asignación activa (permitir múltiples, solo sumar asientos)
    asignacion_existente = obtener_asignacion_activa_para_titular(
        sesion, licencia_id, titular_tipo, titular_id
    )

    ahora = utcnow()

    if asignacion_existente:
        # Sumar asientos a la asignación existente
        nueva_cantidad = asignacion_existente.asientos + asientos
        cambios = {"asientos": {"antes": asignacion_existente.asientos, "despues": nueva_cantidad}}
        asignacion_existente.asientos = nueva_cantidad
        asignacion = asignacion_existente
    else:
        # Crear nueva asignación
        asignacion = LicenciaAsignacion(
            id=uuid.uuid4(),
            licencia_id=licencia_id,
            titular_tipo=titular_tipo,
            titular_id=titular_id,
            asientos=asientos,
            asignado_por=asignado_por,
            asignada_en=ahora,
        )
        sesion.add(asignacion)
        cambios = {
            "titular_tipo": titular_tipo,
            "titular_id": str(titular_id),
            "asientos": asientos,
        }

    audit_registrar(
        sesion=sesion,
        accion="licencia_asignada",
        actor_id=asignado_por,
        actor_correo=actor_correo,
        entidad_tipo="licencia_asignacion",
        entidad_id=asignacion.id,
        detalle=cambios,
        ip=ip,
    )

    sesion.flush()
    return asignacion


def liberar_licencia(
    sesion: Session,
    *,
    asignacion_id: uuid.UUID,
    liberada_por: uuid.UUID,
    motivo: str,
    actor_correo: str | None = None,
    ip: str | None = None,
) -> LicenciaAsignacion:
    """Libera una asignación de licencia (explícita y auditada)."""
    asignacion = obtener_asignacion_para_actualizar(sesion, asignacion_id)
    if asignacion is None:
        raise NoEncontrado(f"Asignación {asignacion_id} no encontrada")

    if asignacion.liberada_en is not None:
        raise Conflicto("La asignación ya fue liberada")

    ahora = utcnow()
    asignacion.liberada_en = ahora
    asignacion.liberada_por = liberada_por
    asignacion.motivo_liberacion = motivo.strip()

    audit_registrar(
        sesion=sesion,
        accion="licencia_liberada",
        actor_id=liberada_por,
        actor_correo=actor_correo,
        entidad_tipo="licencia_asignacion",
        entidad_id=asignacion.id,
        detalle={
            "licencia_id": str(asignacion.licencia_id),
            "titular_tipo": asignacion.titular_tipo,
            "titular_id": str(asignacion.titular_id),
            "asientos_liberados": asignacion.asientos,
            "motivo": motivo.strip(),
        },
        ip=ip,
    )

    sesion.flush()
    return asignacion


def obtener_asignacion_para_actualizar(
    sesion: Session, asignacion_id: uuid.UUID
) -> LicenciaAsignacion | None:
    """Obtiene una asignación bloqueando la fila para actualización."""
    from sqlalchemy import select

    stmt = (
        select(LicenciaAsignacion)
        .where(LicenciaAsignacion.id == asignacion_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return sesion.scalars(stmt).one_or_none()


def obtener_resumen_licencias(sesion: Session) -> list[dict[str, Any]]:
    """Obtiene resumen de licencias para dashboard/reportes."""
    from datetime import date

    from sqlalchemy import case, func, select

    hoy = date.today()

    stmt = (
        select(
            Licencia.id,
            Licencia.producto,
            Licencia.proveedor,
            Licencia.asientos_totales,
            Licencia.vigencia_inicio,
            Licencia.vigencia_fin,
            Licencia.costo,
            func.coalesce(
                func.sum(
                    case(
                        (LicenciaAsignacion.liberada_en.is_(None), LicenciaAsignacion.asientos),
                        else_=0,
                    )
                ),
                0,
            ).label("asientos_usados"),
        )
        .outerjoin(
            LicenciaAsignacion,
            (LicenciaAsignacion.licencia_id == Licencia.id)
            & (LicenciaAsignacion.liberada_en.is_(None)),
        )
        .group_by(Licencia.id)
        .order_by(Licencia.vigencia_fin)
    )

    resultados = []
    for row in sesion.execute(stmt).all():
        asientos_usados = row.asientos_usados or 0
        asientos_disponibles = row.asientos_totales - asientos_usados
        dias_para_vencer = (row.vigencia_fin - hoy).days
        por_vencer = dias_para_vencer <= 30 and dias_para_vencer >= 0

        resultados.append(
            {
                "id": row.id,
                "producto": row.producto,
                "proveedor": row.proveedor,
                "asientos_totales": row.asientos_totales,
                "asientos_usados": asientos_usados,
                "asientos_disponibles": asientos_disponibles,
                "vigencia_inicio": row.vigencia_inicio,
                "vigencia_fin": row.vigencia_fin,
                "costo": row.costo,
                "dias_para_vencer": dias_para_vencer,
                "por_vencer": por_vencer,
            }
        )

    return resultados


def obtener_licencias_por_vencer(sesion: Session, dias: int = 30) -> list[Licencia]:
    """Obtiene licencias que vencen en los próximos N días."""
    from datetime import date, timedelta

    hoy = date.today()
    limite = hoy + timedelta(days=dias)
    stmt = (
        select(Licencia)
        .where(
            Licencia.vigencia_fin >= hoy,
            Licencia.vigencia_fin <= limite,
        )
        .order_by(Licencia.vigencia_fin)
    )
    return list(sesion.scalars(stmt).unique())
