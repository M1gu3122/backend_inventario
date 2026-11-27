"""Metadatos y estado de procesamiento de documentos fuente."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base

if TYPE_CHECKING:
    from app.models.propuesta import Propuesta


class Documento(Base):
    __tablename__ = "documentos"
    __table_args__ = (
        CheckConstraint(
            "tipo IN ('factura','orden_compra','acta','certificado_garantia')", name="tipo"
        ),
        CheckConstraint("fuente IN ('local','sharepoint')", name="fuente"),
        CheckConstraint(
            "(fuente = 'local' AND enlace IS NULL) OR "
            "(fuente = 'sharepoint' AND enlace IS NOT NULL AND "
            "btrim(enlace) <> '' AND enlace LIKE 'https://%')",
            name="enlace_fuente",
        ),
        CheckConstraint("estado IN ('pendiente','procesando','procesado','error')", name="estado"),
        CheckConstraint("tamanio_bytes BETWEEN 1 AND 4194304", name="tamanio_bytes"),
        CheckConstraint("intentos >= 0", name="intentos"),
        CheckConstraint("jsonb_typeof(campos_documento) = 'object'", name="campos_documento"),
        CheckConstraint("char_length(error) <= 1000", name="error"),
        UniqueConstraint("fuente", "clave_fuente", name="fuente_clave"),
        UniqueConstraint("sha256", name="sha256"),
        Index("ix_documentos_estado_fecha", "estado", "creado_en", "id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tipo: Mapped[str] = mapped_column(String(32), nullable=False)
    fuente: Mapped[str] = mapped_column(String(16), nullable=False, default="local")
    clave_fuente: Mapped[str] = mapped_column(String(1024), nullable=False)
    enlace: Mapped[str | None] = mapped_column(String(2048))
    nombre: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    tamanio_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    estado: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pendiente", server_default="pendiente"
    )
    intentos: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    error: Mapped[str | None] = mapped_column(Text)
    paginas: Mapped[int | None] = mapped_column(Integer)
    campos_documento: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    registrado_por: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=False
    )
    procesando_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    procesado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    creado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    propuestas: Mapped[list[Propuesta]] = relationship(
        back_populates="documento", passive_deletes=True
    )
