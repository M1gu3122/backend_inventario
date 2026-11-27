"""Referenciar documentos de SharePoint sin subir ni duplicar archivos."""

from alembic import op

revision = "0009_documentos_sharepoint"
down_revision = "0008_documentos_ocr"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE documentos ADD COLUMN enlace VARCHAR(2048);
        ALTER TABLE documentos DROP CONSTRAINT ck_documentos_fuente;
        ALTER TABLE documentos ADD CONSTRAINT ck_documentos_fuente
            CHECK (fuente IN ('local','sharepoint'));
        ALTER TABLE documentos ADD CONSTRAINT ck_documentos_enlace_fuente CHECK (
            (fuente = 'local' AND enlace IS NULL) OR
            (fuente = 'sharepoint' AND enlace IS NOT NULL AND
             btrim(enlace) <> '' AND enlace LIKE 'https://%')
        );
        CREATE OR REPLACE FUNCTION fn_documentos_conservar()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Los documentos y su trazabilidad se conservan'
                    USING ERRCODE = '23514';
            END IF;
            IF OLD.id <> NEW.id OR OLD.tipo <> NEW.tipo OR OLD.fuente <> NEW.fuente OR
               OLD.clave_fuente <> NEW.clave_fuente OR OLD.enlace IS DISTINCT FROM NEW.enlace OR
               OLD.nombre <> NEW.nombre OR OLD.mime_type <> NEW.mime_type OR
               OLD.sha256 <> NEW.sha256 OR OLD.tamanio_bytes <> NEW.tamanio_bytes OR
               OLD.registrado_por <> NEW.registrado_por OR OLD.creado_en <> NEW.creado_en THEN
                RAISE EXCEPTION 'Los metadatos de origen del documento son inmutables'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END; $$;
        """
    )


def downgrade() -> None:
    raise RuntimeError("Los documentos y sus referencias se conservan; downgrade no permitido")
