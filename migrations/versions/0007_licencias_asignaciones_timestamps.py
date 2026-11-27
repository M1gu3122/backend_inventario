"""Add creado_en and actualizado_en to licencias_asignaciones.

Revision ID: 0007_lic_asig_ts
Revises: 0006_licencias
Create Date: 2026-11-22

Migracion aditiva: agrega columnas creado_en y actualizado_en a la tabla
licencias_asignaciones para consistencia con el modelo y schema.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0007_lic_asig_ts"
down_revision: str | None = "0006_licencias"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DDL_UP = """
ALTER TABLE licencias_asignaciones
ADD COLUMN creado_en TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
ADD COLUMN actualizado_en TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now();
"""

_DDL_DOWN = """
ALTER TABLE licencias_asignaciones
DROP COLUMN IF EXISTS creado_en,
DROP COLUMN IF EXISTS actualizado_en;
"""

def upgrade() -> None:
    op.execute(_DDL_UP)


def downgrade() -> None:
    op.execute(_DDL_DOWN)