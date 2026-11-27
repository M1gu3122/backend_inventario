"""Repository CRUD para activos (etapa B2)."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.exceptions.errors import Conflicto
from app.models.activo import Activo, ContadorActivo
from app.models.catalogo import Categoria
from app.repositories.audit_repo import registrar as audit_registrar


def listar_activos(
    sesion: Session,
    *,
    categoria_id: uuid.UUID | None = None,
    estado: str | None = None,
) -> list[Activo]:
    """Lista activos, con filtros opcionales por categoria y/o estado."""
    stmt = select(Activo)
    if categoria_id is not None:
        stmt = stmt.where(Activo.categoria_id == categoria_id)
    if estado is not None:
        stmt = stmt.where(Activo.estado == estado)
    stmt = stmt.order_by(Activo.codigo_interno)
    return list(sesion.scalars(stmt).unique())


def obtener_por_id(sesion: Session, activo_id: uuid.UUID) -> Activo | None:
    """Obtiene un activo por su ID."""
    return sesion.get(Activo, activo_id)


def obtener_por_id_para_actualizar(sesion: Session, activo_id: uuid.UUID) -> Activo | None:
    """Obtiene un activo por su ID bloqueando la fila para actualizacion."""
    stmt = (
        select(Activo)
        .where(Activo.id == activo_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return sesion.scalars(stmt).one_or_none()


def crear_activo(
    sesion: Session,
    *,
    categoria_id: uuid.UUID,
    ubicacion_id: uuid.UUID,
    marca: str,
    modelo: str,
    serial: str,
    codigo_externo: str | None = None,
    proveedor: str | None = None,
    numero_factura: str | None = None,
    valor_compra: Decimal | None = None,
    fecha_adquisicion: date | None = None,
    observaciones: str | None = None,
    creado_por: uuid.UUID,
    actor_correo: str | None = None,
    ip: str | None = None,
    atributos: dict[str, Any] | None = None,
) -> Activo:
    """Crea un nuevo activo serializando el codigo por categoria con bloqueo de concurrencia.

    El codigo_interno se genera automaticamente: TI-<categoria_codigo>-00001
    (se obtiene del contador de la categoria).
    Concurrencia segura: SELECT FOR UPDATE sobre ContadorActivo (y Categoria).
    Limite: consecutivo maximo 99999. Sin fallback GEN.
    Preserva la IntegrityError original sin envolver y es seguro ante rollback.
    """
    cat = sesion.execute(
        select(Categoria).where(Categoria.id == categoria_id).with_for_update()
    ).scalar_one_or_none()
    if cat is None:
        raise ValueError(f"Categoria {categoria_id} no existe")
    cat_codigo = cat.codigo

    # Bloqueo con with_for_update() sobre el contador para serializacion estricta
    contador = sesion.execute(
        select(ContadorActivo).where(ContadorActivo.categoria_id == categoria_id).with_for_update()
    ).scalar_one_or_none()

    if contador is None:
        contador = ContadorActivo(categoria_id=categoria_id, ultimo_consecutivo=0)
        sesion.add(contador)
        sesion.flush()
        # Re-adquirir con bloqueo si se acaba de insertar
        contador = sesion.execute(
            select(ContadorActivo)
            .where(ContadorActivo.categoria_id == categoria_id)
            .with_for_update()
        ).scalar_one()

    nuevo_consecutivo = (contador.ultimo_consecutivo or 0) + 1
    if nuevo_consecutivo > 99999:
        raise Conflicto(f"Consecutivo maximo (99999) alcanzado para categoria {cat_codigo}")

    contador.ultimo_consecutivo = nuevo_consecutivo
    codigo_interno = f"TI-{cat_codigo}-{nuevo_consecutivo:05d}"

    serial_normalizado = serial.upper().strip()

    activo = Activo(
        id=uuid.uuid4(),
        codigo_interno=codigo_interno,
        serial=serial_normalizado,
        categoria_id=categoria_id,
        ubicacion_id=ubicacion_id,
        marca=marca.strip(),
        modelo=modelo.strip(),
        estado="disponible",
        atributos=atributos or {},
        codigo_externo=codigo_externo.strip() if codigo_externo else None,
        proveedor=proveedor.strip() if proveedor else None,
        numero_factura=numero_factura.strip() if numero_factura else None,
        valor_compra=valor_compra,
        fecha_adquisicion=fecha_adquisicion,
        observaciones=observaciones.strip() if observaciones else None,
        creado_por=creado_por,
        actualizado_por=None,
    )

    sesion.add(activo)

    audit_registrar(
        sesion=sesion,
        accion="activo_creado",
        actor_id=creado_por,
        actor_correo=actor_correo,
        entidad_tipo="activo",
        entidad_id=activo.id,
        detalle={"codigo_interno": codigo_interno, "serial": serial_normalizado},
        ip=ip,
    )

    sesion.flush()
    return activo


def actualizar_activo(
    sesion: Session,
    *,
    activo_id: uuid.UUID,
    marca: str | None = None,
    modelo: str | None = None,
    serial: str | None = None,
    ubicacion_id: uuid.UUID | None = None,
    codigo_externo: str | None = None,
    proveedor: str | None = None,
    numero_factura: str | None = None,
    valor_compra: Decimal | None = None,
    fecha_adquisicion: date | None = None,
    observaciones: str | None = None,
    actualizado_por: uuid.UUID | None = None,
    actor_correo: str | None = None,
    ip: str | None = None,
    atributos: dict[str, Any] | None = None,
) -> Activo:
    """Actualiza un activo. Solo campos mutables; codigo_interno y categoria_id son inmutables."""
    activo = obtener_por_id_para_actualizar(sesion, activo_id)
    if activo is None:
        raise ValueError(f"Activo {activo_id} no encontrado")

    cambios: dict[str, Any] = {}

    if serial is not None:
        nuevo_serial = serial.upper().strip()
        if nuevo_serial != activo.serial:
            cambios["serial"] = {"antes": activo.serial, "despues": nuevo_serial}
            activo.serial = nuevo_serial

    if marca is not None:
        nueva_marca = marca.strip()
        if nueva_marca != activo.marca:
            cambios["marca"] = {"antes": activo.marca, "despues": nueva_marca}
            activo.marca = nueva_marca

    if modelo is not None:
        nuevo_modelo = modelo.strip()
        if nuevo_modelo != activo.modelo:
            cambios["modelo"] = {"antes": activo.modelo, "despues": nuevo_modelo}
            activo.modelo = nuevo_modelo

    if ubicacion_id is not None and ubicacion_id != activo.ubicacion_id:
        if activo.estado != "disponible":
            raise Conflicto("El cambio de ubicacion requiere un traslado del activo")
        cambios["ubicacion_id"] = {
            "antes": str(activo.ubicacion_id),
            "despues": str(ubicacion_id),
        }
        activo.ubicacion_id = ubicacion_id

    if codigo_externo is not None:
        nuevo_ext = codigo_externo.strip() or None
        if nuevo_ext != activo.codigo_externo:
            cambios["codigo_externo"] = {"antes": activo.codigo_externo, "despues": nuevo_ext}
            activo.codigo_externo = nuevo_ext

    if proveedor is not None:
        nuevo_prov = proveedor.strip() or None
        if nuevo_prov != activo.proveedor:
            cambios["proveedor"] = {"antes": activo.proveedor, "despues": nuevo_prov}
            activo.proveedor = nuevo_prov

    if numero_factura is not None:
        nueva_factura = numero_factura.strip() or None
        if nueva_factura != activo.numero_factura:
            cambios["numero_factura"] = {"antes": activo.numero_factura, "despues": nueva_factura}
            activo.numero_factura = nueva_factura

    if valor_compra is not None and valor_compra != activo.valor_compra:
        cambios["valor_compra"] = {"antes": str(activo.valor_compra), "despues": str(valor_compra)}
        activo.valor_compra = valor_compra

    if fecha_adquisicion is not None and fecha_adquisicion != activo.fecha_adquisicion:
        cambios["fecha_adquisicion"] = {
            "antes": str(activo.fecha_adquisicion),
            "despues": str(fecha_adquisicion),
        }
        activo.fecha_adquisicion = fecha_adquisicion

    if observaciones is not None:
        nueva_obs = observaciones.strip() or None
        if nueva_obs != activo.observaciones:
            cambios["observaciones"] = {"antes": activo.observaciones, "despues": nueva_obs}
            activo.observaciones = nueva_obs

    if atributos is not None and atributos != activo.atributos:
        cambios["atributos"] = {"antes": activo.atributos, "despues": atributos}
        activo.atributos = atributos

    if actualizado_por is not None:
        activo.actualizado_por = actualizado_por

    activo.actualizado_en = utcnow()
    audit_registrar(
        sesion=sesion,
        accion="activo_actualizado",
        actor_id=actualizado_por,
        actor_correo=actor_correo,
        entidad_tipo="activo",
        entidad_id=activo.id,
        detalle=cambios or {"codigo_interno": activo.codigo_interno},
        ip=ip,
    )

    sesion.flush()
    return activo
