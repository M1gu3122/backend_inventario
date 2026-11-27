"""Migracion desde vacio y B3 preserva datos y privilegios."""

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


@pytest.mark.parametrize("revision", ["base", "0004_movimientos"])
def test_migracion_propuestas_vacia_incremental_y_checks(revision):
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
            resultado = _ejecutar_alembic(["upgrade", "head"], app_url, mig_url)
            assert resultado.returncode == 0, resultado.stderr
            with motor.begin() as conn:
                version = conn.scalar(text("SELECT version_num FROM alembic_version"))
                assert version == "0009_documentos_sharepoint"
                assert "propuestas" in inspect(conn).get_table_names()
                assert not any("lote" in t for t in inspect(conn).get_table_names())
                if anterior:
                    estado = conn.scalar(
                        text("SELECT estado FROM activos WHERE id=:id"), {"id": anterior}
                    )
                    assert estado == "disponible"
                    cantidad = conn.scalar(
                        text("SELECT count(*) FROM audit_logs WHERE entidad_id=:id"),
                        {"id": anterior},
                    )
                    assert cantidad == 1
                else:
                    catalogo = _sembrar_catalogo_base(conn)
                for permiso in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE"):
                    concedido = conn.scalar(
                        text("SELECT has_table_privilege('inventario_app','propuestas',:p)"),
                        {"p": permiso},
                    )
                    assert concedido == (permiso in {"SELECT", "INSERT", "UPDATE"})
                fks = inspect(conn).get_foreign_keys("propuestas")
                assert all(fk["options"]["ondelete"] == "RESTRICT" for fk in fks)
                insertar = text(
                    "INSERT INTO propuestas (id, creado_por, datos, estado) "
                    "VALUES (gen_random_uuid(), :actor, '{}'::jsonb, :estado) RETURNING id"
                )
                for estado in ["desconocida", "aprobada", "rechazada"]:
                    with pytest.raises(IntegrityError), conn.begin_nested():
                        conn.execute(insertar, {"actor": catalogo["usuario"], "estado": estado})
                pid = conn.scalar(insertar, {"actor": catalogo["usuario"], "estado": "pendiente"})
                for cambio in ["forzado=true", "origen='ocr'"]:
                    with pytest.raises(IntegrityError), conn.begin_nested():
                        conn.execute(
                            text("UPDATE propuestas SET " + cambio + " WHERE id=:id"),  # noqa: S608
                            {"id": pid},
                        )
                conn.execute(
                    text("UPDATE propuestas SET estado='duplicada' WHERE id=:id"), {"id": pid}
                )
                with pytest.raises(IntegrityError), conn.begin_nested():
                    conn.execute(
                        text("UPDATE propuestas SET estado='pendiente' WHERE id=:id"), {"id": pid}
                    )
                conn.execute(
                    text("UPDATE propuestas SET estado='en_revision' WHERE id=:id"), {"id": pid}
                )
                conn.execute(
                    text(
                        "UPDATE propuestas SET estado='rechazada', revisado_por=:actor, "
                        "revisado_en=now(), motivo_rechazo='Datos incorrectos' WHERE id=:id"
                    ),
                    {"actor": catalogo["usuario"], "id": pid},
                )
                with pytest.raises(IntegrityError), conn.begin_nested():
                    conn.execute(text("UPDATE propuestas SET datos='{}' WHERE id=:id"), {"id": pid})
        finally:
            motor.dispose()
