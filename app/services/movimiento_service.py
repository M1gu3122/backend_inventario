"""Transiciones B3 atomicas, serializadas por SELECT FOR UPDATE del activo."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.exceptions.errors import Conflicto, NoEncontrado, ValidacionError
from app.models.catalogo import Empleado, Ubicacion
from app.models.movimiento import Asignacion, Baja, Mantenimiento, Movimiento, Traslado
from app.repositories import activo_repo, audit_repo, movimiento_repo


def _estado(activo, permitidos):
    if activo.estado not in permitidos:
        raise Conflicto(f"Operacion incompatible con estado {activo.estado}")


def _referencia(sesion, modelo, identificador):
    fila = sesion.scalar(select(modelo).where(modelo.id == identificador).with_for_update())
    if fila is None:
        raise NoEncontrado(f"{modelo.__name__} no encontrado")
    return fila


def consultar_historial(sesion: Session, activo_id: UUID, offset: int, limit: int):
    if activo_repo.obtener_por_id(sesion, activo_id) is None:
        raise NoEncontrado("Activo no encontrado")
    return movimiento_repo.historial(sesion, activo_id, offset, limit)


def consultar(sesion: Session, modelo, identificador: UUID):
    fila = sesion.get(modelo, identificador)
    if fila is None:
        raise NoEncontrado("Operacion no encontrada")
    return fila


def operar(
    sesion: Session,
    *,
    activo_id: UUID,
    operacion: str,
    datos,
    actor,
    ip=None,
    referencia_id: UUID | None = None,
):
    """Cada rechazo revierte la transaccion completa, incluidos historial y auditoria."""
    try:
        activo = activo_repo.obtener_por_id_para_actualizar(sesion, activo_id)
        if activo is None:
            raise NoEncontrado("Activo no encontrado")
        anterior = activo.estado
        ahora = utcnow()
        asignacion = movimiento_repo.asignacion_activa(sesion, activo_id)
        observacion = datos.motivo if operacion == "baja" else datos.observacion
        origen = destino = None

        if operacion == "asignacion":
            _estado(activo, {"disponible"})
            if asignacion:
                raise Conflicto("El activo ya tiene una asignacion activa")
            empleado = _referencia(sesion, Empleado, datos.empleado_id)
            if not empleado.activo:
                raise Conflicto("El empleado debe estar activo")
            if activo.ubicacion_id != empleado.ubicacion_id:
                raise Conflicto(
                    "El activo debe trasladarse y confirmarse en la ubicacion del empleado "
                    "antes de asignarlo"
                )
            registro = Asignacion(
                activo_id=activo.id,
                empleado_id=empleado.id,
                ubicacion_id=empleado.ubicacion_id,
                asignado_por=actor.id,
                asignada_en=ahora,
                observaciones=observacion,
            )
            activo.estado = "asignado"
        elif operacion == "devolucion":
            _estado(activo, {"asignado"})
            if asignacion is None:
                raise Conflicto("No existe asignacion activa")
            registro = asignacion
            registro.devuelta_en = ahora
            registro.devuelto_por = actor.id
            activo.estado = "disponible"
        elif operacion == "traslado":
            _estado(activo, {"disponible"})
            if asignacion:
                raise Conflicto("Debe devolver el activo antes de trasladarlo")
            ubicacion = _referencia(sesion, Ubicacion, datos.ubicacion_destino_id)
            if not ubicacion.activa:
                raise Conflicto("La ubicacion destino debe estar activa")
            if ubicacion.id == activo.ubicacion_id:
                raise Conflicto("Origen y destino deben ser distintos")
            origen, destino = activo.ubicacion_id, ubicacion.id
            registro = Traslado(
                activo_id=activo.id,
                ubicacion_origen_id=origen,
                ubicacion_destino_id=destino,
                estado="abierto",
                estado_activo_previo=activo.estado,
                solicitado_por=actor.id,
                solicitado_en=ahora,
                observacion=observacion,
            )
            activo.estado = "en traslado"
        elif operacion == "confirmacion":
            _estado(activo, {"en traslado"})
            registro = _referencia(sesion, Traslado, referencia_id)
            if registro.activo_id != activo.id:
                raise NoEncontrado("Traslado no encontrado para el activo")
            if registro.estado != "abierto":
                raise Conflicto("Traslado ya confirmado")
            if asignacion or registro.estado_activo_previo != "disponible":
                raise Conflicto("Solo puede confirmarse el traslado de un activo sin asignacion")
            destino_fila = _referencia(sesion, Ubicacion, registro.ubicacion_destino_id)
            if not destino_fila.activa:
                raise Conflicto("La ubicacion destino debe estar activa")
            registro.estado = "confirmado"
            registro.confirmado_por, registro.confirmado_en = actor.id, ahora
            origen, destino = registro.ubicacion_origen_id, registro.ubicacion_destino_id
            activo.ubicacion_id = destino
            activo.estado = "disponible"
        elif operacion == "mantenimiento":
            _estado(activo, {"disponible", "asignado"})
            registro = Mantenimiento(
                **datos.model_dump(exclude={"observacion"}),
                activo_id=activo.id,
                estado="abierto",
                estado_activo_previo=activo.estado,
                creado_por=actor.id,
                creado_en=ahora,
                actualizado_en=ahora,
            )
            activo.estado = "en mantenimiento"
        elif operacion == "cierre":
            _estado(activo, {"en mantenimiento"})
            registro = _referencia(sesion, Mantenimiento, referencia_id)
            if registro.activo_id != activo.id:
                raise NoEncontrado("Mantenimiento no encontrado para el activo")
            if registro.estado != "abierto":
                raise Conflicto("Mantenimiento ya cerrado")
            if datos.fecha_cierre < registro.fecha_inicio:
                raise ValidacionError(
                    errors=[
                        {"field": "fecha_cierre", "message": "Debe ser posterior o igual al inicio"}
                    ]
                )
            registro.estado, registro.fecha_cierre = "cerrado", datos.fecha_cierre
            registro.cerrado_por, registro.actualizado_en = actor.id, ahora
            activo.estado = registro.estado_activo_previo
        elif operacion == "baja":
            _estado(activo, {"disponible"})
            if asignacion:
                raise Conflicto("El activo tiene una asignacion activa")
            registro = Baja(
                activo_id=activo.id,
                motivo=datos.motivo,
                fecha_baja=datos.fecha_baja,
                autorizada_por=actor.id,
                registrada_en=ahora,
            )
            activo.estado = "de baja"
        else:
            raise ValueError("Operacion desconocida")

        sesion.add(registro)
        sesion.flush()
        tipo = {"confirmacion": "traslado", "cierre": "mantenimiento"}.get(operacion, operacion)
        referencia = "asignacion" if tipo == "devolucion" else tipo
        movimiento = Movimiento(
            activo_id=activo.id,
            tipo=tipo,
            estado_anterior=anterior,
            estado_nuevo=activo.estado,
            ocurrido_en=ahora,
            actor_id=actor.id,
            observacion=observacion,
            ubicacion_origen_id=origen,
            ubicacion_destino_id=destino,
            **{f"{referencia}_id": registro.id},
        )
        sesion.add(movimiento)
        activo.actualizado_por, activo.actualizado_en = actor.id, ahora
        sesion.flush()
        audit_repo.registrar(
            sesion,
            accion=f"movimiento_{operacion}",
            actor_id=actor.id,
            actor_correo=actor.correo,
            entidad_tipo="activo",
            entidad_id=activo.id,
            ip=ip,
            detalle={
                "movimiento_id": str(movimiento.id),
                "referencia_id": str(registro.id),
                "estado_anterior": anterior,
                "estado_nuevo": activo.estado,
                "observacion": observacion,
            },
        )
        sesion.commit()
        return registro
    except IntegrityError as exc:
        sesion.rollback()
        raise Conflicto("Conflicto de integridad al registrar el movimiento") from exc
    except Exception:
        sesion.rollback()
        raise
