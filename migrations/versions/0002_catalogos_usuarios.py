"""Catalogos organizacionales y categorias (etapa B1).

Revision ID: 0002_catalogos_usuarios
Revises: 0001_initial
Create Date: 2026-11-16

Migracion aditiva: no reescribe 0001 ni toca los datos existentes. Anade las
tablas ``sedes``, ``areas``, ``ubicaciones``, ``empleados`` y ``categorias``,
amplia las acciones auditables y concede al rol ``inventario_app`` solo
SELECT/INSERT/UPDATE (sin DELETE, TRUNCATE ni DDL) sobre las nuevas tablas.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0002_catalogos_usuarios"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ACCIONES_0001 = """
    'login_exitoso',
    'login_fallido',
    'logout',
    'refresh_rotado',
    'usuario_creado',
    'usuario_actualizado',
    'rol_asignado',
    'rol_revocado'
"""

_ACCIONES_B1 = """
    'login_exitoso',
    'login_fallido',
    'logout',
    'refresh_rotado',
    'usuario_creado',
    'usuario_actualizado',
    'rol_asignado',
    'rol_revocado',
    'catalogo_creado',
    'catalogo_actualizado'
"""

_DDL_UP = f"""
CREATE TABLE sedes (
    id uuid PRIMARY KEY,
    codigo text NOT NULL,
    nombre text NOT NULL,
    direccion text,
    activa boolean NOT NULL DEFAULT true,
    creado_en timestamptz NOT NULL DEFAULT now(),
    actualizado_en timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ck_sedes_codigo CHECK (btrim(codigo) <> ''),
    CONSTRAINT ck_sedes_nombre CHECK (btrim(nombre) <> '')
);
CREATE UNIQUE INDEX ux_sedes_codigo ON sedes (lower(btrim(codigo)));

CREATE TABLE areas (
    id uuid PRIMARY KEY,
    sede_id uuid NOT NULL REFERENCES sedes (id) ON DELETE RESTRICT,
    codigo text NOT NULL,
    nombre text NOT NULL,
    activa boolean NOT NULL DEFAULT true,
    creado_en timestamptz NOT NULL DEFAULT now(),
    actualizado_en timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ck_areas_codigo CHECK (btrim(codigo) <> ''),
    CONSTRAINT ck_areas_nombre CHECK (btrim(nombre) <> '')
);
CREATE UNIQUE INDEX ux_areas_sede_codigo ON areas (sede_id, lower(btrim(codigo)));
CREATE INDEX ix_areas_sede ON areas (sede_id);

CREATE TABLE ubicaciones (
    id uuid PRIMARY KEY,
    area_id uuid NOT NULL REFERENCES areas (id) ON DELETE RESTRICT,
    codigo text NOT NULL,
    nombre text NOT NULL,
    activa boolean NOT NULL DEFAULT true,
    creado_en timestamptz NOT NULL DEFAULT now(),
    actualizado_en timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ck_ubicaciones_codigo CHECK (btrim(codigo) <> ''),
    CONSTRAINT ck_ubicaciones_nombre CHECK (btrim(nombre) <> '')
);
CREATE UNIQUE INDEX ux_ubicaciones_area_codigo
    ON ubicaciones (area_id, lower(btrim(codigo)));
CREATE INDEX ix_ubicaciones_area ON ubicaciones (area_id);

CREATE TABLE empleados (
    id uuid PRIMARY KEY,
    documento text NOT NULL,
    nombre_completo text NOT NULL,
    ubicacion_id uuid NOT NULL REFERENCES ubicaciones (id) ON DELETE RESTRICT,
    cargo text NOT NULL,
    correo text,
    activo boolean NOT NULL DEFAULT true,
    creado_en timestamptz NOT NULL DEFAULT now(),
    actualizado_en timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ck_empleados_documento CHECK (btrim(documento) <> ''),
    CONSTRAINT ck_empleados_nombre CHECK (btrim(nombre_completo) <> ''),
    CONSTRAINT ck_empleados_cargo CHECK (btrim(cargo) <> '')
);
CREATE UNIQUE INDEX ux_empleados_documento ON empleados (upper(btrim(documento)));
CREATE INDEX ix_empleados_ubicacion ON empleados (ubicacion_id);

CREATE TABLE categorias (
    id uuid PRIMARY KEY,
    codigo text NOT NULL,
    nombre text NOT NULL,
    esquema_campos jsonb NOT NULL DEFAULT '{{}}'::jsonb,
    activa boolean NOT NULL DEFAULT true,
    creado_en timestamptz NOT NULL DEFAULT now(),
    actualizado_en timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ck_categorias_codigo CHECK (codigo ~ '^[A-Z]+$'),
    CONSTRAINT ck_categorias_nombre CHECK (btrim(nombre) <> ''),
    CONSTRAINT ck_categorias_esquema CHECK (jsonb_typeof(esquema_campos) = 'object')
);
CREATE UNIQUE INDEX ux_categorias_codigo ON categorias (lower(btrim(codigo)));

COMMENT ON TABLE sedes IS 'Sedes de la organizacion (RN-050); inactivacion sin DELETE';
COMMENT ON TABLE areas IS 'Areas por sede; codigo unico dentro de la sede';
COMMENT ON TABLE ubicaciones IS 'Ubicaciones por area; codigo unico dentro del area';
COMMENT ON TABLE empleados IS 'Empleados del inventario, separados de usuarios del sistema';
COMMENT ON TABLE categorias IS 'Categorias con esquema JSONB validado (RN-060)';

ALTER TABLE audit_logs DROP CONSTRAINT ck_audit_logs_accion;
ALTER TABLE audit_logs ADD CONSTRAINT ck_audit_logs_accion CHECK (accion IN (
    {_ACCIONES_B1}
));

REVOKE ALL PRIVILEGES ON TABLE sedes, areas, ubicaciones, empleados, categorias
    FROM inventario_app;
GRANT SELECT, INSERT, UPDATE ON TABLE sedes, areas, ubicaciones, empleados, categorias
    TO inventario_app;
"""

_DDL_DOWN = f"""
ALTER TABLE audit_logs DROP CONSTRAINT ck_audit_logs_accion;
ALTER TABLE audit_logs ADD CONSTRAINT ck_audit_logs_accion CHECK (accion IN (
    {_ACCIONES_0001}
));

DROP TABLE IF EXISTS categorias;
DROP TABLE IF EXISTS empleados;
DROP TABLE IF EXISTS ubicaciones;
DROP TABLE IF EXISTS areas;
DROP TABLE IF EXISTS sedes;
"""


def upgrade() -> None:
    op.execute(_DDL_UP)


def downgrade() -> None:
    op.execute(_DDL_DOWN)
