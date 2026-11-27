"""Licencias, asientos y asignaciones; sin borrado de historial.

Revision ID: 0006_licencias
Revises: 0005_propuestas
Create Date: 2026-11-22

Migracion aditiva: crea licencias, asientos y asignaciones de licencias,
amplia las acciones auditables y concede al rol inventario_app solo
SELECT/INSERT/UPDATE. No reescribe migraciones previas ni toca datos.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0006_licencias"
down_revision: str | None = "0005_propuestas"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ACCIONES_B2 = """
    'login_exitoso',
    'login_fallido',
    'logout',
    'refresh_rotado',
    'usuario_creado',
    'usuario_actualizado',
    'rol_asignado',
    'rol_revocado',
    'catalogo_creado',
    'catalogo_actualizado',
    'activo_creado',
    'activo_actualizado',
    'movimiento_asignacion',
    'movimiento_devolucion',
    'movimiento_traslado',
    'movimiento_confirmacion',
    'movimiento_mantenimiento',
    'movimiento_cierre',
    'movimiento_baja',
    'propuesta_creada',
    'propuesta_actualizada',
    'propuesta_revisada',
    'propuesta_aprobada',
    'propuesta_rechazada',
    'propuesta_duplicada',
    'propuesta_vinculada',
    'propuesta_forzada'
"""

_ACCIONES_B3 = """
    'login_exitoso',
    'login_fallido',
    'logout',
    'refresh_rotado',
    'usuario_creado',
    'usuario_actualizado',
    'rol_asignado',
    'rol_revocado',
    'catalogo_creado',
    'catalogo_actualizado',
    'activo_creado',
    'activo_actualizado',
    'movimiento_asignacion',
    'movimiento_devolucion',
    'movimiento_traslado',
    'movimiento_confirmacion',
    'movimiento_mantenimiento',
    'movimiento_cierre',
    'movimiento_baja',
    'propuesta_creada',
    'propuesta_actualizada',
    'propuesta_revisada',
    'propuesta_aprobada',
    'propuesta_rechazada',
    'propuesta_duplicada',
    'propuesta_vinculada',
    'propuesta_forzada',
    'licencia_creada',
    'licencia_actualizada',
    'licencia_asignada',
    'licencia_liberada'
"""

_DDL_UP = f"""
CREATE TABLE licencias (
    id uuid NOT NULL,
    producto text NOT NULL,
    proveedor text NOT NULL,
    asientos_totales integer NOT NULL DEFAULT 1,
    vigencia_inicio date NOT NULL,
    vigencia_fin date NOT NULL,
    costo numeric(14, 2) NOT NULL DEFAULT 0,
    observaciones text,
    creado_por uuid NOT NULL,
    actualizado_por uuid,
    creado_en timestamptz NOT NULL DEFAULT now(),
    actualizado_en timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_licencias PRIMARY KEY (id),
    CONSTRAINT fk_licencias_creado_por_usuarios
        FOREIGN KEY (creado_por) REFERENCES usuarios (id) ON DELETE RESTRICT,
    CONSTRAINT fk_licencias_actualizado_por_usuarios
        FOREIGN KEY (actualizado_por) REFERENCES usuarios (id) ON DELETE RESTRICT,
    CONSTRAINT ck_licencias_producto_no_vacio CHECK (btrim(producto) <> ''),
    CONSTRAINT ck_licencias_producto_longitud CHECK (char_length(producto) <= 255),
    CONSTRAINT ck_licencias_proveedor_no_vacio CHECK (btrim(proveedor) <> ''),
    CONSTRAINT ck_licencias_proveedor_longitud CHECK (char_length(proveedor) <= 255),
    CONSTRAINT ck_licencias_asientos_positivos CHECK (asientos_totales > 0),
    CONSTRAINT ck_licencias_vigencia CHECK (vigencia_fin >= vigencia_inicio),
    CONSTRAINT ck_licencias_costo_no_negativo CHECK (costo >= 0),
    CONSTRAINT ck_licencias_observaciones_longitud CHECK (char_length(observaciones) <= 4000)
);

CREATE TABLE licencias_asignaciones (
    id uuid NOT NULL,
    licencia_id uuid NOT NULL,
    titular_tipo text NOT NULL,
    titular_id uuid NOT NULL,
    asientos integer NOT NULL DEFAULT 1,
    asignado_por uuid NOT NULL,
    asignada_en timestamptz NOT NULL DEFAULT now(),
    liberada_en timestamptz,
    liberada_por uuid,
    motivo_liberacion text,
    CONSTRAINT pk_licencias_asignaciones PRIMARY KEY (id),
    CONSTRAINT fk_licencias_asignaciones_licencia_id_licencias
        FOREIGN KEY (licencia_id) REFERENCES licencias (id) ON DELETE RESTRICT,
    CONSTRAINT fk_licencias_asignaciones_asignado_por_usuarios
        FOREIGN KEY (asignado_por) REFERENCES usuarios (id) ON DELETE RESTRICT,
    CONSTRAINT fk_licencias_asignaciones_liberada_por_usuarios
        FOREIGN KEY (liberada_por) REFERENCES usuarios (id) ON DELETE RESTRICT,
    CONSTRAINT ck_licencias_asignaciones_titular_tipo CHECK (titular_tipo IN ('empleado', 'activo')),
    CONSTRAINT ck_licencias_asignaciones_asientos_positivos CHECK (asientos > 0),
    CONSTRAINT ck_licencias_asignaciones_liberacion CHECK ((liberada_en IS NULL) = (liberada_por IS NULL)),
    CONSTRAINT ck_licencias_asignaciones_motivo_liberacion CHECK (liberada_en IS NULL OR coalesce(btrim(motivo_liberacion), '') <> ''),
    CONSTRAINT ck_licencias_asignaciones_motivo_liberacion_longitud CHECK (char_length(motivo_liberacion) <= 4000)
);

CREATE UNIQUE INDEX ux_licencias_asignacion_activa
    ON licencias_asignaciones (licencia_id, titular_tipo, titular_id)
    WHERE liberada_en IS NULL;

CREATE INDEX ix_licencias_vigencia ON licencias (vigencia_fin);
CREATE INDEX ix_licencias_asignaciones_licencia ON licencias_asignaciones (licencia_id);
CREATE INDEX ix_licencias_asignaciones_titular ON licencias_asignaciones (titular_tipo, titular_id);

ALTER TABLE audit_logs DROP CONSTRAINT ck_audit_logs_accion;
ALTER TABLE audit_logs ADD CONSTRAINT ck_audit_logs_accion CHECK (accion IN (
    {_ACCIONES_B3}
));

REVOKE ALL PRIVILEGES ON TABLE licencias, licencias_asignaciones FROM inventario_app;
GRANT SELECT, INSERT, UPDATE ON TABLE licencias, licencias_asignaciones TO inventario_app;
"""

_DDL_DOWN = f"""
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM licencias_asignaciones) THEN
        RAISE EXCEPTION
            'downgrade bloqueado: existen asignaciones de licencias y se perderia historial'
            USING ERRCODE = '55000';
    END IF;
    IF EXISTS (SELECT 1 FROM licencias) THEN
        RAISE EXCEPTION
            'downgrade bloqueado: existen licencias'
            USING ERRCODE = '55000';
    END IF;
    IF EXISTS (
        SELECT 1 FROM audit_logs
        WHERE accion IN ('licencia_creada', 'licencia_actualizada', 'licencia_asignada', 'licencia_liberada')
    ) THEN
        RAISE EXCEPTION
            'downgrade bloqueado: la auditoria contiene acciones de licencias'
            USING ERRCODE = '55000';
    END IF;
END;
$$;

DROP INDEX IF EXISTS ix_licencias_asignaciones_titular;
DROP INDEX IF EXISTS ix_licencias_asignaciones_licencia;
DROP INDEX IF EXISTS ix_licencias_vigencia;
DROP INDEX IF EXISTS ux_licencias_asignacion_activa;
DROP TABLE IF EXISTS licencias_asignaciones;
DROP TABLE IF EXISTS licencias;

ALTER TABLE audit_logs DROP CONSTRAINT ck_audit_logs_accion;
ALTER TABLE audit_logs ADD CONSTRAINT ck_audit_logs_accion CHECK (accion IN (
    {_ACCIONES_B2}
));
"""

def upgrade() -> None:
    op.execute(_DDL_UP)


def downgrade() -> None:
    op.execute(_DDL_DOWN)