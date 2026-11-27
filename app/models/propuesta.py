"""Propuestas manuales y trazabilidad de revision humana."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base

if TYPE_CHECKING:
    from app.models.documento import Documento


class Propuesta(Base):
    __tablename__ = "propuestas"
    __table_args__ = (
        CheckConstraint(
            "estado IN ('pendiente','en_revision','aprobada','rechazada','duplicada')",
            name="estado",
        ),
        CheckConstraint("origen IN ('manual','ocr')", name="origen"),
        CheckConstraint(
            "(origen = 'manual' AND documento_id IS NULL) OR "
            "(origen = 'ocr' AND documento_id IS NOT NULL)",
            name="origen_documento",
        ),
        CheckConstraint(
            "jsonb_typeof(datos) = 'object' AND jsonb_typeof(revision_campos) = 'object' "
            "AND jsonb_typeof(confianzas_campos) = 'object'",
            name="objetos",
        ),
        CheckConstraint(
            "(estado = 'aprobada') = (activo_creado_id IS NOT NULL)", name="activo_creado"
        ),
        CheckConstraint("estado <> 'aprobada' OR categoria_id IS NOT NULL", name="categoria"),
        CheckConstraint(
            "estado NOT IN ('aprobada','rechazada') OR (revisado_por IS NOT "
            "NULL AND revisado_en IS NOT NULL)",
            name="revision",
        ),
        CheckConstraint(
            "estado <> 'rechazada' OR coalesce(btrim(motivo_rechazo),'') <> ''", name="rechazo"
        ),
        CheckConstraint(
            "NOT forzado OR coalesce(btrim(justificacion_forzado),'') <> ''", name="forzado"
        ),
        CheckConstraint(
            "activo_vinculado_id IS NULL OR (estado = 'duplicada' AND "
            "coalesce(btrim(justificacion_vinculacion),'') <> '')",
            name="vinculo",
        ),
        CheckConstraint(
            "char_length(motivo_rechazo) <= 4000 AND "
            "char_length(justificacion_vinculacion) <= 4000 AND "
            "char_length(justificacion_forzado) <= 4000",
            name="longitudes",
        ),
        Index("ix_propuestas_estado_fecha", "estado", "creado_en", "id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    estado: Mapped[str] = mapped_column(
        Text, nullable=False, default="pendiente", server_default="pendiente"
    )
    origen: Mapped[str] = mapped_column(
        Text, nullable=False, default="manual", server_default="manual"
    )
    documento_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documentos.id", ondelete="RESTRICT")
    )
    confianzas_campos: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    categoria_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("categorias.id", ondelete="RESTRICT")
    )
    datos: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    revision_campos: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    activo_creado_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("activos.id", ondelete="RESTRICT"), unique=True
    )
    candidato_duplicado_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("activos.id", ondelete="RESTRICT")
    )
    activo_vinculado_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("activos.id", ondelete="RESTRICT")
    )
    justificacion_vinculacion: Mapped[str | None] = mapped_column(Text)
    forzado: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    justificacion_forzado: Mapped[str | None] = mapped_column(Text)
    lote_aprobacion_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    revisado_por: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("usuarios.id", ondelete="RESTRICT")
    )
    revisado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    motivo_rechazo: Mapped[str | None] = mapped_column(Text)
    creado_por: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=False
    )
    creado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    documento: Mapped[Documento | None] = relationship(back_populates="propuestas")
