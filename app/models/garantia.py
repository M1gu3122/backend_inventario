"""Garantías asociadas a activos; se conservan como parte de su historial."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Index, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Garantia(Base):
    __tablename__ = "garantias"
    __table_args__ = (
        Index("ix_garantias_fin", "vigencia_fin"),
        Index("ix_garantias_activo", "activo_id"),
        CheckConstraint("btrim(proveedor) <> ''", name="proveedor_no_vacio"),
        CheckConstraint("char_length(proveedor) <= 255", name="proveedor_longitud"),
        CheckConstraint("vigencia_fin >= vigencia_inicio", name="vigencia_valida"),
        CheckConstraint("char_length(condiciones) <= 4000", name="condiciones_longitud"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    activo_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("activos.id", ondelete="RESTRICT"), nullable=False
    )
    proveedor: Mapped[str] = mapped_column(Text, nullable=False)
    vigencia_inicio: Mapped[date] = mapped_column(Date, nullable=False)
    vigencia_fin: Mapped[date] = mapped_column(Date, nullable=False)
    condiciones: Mapped[str | None] = mapped_column(Text)
    documento_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documentos.id", ondelete="RESTRICT")
    )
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
