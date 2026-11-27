"""Movimientos atomicos y persistencia B3. Revision siguiente a 0003."""

from alembic import op

revision = "0004_movimientos"
down_revision = "0003_activos_contadores"
branch_labels = None
depends_on = None

_DDL = """
CREATE TABLE asignaciones (
	id UUID NOT NULL,
	activo_id UUID NOT NULL,
	empleado_id UUID NOT NULL,
	ubicacion_id UUID NOT NULL,
	asignado_por UUID NOT NULL,
	asignada_en TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	devuelta_en TIMESTAMP WITH TIME ZONE,
	devuelto_por UUID,
	observaciones TEXT NOT NULL,
	CONSTRAINT pk_asignaciones PRIMARY KEY (id),
	CONSTRAINT uq_asignaciones_id UNIQUE (id, activo_id),
	CONSTRAINT ck_asignaciones_fechas CHECK (devuelta_en IS NULL OR devuelta_en >= asignada_en),
	CONSTRAINT ck_asignaciones_devolucion CHECK ((devuelta_en IS NULL) = (devuelto_por IS NULL)),
	CONSTRAINT fk_asignaciones_activo_id_activos FOREIGN KEY(activo_id) REFERENCES activos (id) ON DELETE RESTRICT,
	CONSTRAINT fk_asignaciones_empleado_id_empleados FOREIGN KEY(empleado_id) REFERENCES empleados (id) ON DELETE RESTRICT,
	CONSTRAINT fk_asignaciones_ubicacion_id_ubicaciones FOREIGN KEY(ubicacion_id) REFERENCES ubicaciones (id) ON DELETE RESTRICT,
	CONSTRAINT fk_asignaciones_asignado_por_usuarios FOREIGN KEY(asignado_por) REFERENCES usuarios (id) ON DELETE RESTRICT,
	CONSTRAINT fk_asignaciones_devuelto_por_usuarios FOREIGN KEY(devuelto_por) REFERENCES usuarios (id) ON DELETE RESTRICT
)

;
CREATE UNIQUE INDEX ux_asignacion_activa ON asignaciones (activo_id) WHERE devuelta_en IS NULL;

CREATE TABLE traslados (
	id UUID NOT NULL,
	activo_id UUID NOT NULL,
	ubicacion_origen_id UUID NOT NULL,
	ubicacion_destino_id UUID NOT NULL,
	estado TEXT NOT NULL,
	estado_activo_previo TEXT NOT NULL,
	solicitado_por UUID NOT NULL,
	solicitado_en TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	confirmado_por UUID,
	confirmado_en TIMESTAMP WITH TIME ZONE,
	observacion TEXT NOT NULL,
	CONSTRAINT pk_traslados PRIMARY KEY (id),
	CONSTRAINT uq_traslados_id UNIQUE (id, activo_id),
	CONSTRAINT ck_traslados_estado CHECK (estado IN ('abierto','confirmado')),
	CONSTRAINT ck_traslados_previo CHECK (estado_activo_previo = 'disponible'),
	CONSTRAINT ck_traslados_destino CHECK (ubicacion_origen_id <> ubicacion_destino_id),
	CONSTRAINT ck_traslados_confirmacion CHECK ((estado = 'confirmado') = (confirmado_en IS NOT NULL)),
	CONSTRAINT ck_traslados_actor CHECK ((confirmado_en IS NULL) = (confirmado_por IS NULL)),
	CONSTRAINT ck_traslados_fechas CHECK (confirmado_en IS NULL OR confirmado_en >= solicitado_en),
	CONSTRAINT fk_traslados_activo_id_activos FOREIGN KEY(activo_id) REFERENCES activos (id) ON DELETE RESTRICT,
	CONSTRAINT fk_traslados_ubicacion_origen_id_ubicaciones FOREIGN KEY(ubicacion_origen_id) REFERENCES ubicaciones (id) ON DELETE RESTRICT,
	CONSTRAINT fk_traslados_ubicacion_destino_id_ubicaciones FOREIGN KEY(ubicacion_destino_id) REFERENCES ubicaciones (id) ON DELETE RESTRICT,
	CONSTRAINT fk_traslados_solicitado_por_usuarios FOREIGN KEY(solicitado_por) REFERENCES usuarios (id) ON DELETE RESTRICT,
	CONSTRAINT fk_traslados_confirmado_por_usuarios FOREIGN KEY(confirmado_por) REFERENCES usuarios (id) ON DELETE RESTRICT
)

;
CREATE UNIQUE INDEX ux_traslado_abierto ON traslados (activo_id) WHERE estado = 'abierto';

CREATE TABLE mantenimientos (
	id UUID NOT NULL,
	activo_id UUID NOT NULL,
	tipo TEXT NOT NULL,
	descripcion TEXT NOT NULL,
	estado TEXT NOT NULL,
	estado_activo_previo TEXT NOT NULL,
	fecha_inicio TIMESTAMP WITH TIME ZONE NOT NULL,
	fecha_cierre TIMESTAMP WITH TIME ZONE,
	proveedor TEXT,
	tecnico TEXT,
	costo NUMERIC(14, 2) NOT NULL,
	proximo_mantenimiento DATE,
	referencia_documental TEXT,
	creado_por UUID NOT NULL,
	cerrado_por UUID,
	creado_en TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	actualizado_en TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	CONSTRAINT pk_mantenimientos PRIMARY KEY (id),
	CONSTRAINT uq_mantenimientos_id UNIQUE (id, activo_id),
	CONSTRAINT ck_mantenimientos_tipo CHECK (tipo IN ('preventivo','correctivo')),
	CONSTRAINT ck_mantenimientos_estado CHECK (estado IN ('abierto','cerrado')),
	CONSTRAINT ck_mantenimientos_previo CHECK (estado_activo_previo IN ('disponible','asignado')),
	CONSTRAINT ck_mantenimientos_cierre CHECK ((estado = 'cerrado') = (fecha_cierre IS NOT NULL)),
	CONSTRAINT ck_mantenimientos_actor CHECK ((fecha_cierre IS NULL) = (cerrado_por IS NULL)),
	CONSTRAINT ck_mantenimientos_fechas CHECK (fecha_cierre IS NULL OR fecha_cierre >= fecha_inicio),
	CONSTRAINT ck_mantenimientos_costo CHECK (costo >= 0),
	CONSTRAINT ck_mantenimientos_responsable CHECK (coalesce(btrim(proveedor), '') <> '' OR coalesce(btrim(tecnico), '') <> ''),
	CONSTRAINT ck_mantenimientos_descripcion CHECK (btrim(descripcion) <> ''),
	CONSTRAINT fk_mantenimientos_activo_id_activos FOREIGN KEY(activo_id) REFERENCES activos (id) ON DELETE RESTRICT,
	CONSTRAINT fk_mantenimientos_creado_por_usuarios FOREIGN KEY(creado_por) REFERENCES usuarios (id) ON DELETE RESTRICT,
	CONSTRAINT fk_mantenimientos_cerrado_por_usuarios FOREIGN KEY(cerrado_por) REFERENCES usuarios (id) ON DELETE RESTRICT
)

;
CREATE UNIQUE INDEX ux_mantenimiento_abierto ON mantenimientos (activo_id) WHERE estado = 'abierto';

CREATE TABLE bajas (
	id UUID NOT NULL,
	activo_id UUID NOT NULL,
	motivo TEXT NOT NULL,
	fecha_baja DATE NOT NULL,
	autorizada_por UUID NOT NULL,
	registrada_en TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	CONSTRAINT pk_bajas PRIMARY KEY (id),
	CONSTRAINT uq_bajas_id UNIQUE (id, activo_id),
	CONSTRAINT uq_bajas_activo_id UNIQUE (activo_id),
	CONSTRAINT ck_bajas_motivo CHECK (btrim(motivo) <> ''),
	CONSTRAINT fk_bajas_activo_id_activos FOREIGN KEY(activo_id) REFERENCES activos (id) ON DELETE RESTRICT,
	CONSTRAINT fk_bajas_autorizada_por_usuarios FOREIGN KEY(autorizada_por) REFERENCES usuarios (id) ON DELETE RESTRICT
)

;


CREATE TABLE movimientos (
	id UUID NOT NULL,
	activo_id UUID NOT NULL,
	tipo TEXT NOT NULL,
	estado_anterior TEXT NOT NULL,
	estado_nuevo TEXT NOT NULL,
	ocurrido_en TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	actor_id UUID NOT NULL,
	observacion TEXT NOT NULL,
	ubicacion_origen_id UUID,
	ubicacion_destino_id UUID,
	asignacion_id UUID,
	traslado_id UUID,
	mantenimiento_id UUID,
	baja_id UUID,
	CONSTRAINT pk_movimientos PRIMARY KEY (id),
	CONSTRAINT ck_movimientos_tipo CHECK (tipo IN ('asignacion','devolucion','traslado','mantenimiento','baja')),
	CONSTRAINT ck_movimientos_estados CHECK (estado_anterior IN ('disponible','asignado','en traslado','en mantenimiento','de baja') AND estado_nuevo IN ('disponible','asignado','en traslado','en mantenimiento','de baja')),
	CONSTRAINT ck_movimientos_observacion CHECK (btrim(observacion) <> ''),
	CONSTRAINT ck_movimientos_referencia CHECK ((tipo IN ('asignacion','devolucion') AND asignacion_id IS NOT NULL AND traslado_id IS NULL AND mantenimiento_id IS NULL AND baja_id IS NULL) OR (tipo = 'traslado' AND traslado_id IS NOT NULL AND asignacion_id IS NULL AND mantenimiento_id IS NULL AND baja_id IS NULL AND ubicacion_origen_id IS NOT NULL AND ubicacion_destino_id IS NOT NULL AND ubicacion_origen_id <> ubicacion_destino_id) OR (tipo = 'mantenimiento' AND mantenimiento_id IS NOT NULL AND asignacion_id IS NULL AND traslado_id IS NULL AND baja_id IS NULL) OR (tipo = 'baja' AND baja_id IS NOT NULL AND asignacion_id IS NULL AND traslado_id IS NULL AND mantenimiento_id IS NULL)),
	CONSTRAINT fk_movimientos_asignacion_id_asignaciones FOREIGN KEY(asignacion_id, activo_id) REFERENCES asignaciones (id, activo_id) ON DELETE RESTRICT,
	CONSTRAINT fk_movimientos_traslado_id_traslados FOREIGN KEY(traslado_id, activo_id) REFERENCES traslados (id, activo_id) ON DELETE RESTRICT,
	CONSTRAINT fk_movimientos_mantenimiento_id_mantenimientos FOREIGN KEY(mantenimiento_id, activo_id) REFERENCES mantenimientos (id, activo_id) ON DELETE RESTRICT,
	CONSTRAINT fk_movimientos_baja_id_bajas FOREIGN KEY(baja_id, activo_id) REFERENCES bajas (id, activo_id) ON DELETE RESTRICT,
	CONSTRAINT fk_movimientos_activo_id_activos FOREIGN KEY(activo_id) REFERENCES activos (id) ON DELETE RESTRICT,
	CONSTRAINT fk_movimientos_actor_id_usuarios FOREIGN KEY(actor_id) REFERENCES usuarios (id) ON DELETE RESTRICT,
	CONSTRAINT fk_movimientos_ubicacion_origen_id_ubicaciones FOREIGN KEY(ubicacion_origen_id) REFERENCES ubicaciones (id) ON DELETE RESTRICT,
	CONSTRAINT fk_movimientos_ubicacion_destino_id_ubicaciones FOREIGN KEY(ubicacion_destino_id) REFERENCES ubicaciones (id) ON DELETE RESTRICT
)

;
CREATE INDEX ix_movimientos_activo_fecha ON movimientos (activo_id, ocurrido_en, id);
ALTER TABLE audit_logs DROP CONSTRAINT ck_audit_logs_accion;
ALTER TABLE audit_logs ADD CONSTRAINT ck_audit_logs_accion CHECK (accion IN ('login_exitoso', 'login_fallido', 'logout', 'refresh_rotado', 'usuario_creado', 'usuario_actualizado', 'rol_asignado', 'rol_revocado', 'catalogo_creado', 'catalogo_actualizado', 'activo_creado', 'activo_actualizado', 'movimiento_asignacion', 'movimiento_devolucion', 'movimiento_traslado', 'movimiento_confirmacion', 'movimiento_mantenimiento', 'movimiento_cierre', 'movimiento_baja'));
GRANT SELECT, INSERT, UPDATE ON asignaciones, traslados, mantenimientos, bajas, movimientos TO inventario_app;
REVOKE DELETE ON asignaciones, traslados, mantenimientos, bajas, movimientos FROM inventario_app;
CREATE FUNCTION fn_movimientos_inmutables() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'El historial de movimientos es inmutable' USING ERRCODE = '23514';
END; $$;
CREATE TRIGGER trg_movimientos_inmutables BEFORE UPDATE OR DELETE ON movimientos
FOR EACH ROW EXECUTE FUNCTION fn_movimientos_inmutables();
CREATE FUNCTION fn_activos_baja_definitiva() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.estado = 'de baja' AND NEW.estado IS DISTINCT FROM OLD.estado THEN
        RAISE EXCEPTION 'La baja es definitiva' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER trg_activos_baja_definitiva BEFORE UPDATE ON activos
FOR EACH ROW EXECUTE FUNCTION fn_activos_baja_definitiva();

ALTER TABLE asignaciones ADD CONSTRAINT ck_asignaciones_observaciones_longitud CHECK (char_length(observaciones) <= 4000);
ALTER TABLE traslados ADD CONSTRAINT ck_traslados_observacion_longitud CHECK (char_length(observacion) <= 4000);
ALTER TABLE mantenimientos ADD CONSTRAINT ck_mantenimientos_descripcion_longitud CHECK (char_length(descripcion) <= 4000);
ALTER TABLE mantenimientos ADD CONSTRAINT ck_mantenimientos_referencia_documental_longitud CHECK (char_length(referencia_documental) <= 4000);
ALTER TABLE bajas ADD CONSTRAINT ck_bajas_motivo_longitud CHECK (char_length(motivo) <= 4000);
ALTER TABLE movimientos ADD CONSTRAINT ck_movimientos_observacion_longitud CHECK (char_length(observacion) <= 4000);
ALTER TABLE mantenimientos ADD CONSTRAINT ck_mantenimientos_proveedor_longitud CHECK (char_length(proveedor) <= 255);
ALTER TABLE mantenimientos ADD CONSTRAINT ck_mantenimientos_tecnico_longitud CHECK (char_length(tecnico) <= 255);
"""


def upgrade():
    op.execute(_DDL)


def downgrade():
    raise RuntimeError("B3 conserva historia; downgrade destructivo no permitido")
