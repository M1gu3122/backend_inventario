"""Activos, contadores y protecciones de codigo (etapa B2).

Revision ID: 0003_activos_contadores
Revises: 0002_catalogos_usuarios
Create Date: 2026-11-21

Migracion aditiva: crea ``contadores_activo`` y ``activos``, sus indices y
triggers, amplia las acciones auditables y concede al rol ``inventario_app``
solo SELECT/INSERT/UPDATE. No reescribe 0001/0002 ni toca datos previos.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0003_activos_contadores"
down_revision: str | None = "0002_catalogos_usuarios"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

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
    'activo_actualizado'
"""

_DDL_UP = f"""
CREATE TABLE contadores_activo (
    categoria_id uuid NOT NULL,
    ultimo_consecutivo integer NOT NULL DEFAULT 0,
    CONSTRAINT pk_contadores_activo PRIMARY KEY (categoria_id),
    CONSTRAINT fk_contadores_activo_categoria_id_categorias
        FOREIGN KEY (categoria_id) REFERENCES categorias (id) ON DELETE RESTRICT,
    CONSTRAINT ck_contadores_activo_ultimo_consecutivo_rango
        CHECK (ultimo_consecutivo >= 0 AND ultimo_consecutivo <= 99999)
);

CREATE TABLE activos (
    id uuid NOT NULL,
    codigo_interno text NOT NULL,
    serial text NOT NULL,
    categoria_id uuid NOT NULL,
    ubicacion_id uuid NOT NULL,
    marca text NOT NULL,
    modelo text NOT NULL,
    estado text NOT NULL DEFAULT 'disponible',
    atributos jsonb NOT NULL DEFAULT '{{}}'::jsonb,
    codigo_externo text,
    proveedor text,
    numero_factura text,
    valor_compra numeric(14, 2),
    fecha_adquisicion date,
    observaciones text,
    creado_por uuid NOT NULL,
    actualizado_por uuid,
    creado_en timestamptz NOT NULL DEFAULT now(),
    actualizado_en timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_activos PRIMARY KEY (id),
    CONSTRAINT fk_activos_categoria_id_categorias
        FOREIGN KEY (categoria_id) REFERENCES categorias (id) ON DELETE RESTRICT,
    CONSTRAINT fk_activos_ubicacion_id_ubicaciones
        FOREIGN KEY (ubicacion_id) REFERENCES ubicaciones (id) ON DELETE RESTRICT,
    CONSTRAINT fk_activos_creado_por_usuarios
        FOREIGN KEY (creado_por) REFERENCES usuarios (id) ON DELETE RESTRICT,
    CONSTRAINT fk_activos_actualizado_por_usuarios
        FOREIGN KEY (actualizado_por) REFERENCES usuarios (id) ON DELETE RESTRICT,
    CONSTRAINT ck_activos_codigo_interno_formato
        CHECK (codigo_interno ~ '^TI-[A-Z]+-[0-9]{{5}}$'),
    CONSTRAINT ck_activos_serial_no_vacio CHECK (btrim(serial) <> ''),
    CONSTRAINT ck_activos_serial_longitud CHECK (char_length(serial) <= 255),
    CONSTRAINT ck_activos_marca_no_vacia CHECK (btrim(marca) <> ''),
    CONSTRAINT ck_activos_marca_longitud CHECK (char_length(marca) <= 255),
    CONSTRAINT ck_activos_modelo_no_vacio CHECK (btrim(modelo) <> ''),
    CONSTRAINT ck_activos_modelo_longitud CHECK (char_length(modelo) <= 255),
    CONSTRAINT ck_activos_estado_dominio CHECK (estado IN (
        'disponible', 'asignado', 'en mantenimiento', 'en traslado', 'de baja'
    )),
    CONSTRAINT ck_activos_atributos_objeto CHECK (jsonb_typeof(atributos) = 'object'),
    CONSTRAINT ck_activos_codigo_externo_longitud
        CHECK (char_length(codigo_externo) <= 255),
    CONSTRAINT ck_activos_proveedor_longitud CHECK (char_length(proveedor) <= 255),
    CONSTRAINT ck_activos_numero_factura_longitud
        CHECK (char_length(numero_factura) <= 255),
    CONSTRAINT ck_activos_valor_compra_no_negativo CHECK (valor_compra >= 0),
    CONSTRAINT ck_activos_observaciones_longitud
        CHECK (char_length(observaciones) <= 4000)
);

CREATE UNIQUE INDEX ux_activos_codigo ON activos (codigo_interno);
CREATE UNIQUE INDEX ux_activos_serial ON activos (upper(btrim(serial)));
CREATE INDEX ix_activos_estado_categoria ON activos (estado, categoria_id);
CREATE INDEX ix_activos_operativos ON activos (categoria_id) WHERE estado <> 'de baja';
CREATE INDEX ix_activos_ubicacion ON activos (ubicacion_id);

CREATE FUNCTION fn_activos_codigo_categoria_inmutables() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.codigo_interno IS DISTINCT FROM OLD.codigo_interno
       OR NEW.categoria_id IS DISTINCT FROM OLD.categoria_id THEN
        RAISE EXCEPTION 'activos: codigo_interno y categoria_id son inmutables'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER trg_activos_codigo_categoria_inmutables
    BEFORE UPDATE ON activos
    FOR EACH ROW EXECUTE FUNCTION fn_activos_codigo_categoria_inmutables();

CREATE FUNCTION fn_categorias_codigo_con_activos() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.codigo IS DISTINCT FROM OLD.codigo
       AND EXISTS (SELECT 1 FROM activos WHERE categoria_id = OLD.id) THEN
        RAISE EXCEPTION 'categorias: no se puede cambiar codigo con activos referenciados'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER trg_categorias_codigo_con_activos
    BEFORE UPDATE ON categorias
    FOR EACH ROW EXECUTE FUNCTION fn_categorias_codigo_con_activos();

ALTER TABLE audit_logs DROP CONSTRAINT ck_audit_logs_accion;
ALTER TABLE audit_logs ADD CONSTRAINT ck_audit_logs_accion CHECK (accion IN (
    {_ACCIONES_B2}
));

REVOKE ALL PRIVILEGES ON TABLE contadores_activo, activos FROM inventario_app;
GRANT SELECT, INSERT, UPDATE ON TABLE contadores_activo, activos TO inventario_app;
"""  # noqa: S608

_DDL_DOWN = f"""
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM activos) THEN
        RAISE EXCEPTION
            'downgrade bloqueado: existen activos y se perderia historial'
            USING ERRCODE = '55000';
    END IF;
    IF EXISTS (SELECT 1 FROM contadores_activo) THEN
        RAISE EXCEPTION
            'downgrade bloqueado: existen contadores de activos'
            USING ERRCODE = '55000';
    END IF;
    IF EXISTS (
        SELECT 1 FROM audit_logs
        WHERE accion IN ('activo_creado', 'activo_actualizado')
    ) THEN
        RAISE EXCEPTION
            'downgrade bloqueado: la auditoria contiene acciones de activos'
            USING ERRCODE = '55000';
    END IF;
END;
$$;

DROP TRIGGER IF EXISTS trg_categorias_codigo_con_activos ON categorias;
DROP FUNCTION IF EXISTS fn_categorias_codigo_con_activos();
DROP TRIGGER IF EXISTS trg_activos_codigo_categoria_inmutables ON activos;
DROP FUNCTION IF EXISTS fn_activos_codigo_categoria_inmutables();
DROP TABLE IF EXISTS activos;
DROP TABLE IF EXISTS contadores_activo;

ALTER TABLE audit_logs DROP CONSTRAINT ck_audit_logs_accion;
ALTER TABLE audit_logs ADD CONSTRAINT ck_audit_logs_accion CHECK (accion IN (
    {_ACCIONES_B1}
));
"""  # noqa: S608


def upgrade() -> None:
    op.execute(_DDL_UP)


def downgrade() -> None:
    op.execute(_DDL_DOWN)
