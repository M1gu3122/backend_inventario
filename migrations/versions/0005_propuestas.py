"""Propuestas manuales, decisiones humanas y terminalidad; sin documentos ni OCR."""
from alembic import op

revision = "0005_propuestas"
down_revision = "0004_movimientos"
branch_labels = None
depends_on = None

_DDL = r"""

CREATE TABLE propuestas (
	id UUID NOT NULL,
	estado TEXT DEFAULT 'pendiente' NOT NULL,
	origen TEXT DEFAULT 'manual' NOT NULL,
	categoria_id UUID,
	datos JSONB DEFAULT '{}'::jsonb NOT NULL,
	revision_campos JSONB DEFAULT '{}'::jsonb NOT NULL,
	activo_creado_id UUID,
	candidato_duplicado_id UUID,
	activo_vinculado_id UUID,
	justificacion_vinculacion TEXT,
	forzado BOOLEAN DEFAULT false NOT NULL,
	justificacion_forzado TEXT,
	lote_aprobacion_id UUID,
	revisado_por UUID,
	revisado_en TIMESTAMP WITH TIME ZONE,
	motivo_rechazo TEXT,
	creado_por UUID NOT NULL,
	creado_en TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	actualizado_en TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	CONSTRAINT pk_propuestas PRIMARY KEY (id),
	CONSTRAINT ck_propuestas_estado CHECK (estado IN ('pendiente','en_revision','aprobada','rechazada','duplicada')),
	CONSTRAINT ck_propuestas_origen CHECK (origen = 'manual'),
	CONSTRAINT ck_propuestas_objetos CHECK (jsonb_typeof(datos) = 'object' AND jsonb_typeof(revision_campos) = 'object'),
	CONSTRAINT ck_propuestas_activo_creado CHECK ((estado = 'aprobada') = (activo_creado_id IS NOT NULL)),
	CONSTRAINT ck_propuestas_categoria CHECK (estado <> 'aprobada' OR categoria_id IS NOT NULL),
	CONSTRAINT ck_propuestas_revision CHECK (estado NOT IN ('aprobada','rechazada') OR (revisado_por IS NOT NULL AND revisado_en IS NOT NULL)),
	CONSTRAINT ck_propuestas_rechazo CHECK (estado <> 'rechazada' OR coalesce(btrim(motivo_rechazo),'') <> ''),
	CONSTRAINT ck_propuestas_forzado CHECK (NOT forzado OR coalesce(btrim(justificacion_forzado),'') <> ''),
	CONSTRAINT ck_propuestas_vinculo CHECK (activo_vinculado_id IS NULL OR (estado = 'duplicada' AND coalesce(btrim(justificacion_vinculacion),'') <> '')),
	CONSTRAINT ck_propuestas_longitudes CHECK (char_length(motivo_rechazo) <= 4000 AND char_length(justificacion_vinculacion) <= 4000 AND char_length(justificacion_forzado) <= 4000),
	CONSTRAINT fk_propuestas_categoria_id_categorias FOREIGN KEY(categoria_id) REFERENCES categorias (id) ON DELETE RESTRICT,
	CONSTRAINT uq_propuestas_activo_creado_id UNIQUE (activo_creado_id),
	CONSTRAINT fk_propuestas_activo_creado_id_activos FOREIGN KEY(activo_creado_id) REFERENCES activos (id) ON DELETE RESTRICT,
	CONSTRAINT fk_propuestas_candidato_duplicado_id_activos FOREIGN KEY(candidato_duplicado_id) REFERENCES activos (id) ON DELETE RESTRICT,
	CONSTRAINT fk_propuestas_activo_vinculado_id_activos FOREIGN KEY(activo_vinculado_id) REFERENCES activos (id) ON DELETE RESTRICT,
	CONSTRAINT fk_propuestas_revisado_por_usuarios FOREIGN KEY(revisado_por) REFERENCES usuarios (id) ON DELETE RESTRICT,
	CONSTRAINT fk_propuestas_creado_por_usuarios FOREIGN KEY(creado_por) REFERENCES usuarios (id) ON DELETE RESTRICT
)

;
CREATE INDEX ix_propuestas_estado_fecha ON propuestas (estado, creado_en, id);
ALTER TABLE audit_logs DROP CONSTRAINT ck_audit_logs_accion;
ALTER TABLE audit_logs ADD CONSTRAINT ck_audit_logs_accion CHECK (accion IN ('login_exitoso', 'login_fallido', 'logout', 'refresh_rotado', 'usuario_creado', 'usuario_actualizado', 'rol_asignado', 'rol_revocado', 'catalogo_creado', 'catalogo_actualizado', 'activo_creado', 'activo_actualizado', 'movimiento_asignacion', 'movimiento_devolucion', 'movimiento_traslado', 'movimiento_confirmacion', 'movimiento_mantenimiento', 'movimiento_cierre', 'movimiento_baja', 'propuesta_creada', 'propuesta_actualizada', 'propuesta_revisada', 'propuesta_aprobada', 'propuesta_rechazada', 'propuesta_duplicada', 'propuesta_vinculada', 'propuesta_forzada'));

GRANT SELECT, INSERT, UPDATE ON propuestas TO inventario_app;
REVOKE DELETE, TRUNCATE ON propuestas FROM inventario_app;
CREATE FUNCTION fn_propuestas_terminales() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Las propuestas se conservan' USING ERRCODE = '23514';
    END IF;
    IF OLD.estado IN ('aprobada','rechazada') THEN
        RAISE EXCEPTION 'La propuesta es terminal' USING ERRCODE = '23514';
    END IF;
    IF OLD.estado = 'duplicada' AND NEW.estado NOT IN ('duplicada','en_revision') THEN
        RAISE EXCEPTION 'La duplicada debe volver a revision' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER trg_propuestas_terminales BEFORE UPDATE OR DELETE ON propuestas
FOR EACH ROW EXECUTE FUNCTION fn_propuestas_terminales();
"""


def upgrade():
    op.execute(_DDL)


def downgrade():
    raise RuntimeError("Las propuestas y su auditoria se conservan; downgrade no permitido")
