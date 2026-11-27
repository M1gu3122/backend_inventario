"""Metadatos documentales locales y propuestas con confianza OCR."""

from alembic import op

revision = "0008_documentos_ocr"
down_revision = "0007_lic_asig_ts"
branch_labels = None
depends_on = None

_DDL = r"""
CREATE TABLE documentos (
    id UUID NOT NULL,
    tipo VARCHAR(32) NOT NULL,
    fuente VARCHAR(16) NOT NULL DEFAULT 'local',
    clave_fuente VARCHAR(1024) NOT NULL,
    nombre VARCHAR(255) NOT NULL,
    mime_type VARCHAR(100) NOT NULL,
    sha256 VARCHAR(64) NOT NULL,
    tamanio_bytes INTEGER NOT NULL,
    estado VARCHAR(16) NOT NULL DEFAULT 'pendiente',
    intentos INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    paginas INTEGER,
    campos_documento JSONB NOT NULL DEFAULT '{}'::jsonb,
    registrado_por UUID NOT NULL,
    procesando_en TIMESTAMP WITH TIME ZONE,
    procesado_en TIMESTAMP WITH TIME ZONE,
    creado_en TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    actualizado_en TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    CONSTRAINT pk_documentos PRIMARY KEY (id),
    CONSTRAINT ck_documentos_tipo CHECK (
        tipo IN ('factura','orden_compra','acta','certificado_garantia')
    ),
    CONSTRAINT ck_documentos_fuente CHECK (fuente = 'local'),
    CONSTRAINT ck_documentos_estado CHECK (
        estado IN ('pendiente','procesando','procesado','error')
    ),
    CONSTRAINT ck_documentos_tamanio_bytes CHECK (tamanio_bytes BETWEEN 1 AND 4194304),
    CONSTRAINT ck_documentos_intentos CHECK (intentos >= 0),
    CONSTRAINT ck_documentos_campos_documento CHECK (
        jsonb_typeof(campos_documento) = 'object'
    ),
    CONSTRAINT ck_documentos_error CHECK (char_length(error) <= 1000),
    CONSTRAINT uq_documentos_fuente_clave UNIQUE (fuente, clave_fuente),
    CONSTRAINT uq_documentos_sha256 UNIQUE (sha256),
    CONSTRAINT fk_documentos_registrado_por_usuarios
        FOREIGN KEY (registrado_por) REFERENCES usuarios (id) ON DELETE RESTRICT
);
CREATE INDEX ix_documentos_estado_fecha ON documentos (estado, creado_en, id);

ALTER TABLE propuestas ADD COLUMN documento_id UUID;
ALTER TABLE propuestas ADD COLUMN confianzas_campos JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE propuestas DROP CONSTRAINT ck_propuestas_origen;
ALTER TABLE propuestas ADD CONSTRAINT ck_propuestas_origen
    CHECK (origen IN ('manual','ocr'));
ALTER TABLE propuestas ADD CONSTRAINT ck_propuestas_origen_documento CHECK (
    (origen = 'manual' AND documento_id IS NULL) OR
    (origen = 'ocr' AND documento_id IS NOT NULL)
);
ALTER TABLE propuestas DROP CONSTRAINT ck_propuestas_objetos;
ALTER TABLE propuestas ADD CONSTRAINT ck_propuestas_objetos CHECK (
    jsonb_typeof(datos) = 'object' AND
    jsonb_typeof(revision_campos) = 'object' AND
    jsonb_typeof(confianzas_campos) = 'object'
);
ALTER TABLE propuestas ADD CONSTRAINT fk_propuestas_documento_id_documentos
    FOREIGN KEY (documento_id) REFERENCES documentos (id) ON DELETE RESTRICT;
CREATE INDEX ix_propuestas_documento_id ON propuestas (documento_id);

ALTER TABLE audit_logs DROP CONSTRAINT ck_audit_logs_accion;
ALTER TABLE audit_logs ADD CONSTRAINT ck_audit_logs_accion CHECK (accion IN (
    'login_exitoso', 'login_fallido', 'logout', 'refresh_rotado',
    'usuario_creado', 'usuario_actualizado', 'rol_asignado', 'rol_revocado',
    'catalogo_creado', 'catalogo_actualizado', 'activo_creado', 'activo_actualizado',
    'movimiento_asignacion', 'movimiento_devolucion', 'movimiento_traslado',
    'movimiento_confirmacion', 'movimiento_mantenimiento', 'movimiento_cierre',
    'movimiento_baja', 'propuesta_creada', 'propuesta_actualizada',
    'propuesta_revisada', 'propuesta_aprobada', 'propuesta_rechazada',
    'propuesta_duplicada', 'propuesta_vinculada', 'propuesta_forzada',
    'licencia_creada', 'licencia_actualizada', 'licencia_asignada',
    'licencia_liberada', 'documento_registrado', 'documento_procesado',
    'documento_error', 'documento_reintento'
));

GRANT SELECT, INSERT, UPDATE ON documentos TO inventario_app;
REVOKE DELETE, TRUNCATE ON documentos FROM inventario_app;

CREATE FUNCTION fn_documentos_conservar() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Los documentos y su trazabilidad se conservan'
            USING ERRCODE = '23514';
    END IF;
    IF OLD.id <> NEW.id OR OLD.tipo <> NEW.tipo OR OLD.fuente <> NEW.fuente OR
       OLD.clave_fuente <> NEW.clave_fuente OR OLD.nombre <> NEW.nombre OR
       OLD.mime_type <> NEW.mime_type OR OLD.sha256 <> NEW.sha256 OR
       OLD.tamanio_bytes <> NEW.tamanio_bytes OR
       OLD.registrado_por <> NEW.registrado_por OR OLD.creado_en <> NEW.creado_en THEN
        RAISE EXCEPTION 'Los metadatos de origen del documento son inmutables'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER trg_documentos_conservar BEFORE UPDATE OR DELETE ON documentos
FOR EACH ROW EXECUTE FUNCTION fn_documentos_conservar();
"""


def upgrade() -> None:
    op.execute(_DDL)


def downgrade() -> None:
    raise RuntimeError("Los documentos y su auditoria se conservan; downgrade no permitido")
