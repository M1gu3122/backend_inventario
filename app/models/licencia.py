"""Modelos de licencias y asignaciones (etapa B3/B4).

Licencias: producto/proveedor, asientos, vigencia y costo.
Asignaciones: a empleados o activos, sin superar asientos totales.
Liberación: solo explícita y auditada; devolver hardware no libera.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Licencia(Base):
    __tablename__ = "licencias"
    __table_args__ = (
        Index("ix_licencias_vigencia", "vigencia_fin"),
        CheckConstraint("btrim(producto) <> ''", name="producto_no_vacio"),
        CheckConstraint("char_length(producto) <= 255", name="producto_longitud"),
        CheckConstraint("btrim(proveedor) <> ''", name="proveedor_no_vacio"),
        CheckConstraint("char_length(proveedor) <= 255", name="proveedor_longitud"),
        CheckConstraint("asientos_totales > 0", name="asientos_positivos"),
        CheckConstraint("vigencia_fin >= vigencia_inicio", name="vigencia_valida"),
        CheckConstraint("costo >= 0", name="costo_no_negativo"),
        CheckConstraint("char_length(observaciones) <= 4000", name="observaciones_longitud"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    producto: Mapped[str] = mapped_column(Text, nullable=False)
    proveedor: Mapped[str] = mapped_column(Text, nullable=False)
    asientos_totales: Mapped[int] = mapped_column(nullable=False, default=1, server_default="1")
    vigencia_inicio: Mapped[date] = mapped_column(Date, nullable=False)
    vigencia_fin: Mapped[date] = mapped_column(Date, nullable=False)
    costo: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=0, server_default="0"
    )
    observaciones: Mapped[str | None] = mapped_column(Text)
    creado_por: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=False
    )
    actualizado_por: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("usuarios.id", ondelete="RESTRICT")
    )
    creado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class LicenciaAsignacion(Base):
    __tablename__ = "licencias_asignaciones"
    __table_args__ = (
        Index("ix_licencias_asignaciones_licencia", "licencia_id"),
        Index("ix_licencias_asignaciones_titular", "titular_tipo", "titular_id"),
        Index(
            "ux_licencias_asignacion_activa",
            "licencia_id",
            "titular_tipo",
            "titular_id",
            unique=True,
            postgresql_where="liberada_en IS NULL",
        ),
        CheckConstraint("titular_tipo IN ('empleado', 'activo')", name="titular_tipo_valido"),
        CheckConstraint("asientos > 0", name="asientos_positivos"),
        CheckConstraint(
            "(liberada_en IS NULL) = (liberada_por IS NULL)", name="liberacion_consistente"
        ),
        CheckConstraint(
            "liberada_en IS NULL OR coalesce(btrim(motivo_liberacion), '') <> ''",
            name="motivo_liberacion_requerido",
        ),
        CheckConstraint(
            "char_length(motivo_liberacion) <= 4000", name="motivo_liberacion_longitud"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    licencia_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("licencias.id", ondelete="RESTRICT"), nullable=False
    )
    titular_tipo: Mapped[str] = mapped_column(Text, nullable=False)  # 'empleado' | 'activo'
    titular_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    asientos: Mapped[int] = mapped_column(nullable=False, default=1, server_default="1")
    asignado_por: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=False
    )
    asignada_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    liberada_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    liberada_por: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("usuarios.id", ondelete="RESTRICT")
    )
    motivo_liberacion: Mapped[str | None] = mapped_column(Text)
    creado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


__all__ = ["Licencia", "LicenciaAsignacion"]
