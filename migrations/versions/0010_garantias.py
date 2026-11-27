"""Garantías asociadas a activos, con retención histórica."""

from alembic import op

revision = "0010_garantias"
down_revision = "0009_documentos_sharepoint"
branch_labels = None
depends_on = None

ACCIONES = """
    'login_exitoso','login_fallido','logout','refresh_rotado',
    'usuario_creado','usuario_actualizado','rol_asignado','rol_revocado',
    'catalogo_creado','catalogo_actualizado','activo_creado','activo_actualizado',
    'movimiento_asignacion','movimiento_devolucion','movimiento_traslado',
    'movimiento_confirmacion','movimiento_mantenimiento','movimiento_cierre','movimiento_baja',
    'propuesta_creada','propuesta_actualizada','propuesta_revisada','propuesta_aprobada',
    'propuesta_rechazada','propuesta_duplicada','propuesta_vinculada','propuesta_forzada',
    'licencia_creada','licencia_actualizada','licencia_asignada','licencia_liberada',
    'documento_registrado','documento_procesado','documento_error','documento_reintento',
    'garantia_creada','garantia_actualizada'
"""


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE garantias (
            id uuid NOT NULL,
            activo_id uuid NOT NULL,
            proveedor text NOT NULL,
            vigencia_inicio date NOT NULL,
            vigencia_fin date NOT NULL,
            condiciones text,
            documento_id uuid,
            creado_por uuid NOT NULL,
            actualizado_por uuid,
            creado_en timestamptz NOT NULL DEFAULT now(),
            actualizado_en timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_garantias PRIMARY KEY (id),
            CONSTRAINT fk_garantias_activo_id_activos FOREIGN KEY (activo_id)
                REFERENCES activos(id) ON DELETE RESTRICT,
            CONSTRAINT fk_garantias_documento_id_documentos FOREIGN KEY (documento_id)
                REFERENCES documentos(id) ON DELETE RESTRICT,
            CONSTRAINT fk_garantias_creado_por_usuarios FOREIGN KEY (creado_por)
                REFERENCES usuarios(id) ON DELETE RESTRICT,
            CONSTRAINT fk_garantias_actualizado_por_usuarios FOREIGN KEY (actualizado_por)
                REFERENCES usuarios(id) ON DELETE RESTRICT,
            CONSTRAINT ck_garantias_proveedor_no_vacio CHECK (btrim(proveedor) <> ''),
            CONSTRAINT ck_garantias_proveedor_longitud CHECK (char_length(proveedor) <= 255),
            CONSTRAINT ck_garantias_vigencia_valida CHECK (vigencia_fin >= vigencia_inicio),
            CONSTRAINT ck_garantias_condiciones_longitud CHECK (char_length(condiciones) <= 4000)
        );
        CREATE INDEX ix_garantias_fin ON garantias(vigencia_fin);
        CREATE INDEX ix_garantias_activo ON garantias(activo_id);
        CREATE OR REPLACE FUNCTION fn_garantias_conservar()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'Las garantías y su historial se conservan'
                USING ERRCODE = '23514';
        END; $$;
        CREATE TRIGGER trg_garantias_conservar BEFORE DELETE ON garantias
            FOR EACH ROW EXECUTE FUNCTION fn_garantias_conservar();
        ALTER TABLE audit_logs DROP CONSTRAINT ck_audit_logs_accion;
        ALTER TABLE audit_logs ADD CONSTRAINT ck_audit_logs_accion
            CHECK (accion IN ({ACCIONES}));
        REVOKE ALL PRIVILEGES ON TABLE garantias FROM inventario_app;
        GRANT SELECT, INSERT, UPDATE ON TABLE garantias TO inventario_app;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM garantias) OR EXISTS (
                SELECT 1 FROM audit_logs WHERE accion IN ('garantia_creada','garantia_actualizada')
            ) THEN
                RAISE EXCEPTION 'downgrade bloqueado: hay garantías o eventos históricos'
                    USING ERRCODE = '55000';
            END IF;
        END $$;
        DROP TRIGGER trg_garantias_conservar ON garantias;
        DROP FUNCTION fn_garantias_conservar();
        DROP INDEX ix_garantias_activo;
        DROP INDEX ix_garantias_fin;
        DROP TABLE garantias;
        ALTER TABLE audit_logs DROP CONSTRAINT ck_audit_logs_accion;
        ALTER TABLE audit_logs ADD CONSTRAINT ck_audit_logs_accion CHECK (accion IN (
            'login_exitoso','login_fallido','logout','refresh_rotado',
            'usuario_creado','usuario_actualizado','rol_asignado','rol_revocado',
            'catalogo_creado','catalogo_actualizado','activo_creado','activo_actualizado',
            'movimiento_asignacion','movimiento_devolucion','movimiento_traslado',
            'movimiento_confirmacion','movimiento_mantenimiento','movimiento_cierre','movimiento_baja',
            'propuesta_creada','propuesta_actualizada','propuesta_revisada','propuesta_aprobada',
            'propuesta_rechazada','propuesta_duplicada','propuesta_vinculada','propuesta_forzada',
            'licencia_creada','licencia_actualizada','licencia_asignada','licencia_liberada',
            'documento_registrado','documento_procesado','documento_error','documento_reintento'
        ));
        """
    )
