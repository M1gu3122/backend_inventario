"""Persistencia del ciclo de vida B3; sin borrado de historia."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def _longitudes(**campos: int) -> tuple[CheckConstraint, ...]:
    return tuple(
        CheckConstraint(f"char_length({campo}) <= {limite}", name=f"{campo}_longitud")
        for campo, limite in campos.items()
    )


class Asignacion(Base):
    __tablename__ = "asignaciones"
    __table_args__ = (
        *_longitudes(observaciones=4000),
        UniqueConstraint("id", "activo_id"),
        Index(
            "ux_asignacion_activa",
            "activo_id",
            unique=True,
            postgresql_where=text("devuelta_en IS NULL"),
        ),
        CheckConstraint("devuelta_en IS NULL OR devuelta_en >= asignada_en", name="fechas"),
        CheckConstraint("(devuelta_en IS NULL) = (devuelto_por IS NULL)", name="devolucion"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, default=uuid.uuid4)
    activo_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("activos.id", ondelete="RESTRICT"))
    empleado_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("empleados.id", ondelete="RESTRICT"))
    ubicacion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ubicaciones.id", ondelete="RESTRICT")
    )
    asignado_por: Mapped[uuid.UUID] = mapped_column(ForeignKey("usuarios.id", ondelete="RESTRICT"))
    asignada_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    devuelta_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    devuelto_por: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("usuarios.id", ondelete="RESTRICT")
    )
    observaciones: Mapped[str] = mapped_column(Text)


class Traslado(Base):
    __tablename__ = "traslados"
    __table_args__ = (
        *_longitudes(observacion=4000),
        UniqueConstraint("id", "activo_id"),
        Index(
            "ux_traslado_abierto",
            "activo_id",
            unique=True,
            postgresql_where=text("estado = 'abierto'"),
        ),
        CheckConstraint("estado IN ('abierto','confirmado')", name="estado"),
        CheckConstraint("estado_activo_previo = 'disponible'", name="previo"),
        CheckConstraint("ubicacion_origen_id <> ubicacion_destino_id", name="destino"),
        CheckConstraint(
            "(estado = 'confirmado') = (confirmado_en IS NOT NULL)", name="confirmacion"
        ),
        CheckConstraint("(confirmado_en IS NULL) = (confirmado_por IS NULL)", name="actor"),
        CheckConstraint("confirmado_en IS NULL OR confirmado_en >= solicitado_en", name="fechas"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, default=uuid.uuid4)
    activo_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("activos.id", ondelete="RESTRICT"))
    ubicacion_origen_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ubicaciones.id", ondelete="RESTRICT")
    )
    ubicacion_destino_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ubicaciones.id", ondelete="RESTRICT")
    )
    estado: Mapped[str] = mapped_column(Text, default="abierto")
    estado_activo_previo: Mapped[str] = mapped_column(Text)
    solicitado_por: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("usuarios.id", ondelete="RESTRICT")
    )
    solicitado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    confirmado_por: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("usuarios.id", ondelete="RESTRICT")
    )
    confirmado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    observacion: Mapped[str] = mapped_column(Text)


class Mantenimiento(Base):
    __tablename__ = "mantenimientos"
    __table_args__ = (
        *_longitudes(descripcion=4000, referencia_documental=4000, proveedor=255, tecnico=255),
        UniqueConstraint("id", "activo_id"),
        Index(
            "ux_mantenimiento_abierto",
            "activo_id",
            unique=True,
            postgresql_where=text("estado = 'abierto'"),
        ),
        CheckConstraint("tipo IN ('preventivo','correctivo')", name="tipo"),
        CheckConstraint("estado IN ('abierto','cerrado')", name="estado"),
        CheckConstraint("estado_activo_previo IN ('disponible','asignado')", name="previo"),
        CheckConstraint("(estado = 'cerrado') = (fecha_cierre IS NOT NULL)", name="cierre"),
        CheckConstraint("(fecha_cierre IS NULL) = (cerrado_por IS NULL)", name="actor"),
        CheckConstraint("fecha_cierre IS NULL OR fecha_cierre >= fecha_inicio", name="fechas"),
        CheckConstraint("costo >= 0", name="costo"),
        CheckConstraint(
            "coalesce(btrim(proveedor), '') <> '' OR coalesce(btrim(tecnico), '') <> ''",
            name="responsable",
        ),
        CheckConstraint("btrim(descripcion) <> ''", name="descripcion"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, default=uuid.uuid4)
    activo_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("activos.id", ondelete="RESTRICT"))
    tipo: Mapped[str] = mapped_column(Text)
    descripcion: Mapped[str] = mapped_column(Text)
    estado: Mapped[str] = mapped_column(Text, default="abierto")
    estado_activo_previo: Mapped[str] = mapped_column(Text)
    fecha_inicio: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    fecha_cierre: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    proveedor: Mapped[str | None] = mapped_column(Text)
    tecnico: Mapped[str | None] = mapped_column(Text)
    costo: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    proximo_mantenimiento: Mapped[date | None] = mapped_column(Date)
    referencia_documental: Mapped[str | None] = mapped_column(Text)
    creado_por: Mapped[uuid.UUID] = mapped_column(ForeignKey("usuarios.id", ondelete="RESTRICT"))
    cerrado_por: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("usuarios.id", ondelete="RESTRICT")
    )
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Baja(Base):
    __tablename__ = "bajas"
    __table_args__ = (
        *_longitudes(motivo=4000),
        UniqueConstraint("id", "activo_id"),
        UniqueConstraint("activo_id"),
        CheckConstraint("btrim(motivo) <> ''", name="motivo"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, default=uuid.uuid4)
    activo_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("activos.id", ondelete="RESTRICT"))
    motivo: Mapped[str] = mapped_column(Text)
    fecha_baja: Mapped[date] = mapped_column(Date)
    autorizada_por: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("usuarios.id", ondelete="RESTRICT")
    )
    registrada_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Movimiento(Base):
    __tablename__ = "movimientos"
    __table_args__ = (
        *_longitudes(observacion=4000),
        Index("ix_movimientos_activo_fecha", "activo_id", "ocurrido_en", "id"),
        CheckConstraint(
            "tipo IN ('asignacion','devolucion','traslado','mantenimiento','baja')", name="tipo"
        ),
        CheckConstraint(
            "estado_anterior IN ('disponible','asignado','en traslado',"
            "'en mantenimiento','de baja')"
            " AND estado_nuevo IN "
            "('disponible','asignado','en traslado','en mantenimiento','de baja')",
            name="estados",
        ),
        CheckConstraint("btrim(observacion) <> ''", name="observacion"),
        CheckConstraint(
            "(tipo IN ('asignacion','devolucion') AND asignacion_id IS NOT NULL"
            " AND traslado_id IS NULL AND mantenimiento_id IS NULL AND baja_id IS NULL)"
            " OR (tipo = 'traslado' AND traslado_id IS NOT NULL AND asignacion_id IS NULL"
            " AND mantenimiento_id IS NULL AND baja_id IS NULL"
            " AND ubicacion_origen_id IS NOT NULL AND ubicacion_destino_id IS NOT NULL"
            " AND ubicacion_origen_id <> ubicacion_destino_id)"
            " OR (tipo = 'mantenimiento' AND mantenimiento_id IS NOT NULL"
            " AND asignacion_id IS NULL AND traslado_id IS NULL AND baja_id IS NULL)"
            " OR (tipo = 'baja' AND baja_id IS NOT NULL AND asignacion_id IS NULL"
            " AND traslado_id IS NULL AND mantenimiento_id IS NULL)",
            name="referencia",
        ),
        *(
            ForeignKeyConstraint(
                [f"{ref}_id", "activo_id"],
                [f"{tabla}.id", f"{tabla}.activo_id"],
                ondelete="RESTRICT",
            )
            for ref, tabla in (
                ("asignacion", "asignaciones"),
                ("traslado", "traslados"),
                ("mantenimiento", "mantenimientos"),
                ("baja", "bajas"),
            )
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, default=uuid.uuid4)
    activo_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("activos.id", ondelete="RESTRICT"))
    tipo: Mapped[str] = mapped_column(Text)
    estado_anterior: Mapped[str] = mapped_column(Text)
    estado_nuevo: Mapped[str] = mapped_column(Text)
    ocurrido_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    actor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("usuarios.id", ondelete="RESTRICT"))
    observacion: Mapped[str] = mapped_column(Text)
    ubicacion_origen_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("ubicaciones.id", ondelete="RESTRICT")
    )
    ubicacion_destino_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("ubicaciones.id", ondelete="RESTRICT")
    )
    asignacion_id: Mapped[uuid.UUID | None] = mapped_column(UUID)
    traslado_id: Mapped[uuid.UUID | None] = mapped_column(UUID)
    mantenimiento_id: Mapped[uuid.UUID | None] = mapped_column(UUID)
    baja_id: Mapped[uuid.UUID | None] = mapped_column(UUID)
