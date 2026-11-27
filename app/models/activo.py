"""Activos y contadores de codigo interno (etapa B2).

La inmutabilidad del codigo interno y de la categoria requiere triggers
posteriores; este modelo no la impone por si solo.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class ContadorActivo(Base):
    __tablename__ = "contadores_activo"
    __table_args__ = (
        CheckConstraint(
            "ultimo_consecutivo >= 0 AND ultimo_consecutivo <= 99999",
            name="ultimo_consecutivo_rango",
        ),
    )

    categoria_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("categorias.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    ultimo_consecutivo: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )


class Activo(Base):
    __tablename__ = "activos"
    __table_args__ = (
        Index("ux_activos_codigo", "codigo_interno", unique=True),
        Index("ux_activos_serial", text("upper(btrim(serial))"), unique=True),
        Index("ix_activos_estado_categoria", "estado", "categoria_id"),
        Index(
            "ix_activos_operativos",
            "categoria_id",
            postgresql_where=text("estado <> 'de baja'"),
        ),
        Index("ix_activos_ubicacion", "ubicacion_id"),
        CheckConstraint(
            "codigo_interno ~ '^TI-[A-Z]+-[0-9]{5}$'",
            name="codigo_interno_formato",
        ),
        CheckConstraint("btrim(serial) <> ''", name="serial_no_vacio"),
        CheckConstraint("char_length(serial) <= 255", name="serial_longitud"),
        CheckConstraint("btrim(marca) <> ''", name="marca_no_vacia"),
        CheckConstraint("char_length(marca) <= 255", name="marca_longitud"),
        CheckConstraint("btrim(modelo) <> ''", name="modelo_no_vacio"),
        CheckConstraint("char_length(modelo) <= 255", name="modelo_longitud"),
        CheckConstraint(
            "estado IN ('disponible', 'asignado', 'en mantenimiento', 'en traslado', 'de baja')",
            name="estado_dominio",
        ),
        CheckConstraint("jsonb_typeof(atributos) = 'object'", name="atributos_objeto"),
        CheckConstraint("char_length(codigo_externo) <= 255", name="codigo_externo_longitud"),
        CheckConstraint("char_length(proveedor) <= 255", name="proveedor_longitud"),
        CheckConstraint("char_length(numero_factura) <= 255", name="numero_factura_longitud"),
        CheckConstraint("valor_compra >= 0", name="valor_compra_no_negativo"),
        CheckConstraint("char_length(observaciones) <= 4000", name="observaciones_longitud"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    codigo_interno: Mapped[str] = mapped_column(Text, nullable=False)
    serial: Mapped[str] = mapped_column(Text, nullable=False)
    categoria_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("categorias.id", ondelete="RESTRICT"), nullable=False
    )
    ubicacion_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ubicaciones.id", ondelete="RESTRICT"), nullable=False
    )
    marca: Mapped[str] = mapped_column(Text, nullable=False)
    modelo: Mapped[str] = mapped_column(Text, nullable=False)
    estado: Mapped[str] = mapped_column(
        Text, nullable=False, default="disponible", server_default="disponible"
    )
    atributos: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    codigo_externo: Mapped[str | None] = mapped_column(Text)
    proveedor: Mapped[str | None] = mapped_column(Text)
    numero_factura: Mapped[str | None] = mapped_column(Text)
    valor_compra: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    fecha_adquisicion: Mapped[date | None] = mapped_column(Date)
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


__all__ = ["Activo", "ContadorActivo"]
