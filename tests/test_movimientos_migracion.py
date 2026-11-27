"""Migracion B3 incremental/vacia, permisos, checks y preservacion del historial."""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from tests.test_activos_migracion import (
    _base_aislada,
    _ejecutar_alembic,
    _insertar_activo_minimo,
    _sembrar_catalogo_base,
)

TABLAS_B3 = {"asignaciones", "traslados", "mantenimientos", "bajas", "movimientos"}


@pytest.mark.parametrize("revision", ["base", "0003_activos_contadores"])
def test_migracion_b3_vacia_e_incremental(revision):
    with _base_aislada(revision) as (_, app_url, mig_url):
        motor = create_engine(mig_url)
        try:
            anterior = None
            if revision != "base":
                with motor.begin() as conn:
                    catalogo = _sembrar_catalogo_base(conn)
                    anterior = _insertar_activo_minimo(
                        conn,
                        categoria_id=catalogo["categoria"],
                        ubicacion_id=catalogo["ubicacion"],
                        creado_por=catalogo["usuario"],
                    )
                    conn.execute(
                        text(
                            "INSERT INTO audit_logs (accion, entidad_tipo, entidad_id) "
                            "VALUES ('activo_creado','activo',:id)"
                        ),
                        {"id": anterior},
                    )
            resultado = _ejecutar_alembic(["upgrade", "0004_movimientos"], app_url, mig_url)
            assert resultado.returncode == 0, resultado.stderr
            with motor.connect() as conn:
                assert (
                    conn.scalar(text("SELECT version_num FROM alembic_version"))
                    == "0004_movimientos"
                )
                assert set(inspect(conn).get_table_names()) >= TABLAS_B3
                if anterior:
                    assert (
                        conn.scalar(
                            text("SELECT estado FROM activos WHERE id=:id"), {"id": anterior}
                        )
                        == "disponible"
                    )
                    assert (
                        conn.scalar(
                            text("SELECT count(*) FROM audit_logs WHERE entidad_id=:id"),
                            {"id": anterior},
                        )
                        == 1
                    )
                for tabla in TABLAS_B3:
                    for permiso in ("SELECT", "INSERT", "UPDATE"):
                        assert conn.scalar(
                            text("SELECT has_table_privilege('inventario_app', :tabla, :permiso)"),
                            {"tabla": tabla, "permiso": permiso},
                        )
                    for permiso in ("DELETE", "TRUNCATE"):
                        assert not conn.scalar(
                            text("SELECT has_table_privilege('inventario_app', :tabla, :permiso)"),
                            {"tabla": tabla, "permiso": permiso},
                        )
                indices = {
                    fila[0]: fila[1]
                    for fila in conn.execute(
                        text("SELECT indexname, indexdef FROM pg_indexes WHERE schemaname='public'")
                    )
                }
                for indice in (
                    "ux_asignacion_activa",
                    "ux_traslado_abierto",
                    "ux_mantenimiento_abierto",
                ):
                    assert "UNIQUE" in indices[indice] and "WHERE" in indices[indice]
                for tabla in ("asignaciones", "traslados", "mantenimientos", "bajas"):
                    fks = inspect(conn).get_foreign_keys(tabla)
                    assert fks and all(f["options"]["ondelete"] == "RESTRICT" for f in fks)
                fks = inspect(conn).get_foreign_keys("movimientos")
                assert sum(len(f["constrained_columns"]) == 2 for f in fks) == 4
        finally:
            motor.dispose()


def test_traslado_solo_persiste_con_estado_previo_disponible():
    from app.models.movimiento import Traslado

    restriccion = next(c for c in Traslado.__table__.constraints if c.name == "ck_traslados_previo")
    assert str(restriccion.sqltext) == "estado_activo_previo = 'disponible'"

    with _base_aislada("head") as (_, _, mig_url):
        motor = create_engine(mig_url)
        try:
            with motor.begin() as conn:
                catalogo = _sembrar_catalogo_base(conn)
                activo = _insertar_activo_minimo(
                    conn,
                    categoria_id=catalogo["categoria"],
                    ubicacion_id=catalogo["ubicacion"],
                    creado_por=catalogo["usuario"],
                )
                destino = conn.scalar(
                    text(
                        "INSERT INTO ubicaciones (id, area_id, codigo, nombre) "
                        "VALUES (gen_random_uuid(), :area, 'DESTINO', 'Destino') RETURNING id"
                    ),
                    {"area": catalogo["area"]},
                )
                insertar = text(
                    "INSERT INTO traslados (id, activo_id, ubicacion_origen_id, "
                    "ubicacion_destino_id, estado, estado_activo_previo, solicitado_por, "
                    "observacion) VALUES (gen_random_uuid(), :activo, :origen, :destino, "
                    "'abierto', :previo, :actor, 'Prueba politica A')"
                )
                parametros = {
                    "activo": activo,
                    "origen": catalogo["ubicacion"],
                    "destino": destino,
                    "actor": catalogo["usuario"],
                    "previo": "asignado",
                }
                with pytest.raises(IntegrityError) as error, conn.begin_nested():
                    conn.execute(insertar, parametros)
                assert error.value.orig.sqlstate == "23514"
                assert error.value.orig.diag.constraint_name == "ck_traslados_previo"
                assert conn.scalar(text("SELECT count(*) FROM traslados")) == 0

                conn.execute(insertar, {**parametros, "previo": "disponible"})
                assert (
                    conn.scalar(text("SELECT estado_activo_previo FROM traslados")) == "disponible"
                )
        finally:
            motor.dispose()
