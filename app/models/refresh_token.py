"""Refresh tokens: solo se persiste el hash; rotacion y revocacion transaccionales."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import INET, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"
    __table_args__ = (
        UniqueConstraint("hash_token", name="uq_refresh_tokens_hash_token"),
        UniqueConstraint("id", "usuario_id", name="uq_refresh_tokens_id_usuario"),
        ForeignKeyConstraint(
            ["reemplazado_por_id", "usuario_id"],
            ["refresh_tokens.id", "refresh_tokens.usuario_id"],
            ondelete="RESTRICT",
            name="fk_refresh_tokens_sucesor",
        ),
        Index(
            "ix_refresh_vigentes",
            "usuario_id",
            postgresql_where=text("revocado_en IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    usuario_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=False
    )
    hash_token: Mapped[str] = mapped_column(Text, nullable=False)
    emitido_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expira_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revocado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reemplazado_por_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    ip: Mapped[str | None] = mapped_column(INET)
    user_agent: Mapped[str | None] = mapped_column(Text)
