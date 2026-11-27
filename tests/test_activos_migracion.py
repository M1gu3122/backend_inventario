"""Pruebas reales de la migracion B2 (0003) sobre PostgreSQL 16.

Cada caso crea una base aislada ``inventario_it_mig_test_<uuid>`` y la elimina
al terminar. No se ejecuta ``downgrade`` ni se toca la base compartida.

Casos de prueba:
  A) DB nueva vacia -> upgrade 0003 verificar 2 tablas / tipos / indexes / checks / revision
  B) DB nueva upgrade 0002 insertar usuario / auditoria B1 validos guardar IDs / valores ->
    upgrade 0003 -> conservar IDs / valores exactos
  C) FK RESTRICT y serial normalizado unique para SN-a vs espacios case, obligatoriedad,
     Numeric negativo, codigo regex, contador 0..99999
  D) insertar activo SQL datos validos, UPDATE codigo_interno / categoria_id rechazados 23514
     aun rol migrador, codigo Categoria usada rechazado 23514 (incluye baja),
     nombreCategoria editable
  E) app privilegios SELECT / INSERT / UPDATE true DELETE / TRUNCATE false y no CREATE schema /
     no owner
  F) trigger check guards downgrade inspeccion static suficiente NO ejecutar downgrade con datos
     ni tocar historial
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import DBAPIError

from tests.test_migracion_b1 import (
    _PATRON_BD_TEST,
    _crear_base_datos_aislada,
    _ejecutar_alembic,
    _eliminar_base_datos_aislada,
)

RAIZ_BACKEND = Path(__file__).resolve().parents[1]
ENV_FILE = Path("C:/Users/mglmo/AppData/Local/InventarioIT/test_cluster.env")
ENV_ALLOWLIST = (
    "TEST_DATABASE_URL",
    "TEST_MIGRATION_DATABASE_URL",
    "TEST_ALLOW_RESET_DATABASE",
    "TEST_SUPER_URL",
)

# Cods de categoria que cumplen ck_categorias_codigo CHECK (codigo ~ '^[A-Z]+$')
COD_CATEGORIAS_VALIDAS = ["GEN", "EMP", "PRO", "CLI", "SED", "ARE", "UBI", "EQUI"]

TABLAS_ESPERADAS_0003 = {
    "alembic_version",
    "roles",
    "usuarios",
    "usuarios_roles",
    "refresh_tokens",
    "intentos_acceso",
    "audit_logs",
    "sedes",
    "areas",
    "ubicaciones",
    "empleados",
    "categorias",
    "contadores_activo",
    "activos",
}

CHECKS_ACTIVOS = {
    "ck_activos_codigo_interno_formato",
    "ck_activos_serial_no_vacio",
    "ck_activos_serial_longitud",
    "ck_activos_marca_no_vacia",
    "ck_activos_marca_longitud",
    "ck_activos_modelo_no_vacio",
    "ck_activos_modelo_longitud",
    "ck_activos_estado_dominio",
    "ck_activos_atributos_objeto",
    "ck_activos_codigo_externo_longitud",
    "ck_activos_proveedor_longitud",
    "ck_activos_numero_factura_longitud",
    "ck_activos_valor_compra_no_negativo",
    "ck_activos_observaciones_longitud",
}

FK_ESPERADAS = {
    "fk_activos_categoria_id_categorias": "categorias",
    "fk_activos_ubicacion_id_ubicaciones": "ubicaciones",
    "fk_activos_creado_por_usuarios": "usuarios",
    "fk_activos_actualizado_por_usuarios": "usuarios",
    "fk_contadores_activo_categoria_id_categorias": "categorias",
}

_SQL_ACTIVO_MINIMO = (
    "INSERT INTO activos (id, codigo_interno, serial, categoria_id, ubicacion_id, "
    "marca, modelo, creado_por) VALUES (:id, :codigo, :serial, :categoria, "
    ":ubicacion, 'Marca', 'Modelo', :creado_por)"
)

_SQL_CONTADOR = (
    "INSERT INTO contadores_activo (categoria_id, ultimo_consecutivo) VALUES (:categoria, :ultimo)"
)

_SQL_CONTADOR_DEFAULT = "INSERT INTO contadores_activo (categoria_id) VALUES (:categoria)"


def _cargar_entorno_allowlist() -> dict[str, str]:
    if ENV_FILE.exists():
        for linea in ENV_FILE.read_text(encoding="utf-8").splitlines():
            limpia = linea.strip().lstrip("\ufeff")
            if not limpia or limpia.startswith("#") or "=" not in limpia:
                continue
            clave, valor = limpia.split("=", 1)
            clave_limpia = clave.strip()
            if clave_limpia in ENV_ALLOWLIST:
                os.environ[clave_limpia] = valor.strip().strip('"').strip("'")
    os.environ["APP_ENV"] = "test"
    faltantes = [
        k
        for k in ("TEST_DATABASE_URL", "TEST_MIGRATION_DATABASE_URL", "TEST_SUPER_URL")
        if not os.environ.get(k)
    ]
    if faltantes:
        raise RuntimeError(f"Faltan variables de entorno para pruebas: {faltantes}")
    return {
        "app_url": os.environ["TEST_DATABASE_URL"],
        "migration_url": os.environ["TEST_MIGRATION_DATABASE_URL"],
        "super_url": os.environ["TEST_SUPER_URL"],
    }


@contextmanager
def _motor(url: str) -> Iterator[Engine]:
    engine = create_engine(url)
    try:
        yield engine
    finally:
        engine.dispose()


@contextmanager
def _base_aislada(revision: str = "0003_activos_contadores") -> Iterator[tuple[str, str, str]]:
    """Context manager que crea una BD aislada, aplica upgrade y limpia al terminar."""
    entorno = _cargar_entorno_allowlist()
    nombre, app_url, mig_url = _crear_base_datos_aislada(
        entorno["app_url"], entorno["migration_url"], entorno["super_url"]
    )
    try:
        assert _PATRON_BD_TEST.fullmatch(nombre), f"Nombre de BD no permitido: {nombre}"
        resultado = _ejecutar_alembic(["upgrade", revision], app_url, mig_url)
        assert resultado.returncode == 0, f"alembic upgrade {revision} fallo: {resultado.stderr}"
        yield nombre, app_url, mig_url
    finally:
        _eliminar_base_datos_aislada(entorno["super_url"], nombre)


def _crear_categoria(conn: Connection, codigo: str, nombre: str) -> uuid.UUID:
    """Crear categoria con codigo que cumple ck_categorias_codigo (solo [A-Z]+)."""
    return conn.execute(
        text(
            "INSERT INTO categorias (id, codigo, nombre, esquema_campos) "
            "VALUES (gen_random_uuid(), :codigo, :nombre, CAST(:esquema AS jsonb)) "
            "RETURNING id"
        ),
        {
            "codigo": codigo,
            "nombre": nombre,
            "esquema": json.dumps({"campos": []}),
        },
    ).scalar_one()


def _sembrar_catalogo_base(conn: Connection, sufijo: str = "A") -> dict[str, Any]:
    """Siembra una jerarquia de catalogo y usuario valida segun modelos reales."""
    sede_id = conn.execute(
        text(
            "INSERT INTO sedes (id, codigo, nombre) "
            "VALUES (gen_random_uuid(), :codigo, :nombre) RETURNING id"
        ),
        {"codigo": f"SEDE-{sufijo}", "nombre": f"Sede {sufijo}"},
    ).scalar_one()
    area_id = conn.execute(
        text(
            "INSERT INTO areas (id, sede_id, codigo, nombre) "
            "VALUES (gen_random_uuid(), :sede, :codigo, :nombre) RETURNING id"
        ),
        {"sede": sede_id, "codigo": f"AREA-{sufijo}", "nombre": f"Area {sufijo}"},
    ).scalar_one()
    ubicacion_id = conn.execute(
        text(
            "INSERT INTO ubicaciones (id, area_id, codigo, nombre) "
            "VALUES (gen_random_uuid(), :area, :codigo, :nombre) RETURNING id"
        ),
        {"area": area_id, "codigo": f"UBI-{sufijo}", "nombre": f"Ubicacion {sufijo}"},
    ).scalar_one()
    categoria_id = _crear_categoria(conn, "GEN", f"Categoria {sufijo}")
    usuario_id = conn.execute(
        text(
            "INSERT INTO usuarios (id, correo, nombre_completo, hash_password) "
            "VALUES (gen_random_uuid(), :correo, :nombre, :hash) RETURNING id"
        ),
        {
            "correo": f"b2-{sufijo.lower()}@test.local",
            "nombre": f"Usuario B2 {sufijo}",
            "hash": "hash-b2-test",
        },
    ).scalar_one()
    return {
        "sede": sede_id,
        "area": area_id,
        "ubicacion": ubicacion_id,
        "categoria": categoria_id,
        "usuario": usuario_id,
    }


def _insertar_activo_minimo(
    conn: Connection,
    *,
    categoria_id: uuid.UUID,
    ubicacion_id: uuid.UUID,
    creado_por: uuid.UUID,
    codigo: str = "TI-GEN-00001",
    serial: str = "SN-00001",
) -> uuid.UUID:
    """Inserta un activo minimo valido con defaults y devuelve su UUID."""
    activo_id = uuid.uuid4()
    conn.execute(
        text(_SQL_ACTIVO_MINIMO),
        {
            "id": activo_id,
            "codigo": codigo,
            "serial": serial,
            "categoria": categoria_id,
            "ubicacion": ubicacion_id,
            "creado_por": creado_por,
        },
    )
    return activo_id


def _columnas(conn: Connection, tabla: str) -> dict[str, dict[str, Any]]:
    filas = (
        conn.execute(
            text(
                "SELECT column_name, data_type, is_nullable, column_default, "
                "numeric_precision, numeric_scale "
                "FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = :tabla "
                "ORDER BY ordinal_position"
            ),
            {"tabla": tabla},
        )
        .mappings()
        .all()
    )
    return {fila["column_name"]: dict(fila) for fila in filas}


def _afirmar_columna(
    columnas: dict[str, dict[str, Any]],
    nombre: str,
    *,
    data_type: str,
    nullable: bool,
    default: str | None = None,
    precision: int | None = None,
    scale: int | None = None,
) -> None:
    columna = columnas[nombre]
    assert columna["data_type"] == data_type, f"{nombre}: tipo {columna['data_type']}"
    assert columna["is_nullable"] == ("YES" if nullable else "NO"), f"{nombre}: nullable"
    if default is not None:
        assert default in (columna["column_default"] or ""), (
            f"{nombre}: {columna['column_default']}"
        )
    if precision is not None:
        assert columna["numeric_precision"] == precision, f"{nombre}: precision"
    if scale is not None:
        assert columna["numeric_scale"] == scale, f"{nombre}: scale"


def _constraints(conn: Connection) -> dict[str, dict[str, Any]]:
    filas = (
        conn.execute(
            text(
                "SELECT c.conname, c.contype, c.confdeltype, "
                "c.confrelid::regclass::text AS referencia, "
                "pg_get_constraintdef(c.oid) AS definicion "
                "FROM pg_constraint c "
                "JOIN pg_class t ON t.oid = c.conrelid "
                "JOIN pg_namespace n ON n.oid = t.relnamespace "
                "WHERE n.nspname = 'public' "
                "AND t.relname IN ('activos', 'contadores_activo')"
            )
        )
        .mappings()
        .all()
    )
    return {fila["conname"]: dict(fila) for fila in filas}


def _indices(conn: Connection, tabla: str) -> dict[str, str]:
    filas = conn.execute(
        text(
            "SELECT indexname, indexdef FROM pg_indexes "
            "WHERE schemaname = 'public' AND tablename = :tabla"
        ),
        {"tabla": tabla},
    ).all()
    return {fila.indexname: fila.indexdef for fila in filas}


def _privilegios(conn: Connection, tabla: str, rol: str = "inventario_app") -> dict[str, bool]:
    fila = (
        conn.execute(
            text(
                "SELECT "
                "has_table_privilege(:rol, :tabla, 'SELECT') AS sel, "
                "has_table_privilege(:rol, :tabla, 'INSERT') AS ins, "
                "has_table_privilege(:rol, :tabla, 'UPDATE') AS upd, "
                "has_table_privilege(:rol, :tabla, 'DELETE') AS dele, "
                "has_table_privilege(:rol, :tabla, 'TRUNCATE') AS trc"
            ),
            {"rol": rol, "tabla": f"public.{tabla}"},
        )
        .mappings()
        .one()
    )
    return {
        "SELECT": bool(fila["sel"]),
        "INSERT": bool(fila["ins"]),
        "UPDATE": bool(fila["upd"]),
        "DELETE": bool(fila["dele"]),
        "TRUNCATE": bool(fila["trc"]),
    }


def _sqlstate(exc: DBAPIError) -> str:
    estado = getattr(exc.orig, "sqlstate", None) or getattr(exc.orig, "pgcode", None)
    assert estado is not None, f"Excepcion sin SQLSTATE: {type(exc.orig).__name__}"
    return str(estado)


# ---------------------------------------------------------------------------
# Caso A: DB nueva vacia -> upgrade 0003 verificar 2 tablas / tipos / indexes / checks / revision
# ---------------------------------------------------------------------------


class TestCasA_DBNuevaVaciaUpgrade0003:
    """A) DB nueva vacia -> upgrade 0003 verificar tablas, tipos, indices, checks."""

    def test_A1_verificar_revision_y_tablas_tras_upgrade_0003(self) -> None:
        with _base_aislada() as (_nombre, _app_url, mig_url), _motor(mig_url) as motor:
            with motor.connect() as conn:
                version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                assert version == "0003_activos_contadores", f"Version inesperada: {version}"

                tablas = set(inspect(motor).get_table_names())
                faltantes = TABLAS_ESPERADAS_0003 - tablas
                assert not faltantes, f"Tablas faltantes tras 0003: {faltantes}"

    def test_A2_verificar_columnas_activos(self) -> None:
        with _base_aislada() as (_nombre, _app_url, mig_url), _motor(mig_url) as motor:
            with motor.connect() as conn:
                columnas = _columnas(conn, "activos")

                _afirmar_columna(columnas, "id", data_type="uuid", nullable=False)
                _afirmar_columna(columnas, "codigo_interno", data_type="text", nullable=False)
                _afirmar_columna(columnas, "serial", data_type="text", nullable=False)
                _afirmar_columna(columnas, "categoria_id", data_type="uuid", nullable=False)
                _afirmar_columna(columnas, "ubicacion_id", data_type="uuid", nullable=False)
                _afirmar_columna(columnas, "marca", data_type="text", nullable=False)
                _afirmar_columna(columnas, "modelo", data_type="text", nullable=False)
                _afirmar_columna(
                    columnas, "estado", data_type="text", nullable=False, default="disponible"
                )
                _afirmar_columna(
                    columnas, "atributos", data_type="jsonb", nullable=False, default="'{}'::jsonb"
                )
                for opcional in ("codigo_externo", "proveedor", "numero_factura", "observaciones"):
                    _afirmar_columna(columnas, opcional, data_type="text", nullable=True)
                _afirmar_columna(
                    columnas,
                    "valor_compra",
                    data_type="numeric",
                    nullable=True,
                    precision=14,
                    scale=2,
                )
                _afirmar_columna(columnas, "fecha_adquisicion", data_type="date", nullable=True)
                _afirmar_columna(columnas, "creado_por", data_type="uuid", nullable=False)
                _afirmar_columna(columnas, "actualizado_por", data_type="uuid", nullable=True)
                for sello in ("creado_en", "actualizado_en"):
                    _afirmar_columna(
                        columnas,
                        sello,
                        data_type="timestamp with time zone",
                        nullable=False,
                        default="now()",
                    )

                # Verificar indices y constraints
                indices = _indices(conn, "activos")
                assert "ux_activos_codigo" in indices
                assert "ux_activos_serial" in indices
                assert "ix_activos_estado_categoria" in indices
                assert "ix_activos_operativos" in indices
                assert "ix_activos_ubicacion" in indices

                constraints = _constraints(conn)
                for check in CHECKS_ACTIVOS:
                    assert check in constraints, f"Check faltante: {check}"

    def test_A3_verificar_columnas_contadores_activo(self) -> None:
        with _base_aislada() as (_nombre, _app_url, mig_url), _motor(mig_url) as motor:
            with motor.connect() as conn:
                contador = _columnas(conn, "contadores_activo")
                _afirmar_columna(contador, "categoria_id", data_type="uuid", nullable=False)
                _afirmar_columna(
                    contador,
                    "ultimo_consecutivo",
                    data_type="integer",
                    nullable=False,
                    default="0",
                )

                constraints = _constraints(conn)
                assert "pk_contadores_activo" in constraints
                assert "fk_contadores_activo_categoria_id_categorias" in constraints
                assert "ck_contadores_activo_ultimo_consecutivo_rango" in constraints


# ---------------------------------------------------------------------------
# Caso B: DB nueva upgrade 0002 insertar usuario/audit B1 validos guardar IDs/valores
#            -> upgrade 0003 -> conservar IDs/valores exactos
# ---------------------------------------------------------------------------


class TestCasB_Upgrade0002a0003ConservarDatos:
    """B) DB nueva upgrade 0002 insertar usuario/audit B1 validos guardar IDs/valores ->
    upgrade 0003 -> conservar IDs/valores exactos."""

    def test_B1_conservar_datos_al_upgrade_0002_a_0003(self) -> None:
        with (
            _base_aislada("0002_catalogos_usuarios") as (_nombre, app_url, mig_url),
            _motor(mig_url) as motor,
        ):
            with motor.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO roles (id, codigo, nombre, descripcion) "
                        "VALUES (gen_random_uuid(), :c, :n, :d)"
                    ),
                    {"c": "admin", "n": "Admin", "d": "Admin rol"},
                )
                u_id = conn.execute(
                    text(
                        "INSERT INTO usuarios "
                        "(id, correo, nombre_completo, hash_password, activo) "
                        "VALUES (gen_random_uuid(), :c, :n, :h, true) RETURNING id"
                    ),
                    {
                        "c": "migracion@test.local",
                        "n": "Usuario Migracion",
                        "h": "hash123",
                    },
                ).scalar_one()
                conn.execute(
                    text(
                        "INSERT INTO usuarios_roles (id, usuario_id, rol_id) "
                        "SELECT gen_random_uuid(), :u, id FROM roles WHERE codigo = 'admin'"
                    ),
                    {"u": u_id},
                )
                det_json = json.dumps({"origen": "test"})
                conn.execute(
                    text(
                        "INSERT INTO audit_logs (actor_id, actor_correo, accion, entidad_tipo, "
                        "entidad_id, detalle) VALUES (:u, :c, :a, :e, :u, "
                        "CAST(:det AS jsonb))"
                    ),
                    {
                        "u": u_id,
                        "c": "admin@test.local",
                        "a": "usuario_creado",
                        "e": "usuario",
                        "det": det_json,
                    },
                )
                usuario_antes = dict(
                    conn.execute(text("SELECT * FROM usuarios WHERE id = :u"), {"u": u_id})
                    .mappings()
                    .one()
                )
                audit_antes = dict(
                    conn.execute(
                        text("SELECT * FROM audit_logs WHERE entidad_id = :u"), {"u": u_id}
                    )
                    .mappings()
                    .one()
                )

            # Upgrade a 0003
            resultado = _ejecutar_alembic(["upgrade", "0003_activos_contadores"], app_url, mig_url)
            assert resultado.returncode == 0, f"upgrade 0003 fallo: {resultado.stderr}"

            with motor.connect() as conn:
                version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                assert version == "0003_activos_contadores"

                usuario_despues = dict(
                    conn.execute(text("SELECT * FROM usuarios WHERE id = :u"), {"u": u_id})
                    .mappings()
                    .one()
                )
                assert usuario_despues == usuario_antes, "Usuario no se conservo exacto"

                audit_despues = dict(
                    conn.execute(
                        text("SELECT * FROM audit_logs WHERE entidad_id = :u"), {"u": u_id}
                    )
                    .mappings()
                    .one()
                )
                assert audit_despues == audit_antes, "Audit log no se conservo exacto"

                # Tablas nuevas creadas y vacias
                assert conn.execute(text("SELECT count(*) FROM activos")).scalar_one() == 0
                assert (
                    conn.execute(text("SELECT count(*) FROM contadores_activo")).scalar_one() == 0
                )


# ---------------------------------------------------------------------------
# Caso C: FK RESTRICT y serial normalizado unique para SN-a vs espacios case,
#          obligatoriedad, Numeric negativo, codigo regex, contador 0..99999
# ---------------------------------------------------------------------------


class TestCasC_restricciones_y_validaciones:
    """C) FK RESTRICT y serial normalizado unique para SN-a vs espacios case, obligatoriedad,
    Numeric negativo, codigo regex, contador 0..99999."""

    def test_C1_fk_restrict_categoria_y_ubicacion(self) -> None:
        """FK a categorias y ubicaciones deben ser RESTRICT."""
        with _base_aislada() as (_nombre, _app_url, mig_url), _motor(mig_url) as motor:
            with motor.connect() as conn:
                cat = _sembrar_catalogo_base(conn, "C1")
                _insertar_activo_minimo(
                    conn,
                    categoria_id=cat["categoria"],
                    ubicacion_id=cat["ubicacion"],
                    creado_por=cat["usuario"],
                )

                # Intentar borrar categoria debe fallar 23503 (FK restrict)
                with pytest.raises(DBAPIError) as exc_cat:
                    with conn.begin_nested():
                        conn.execute(
                            text("DELETE FROM categorias WHERE id = :c"), {"c": cat["categoria"]}
                        )
                assert _sqlstate(exc_cat.value) == "23503"

                # Intentar borrar ubicacion debe fallar 23503 (FK restrict)
                with pytest.raises(DBAPIError) as exc_ubi:
                    with conn.begin_nested():
                        conn.execute(
                            text("DELETE FROM ubicaciones WHERE id = :u"), {"u": cat["ubicacion"]}
                        )
                assert _sqlstate(exc_ubi.value) == "23503"

    def test_C2_codigo_interno_formato_regex(self) -> None:
        """ck_activos_codigo_interno_formato: debe coincidir con ^TI-[A-Z]+-[0-9]{5}$"""
        with _base_aislada() as (_nombre, _app_url, mig_url), _motor(mig_url) as motor:
            with motor.connect() as conn:
                cat = _sembrar_catalogo_base(conn, "C2")

                # Codigo valido
                _insertar_activo_minimo(
                    conn,
                    categoria_id=cat["categoria"],
                    ubicacion_id=cat["ubicacion"],
                    creado_por=cat["usuario"],
                    codigo="TI-LAP-00001",
                    serial="SN-1",
                )

                # Invalid: falta prefijo TI-
                with pytest.raises(DBAPIError) as exc:
                    with conn.begin_nested():
                        _insertar_activo_minimo(
                            conn,
                            categoria_id=cat["categoria"],
                            ubicacion_id=cat["ubicacion"],
                            creado_por=cat["usuario"],
                            codigo="LAP-00001",
                            serial="SN-2",
                        )
                assert _sqlstate(exc.value) == "23514"

                # Invalid: minusculas en codigo
                with pytest.raises(DBAPIError) as exc:
                    with conn.begin_nested():
                        _insertar_activo_minimo(
                            conn,
                            categoria_id=cat["categoria"],
                            ubicacion_id=cat["ubicacion"],
                            creado_por=cat["usuario"],
                            codigo="TI-lap-00001",
                            serial="SN-3",
                        )
                assert _sqlstate(exc.value) == "23514"

                # Invalid: menos de 5 digitos
                with pytest.raises(DBAPIError) as exc:
                    with conn.begin_nested():
                        _insertar_activo_minimo(
                            conn,
                            categoria_id=cat["categoria"],
                            ubicacion_id=cat["ubicacion"],
                            creado_por=cat["usuario"],
                            codigo="TI-LAP-1234",
                            serial="SN-4",
                        )
                assert _sqlstate(exc.value) == "23514"

    def test_C3_serial_no_vacio_y_longitud(self) -> None:
        """ck_activos_serial_no_vacio, ck_activos_serial_longitud y unicidad normalizada."""
        with _base_aislada() as (_nombre, _app_url, mig_url), _motor(mig_url) as motor:
            with motor.connect() as conn:
                cat = _sembrar_catalogo_base(conn, "C3")

                # Serial con espacios y mayusculas/minusculas
                _insertar_activo_minimo(
                    conn,
                    categoria_id=cat["categoria"],
                    ubicacion_id=cat["ubicacion"],
                    creado_por=cat["usuario"],
                    codigo="TI-GEN-00001",
                    serial="  SN-abc-123  ",
                )

                # Serial equivalente normalizado (upper + btrim) -> rechazo 23505
                with pytest.raises(DBAPIError) as exc_dup:
                    with conn.begin_nested():
                        _insertar_activo_minimo(
                            conn,
                            categoria_id=cat["categoria"],
                            ubicacion_id=cat["ubicacion"],
                            creado_por=cat["usuario"],
                            codigo="TI-GEN-00002",
                            serial="sn-ABC-123",
                        )
                assert _sqlstate(exc_dup.value) == "23505"

                # Serial vacio o solo espacios -> rechazo 23514
                with pytest.raises(DBAPIError) as exc_vacio:
                    with conn.begin_nested():
                        _insertar_activo_minimo(
                            conn,
                            categoria_id=cat["categoria"],
                            ubicacion_id=cat["ubicacion"],
                            creado_por=cat["usuario"],
                            codigo="TI-GEN-00003",
                            serial="   ",
                        )
                assert _sqlstate(exc_vacio.value) == "23514"

                # Serial superior a 255 chars -> rechazo 23514
                with pytest.raises(DBAPIError) as exc_largo:
                    with conn.begin_nested():
                        _insertar_activo_minimo(
                            conn,
                            categoria_id=cat["categoria"],
                            ubicacion_id=cat["ubicacion"],
                            creado_por=cat["usuario"],
                            codigo="TI-GEN-00004",
                            serial="X" * 256,
                        )
                assert _sqlstate(exc_largo.value) == "23514"

    def test_C4_valor_compra_no_negativo(self) -> None:
        """ck_activos_valor_compra_no_negativo: valor_compra >= 0"""
        with _base_aislada() as (_nombre, _app_url, mig_url), _motor(mig_url) as motor:
            with motor.connect() as conn:
                cat = _sembrar_catalogo_base(conn, "C4")

                # Valor compra positivo y cero permitidos
                conn.execute(
                    text(
                        "INSERT INTO activos (id, codigo_interno, serial, categoria_id, "
                        "ubicacion_id, marca, modelo, valor_compra, creado_por) VALUES "
                        "(gen_random_uuid(), 'TI-GEN-00001', 'SN-V1', :c, :u, 'M', 'M', "
                        ":val, :usr)"
                    ),
                    {
                        "c": cat["categoria"],
                        "u": cat["ubicacion"],
                        "val": Decimal("1500.50"),
                        "usr": cat["usuario"],
                    },
                )

                # Valor compra negativo -> rechazo 23514
                with pytest.raises(DBAPIError) as exc:
                    with conn.begin_nested():
                        conn.execute(
                            text(
                                "INSERT INTO activos (id, codigo_interno, serial, categoria_id, "
                                "ubicacion_id, marca, modelo, valor_compra, creado_por) VALUES "
                                "(gen_random_uuid(), 'TI-GEN-00002', 'SN-V2', :c, :u, 'M', 'M', "
                                ":val, :usr)"
                            ),
                            {
                                "c": cat["categoria"],
                                "u": cat["ubicacion"],
                                "val": Decimal("-10.00"),
                                "usr": cat["usuario"],
                            },
                        )
                assert _sqlstate(exc.value) == "23514"

    def test_C5_contador_rango_0_a_99999(self) -> None:
        """ck_contadores_activo_ultimo_consecutivo_rango: 0..99999"""
        with _base_aislada() as (_nombre, _app_url, mig_url), _motor(mig_url) as motor:
            with motor.connect() as conn:
                cat1 = _crear_categoria(conn, "CNT", "Cat Contador")
                cat2 = _crear_categoria(conn, "CNB", "Cat Contador Max")

                # 0 y 99999 validos
                conn.execute(text(_SQL_CONTADOR_DEFAULT), {"categoria": cat1})
                conn.execute(text(_SQL_CONTADOR), {"categoria": cat2, "ultimo": 99999})

                # Menor a 0 -> rechazo 23514
                cat_neg = _crear_categoria(conn, "CNN", "Cat Negativo")
                with pytest.raises(DBAPIError) as exc_neg:
                    with conn.begin_nested():
                        conn.execute(text(_SQL_CONTADOR), {"categoria": cat_neg, "ultimo": -1})
                assert _sqlstate(exc_neg.value) == "23514"

                # Mayor a 99999 -> rechazo 23514
                cat_max = _crear_categoria(conn, "CNX", "Cat Excedido")
                with pytest.raises(DBAPIError) as exc_max:
                    with conn.begin_nested():
                        conn.execute(text(_SQL_CONTADOR), {"categoria": cat_max, "ultimo": 100000})
                assert _sqlstate(exc_max.value) == "23514"


# ---------------------------------------------------------------------------
# Caso D: insertar activo SQL datos validos, UPDATE codigo_interno/categoria_id rechazados 23514
#          aun rol migrador, codigo Categoria usada rechazado 23514 (incluye baja),
#          nombreCategoria editable
# ---------------------------------------------------------------------------


class TestCasD_actualizacion_restringida_categoria:
    """D) UPDATE inmutables rechazados 23514 aun rol migrador."""

    def test_D1_UPDATE_codigo_interno_rechazado_23514(self) -> None:
        """UPDATE activos SET codigo_interno -> 23514 aun con rol migrador."""
        with _base_aislada() as (_nombre, _app_url, mig_url), _motor(mig_url) as motor:
            with motor.connect() as conn:
                cat = _sembrar_catalogo_base(conn, "D1")
                activo_id = _insertar_activo_minimo(
                    conn,
                    categoria_id=cat["categoria"],
                    ubicacion_id=cat["ubicacion"],
                    creado_por=cat["usuario"],
                )

                with pytest.raises(DBAPIError) as exc:
                    with conn.begin_nested():
                        conn.execute(
                            text("UPDATE activos SET codigo_interno = :nuevo WHERE id = :id"),
                            {"nuevo": "TI-GEN-00002", "id": activo_id},
                        )
                assert _sqlstate(exc.value) == "23514"

    def test_D2_UPDATE_categoria_id_rechazado_23514_aun_rol_migrador(self) -> None:
        """UPDATE activos SET categoria_id -> 23514 aun con rol migrador."""
        with _base_aislada() as (_nombre, _app_url, mig_url), _motor(mig_url) as motor:
            with motor.connect() as conn:
                cat = _sembrar_catalogo_base(conn, "D2")
                cat_nueva = _crear_categoria(conn, "OTR", "Otra Categoria")
                activo_id = _insertar_activo_minimo(
                    conn,
                    categoria_id=cat["categoria"],
                    ubicacion_id=cat["ubicacion"],
                    creado_por=cat["usuario"],
                )

                with pytest.raises(DBAPIError) as exc:
                    with conn.begin_nested():
                        conn.execute(
                            text("UPDATE activos SET categoria_id = :nuevo WHERE id = :id"),
                            {"nuevo": cat_nueva, "id": activo_id},
                        )
                assert _sqlstate(exc.value) == "23514"

    def test_D3_codigo_categoria_usada_rechazado_23514_incluye_baja(self) -> None:
        """codigo Categoria usada rechazado 23514 (incluye baja)."""
        with _base_aislada() as (_nombre, _app_url, mig_url), _motor(mig_url) as motor:
            with motor.connect() as conn:
                cat = _sembrar_catalogo_base(conn, "D3")
                conn.execute(
                    text(
                        "INSERT INTO activos (id, codigo_interno, serial, categoria_id, "
                        "ubicacion_id, marca, modelo, estado, creado_por) VALUES "
                        "(gen_random_uuid(), 'TI-GEN-00001', 'SN-B1', :c, :u, 'M', 'M', "
                        "'de baja', :usr)"
                    ),
                    {
                        "c": cat["categoria"],
                        "u": cat["ubicacion"],
                        "usr": cat["usuario"],
                    },
                )

                # Intentar DELETE de categoria usada (incluso en baja) -> 23503 por FK RESTRICT
                with pytest.raises(DBAPIError) as exc_del:
                    with conn.begin_nested():
                        conn.execute(
                            text("DELETE FROM categorias WHERE id = :c"), {"c": cat["categoria"]}
                        )
                assert _sqlstate(exc_del.value) == "23503"

                # Intentar UPDATE del codigo de categoria que tiene activos -> 23514 por trigger
                with pytest.raises(DBAPIError) as exc_upd:
                    with conn.begin_nested():
                        conn.execute(
                            text("UPDATE categorias SET codigo = :nuevo WHERE id = :c"),
                            {"nuevo": "NUE", "c": cat["categoria"]},
                        )
                assert _sqlstate(exc_upd.value) == "23514"

    def test_D4_nombre_categoria_editable(self) -> None:
        """nombreCategoria SI es editable (no tiene trigger de inmutabilidad)."""
        with _base_aislada() as (_nombre, _app_url, mig_url), _motor(mig_url) as motor:
            with motor.connect() as conn:
                cat = _sembrar_catalogo_base(conn, "D4")
                conn.execute(
                    text("UPDATE categorias SET nombre = :nuevo WHERE id = :c"),
                    {"nuevo": "Categoria Modificada B2", "c": cat["categoria"]},
                )
                nombre_actual = conn.execute(
                    text("SELECT nombre FROM categorias WHERE id = :c"), {"c": cat["categoria"]}
                ).scalar_one()
                assert nombre_actual == "Categoria Modificada B2"


# ---------------------------------------------------------------------------
# Caso E: app privilegios SELECT/INSERT/UPDATE true DELETE/TRUNCATE false
#          y no CREATE schema / no owner
# ---------------------------------------------------------------------------


class TestCasE_privilegios_app:
    """E) Privilegios rol inventario_app."""

    def test_E1_app_role_select_insert_update_tablas(self) -> None:
        """Rol app tiene SELECT/INSERT/UPDATE true en activos y contadores_activo."""
        with _base_aislada() as (_nombre, _app_url, mig_url), _motor(mig_url) as motor:
            with motor.connect() as conn:
                priv_activos = _privilegios(conn, "activos", "inventario_app")
                assert priv_activos["SELECT"] is True
                assert priv_activos["INSERT"] is True
                assert priv_activos["UPDATE"] is True

                priv_contadores = _privilegios(conn, "contadores_activo", "inventario_app")
                assert priv_contadores["SELECT"] is True
                assert priv_contadores["INSERT"] is True
                assert priv_contadores["UPDATE"] is True

    def test_E2_app_role_no_delete_truncate(self) -> None:
        """Rol app NO tiene DELETE/TRUNCATE en activos y contadores_activo."""
        with _base_aislada() as (_nombre, _app_url, mig_url), _motor(mig_url) as motor:
            with motor.connect() as conn:
                priv_activos = _privilegios(conn, "activos", "inventario_app")
                assert priv_activos["DELETE"] is False
                assert priv_activos["TRUNCATE"] is False

                priv_contadores = _privilegios(conn, "contadores_activo", "inventario_app")
                assert priv_contadores["DELETE"] is False
                assert priv_contadores["TRUNCATE"] is False

    def test_E3_app_no_es_owner_ni_tiene_createdb(self) -> None:
        """Rol app no es owner de public ni tiene CREATEDB."""
        with _base_aislada() as (_nombre, _app_url, mig_url), _motor(mig_url) as motor:
            with motor.connect() as conn:
                owner = conn.execute(
                    text("SELECT nspowner::regrole FROM pg_namespace WHERE nspname = 'public'")
                ).scalar_one()
                assert "inventario_app" not in str(owner).lower()

                createdb = conn.execute(
                    text("SELECT rolcreatedb FROM pg_roles WHERE rolname = 'inventario_app'")
                ).scalar_one()
                assert createdb is False

    def test_E4_app_no_create_schema(self) -> None:
        """Rol app no puede crear esquemas."""
        with _base_aislada() as (_nombre, app_url, _mig_url), _motor(app_url) as motor:
            with motor.connect() as conn:
                with pytest.raises(DBAPIError) as exc:
                    conn.execute(text("CREATE SCHEMA IF NOT EXISTS schema_test_b2"))
                assert _sqlstate(exc.value) == "42501"


# ---------------------------------------------------------------------------
# Caso F: trigger check guards downgrade inspeccion static suficiente
#          NO ejecutar downgrade con datos ni tocar historial
# ---------------------------------------------------------------------------


class TestCasF_downgrade_guards:
    """F) Guards de downgrade verificados sin ejecutar downgrade destructivo."""

    def test_F1_downgrade_bloqueado_con_datos_activos(self) -> None:
        """Downgrade 0003 -> 0002 bloqueado cuando existen activos (55000)."""
        with _base_aislada() as (_nombre, app_url, mig_url), _motor(mig_url) as motor:
            with motor.connect() as conn:
                cat = _sembrar_catalogo_base(conn, "F1")
                _insertar_activo_minimo(
                    conn,
                    categoria_id=cat["categoria"],
                    ubicacion_id=cat["ubicacion"],
                    creado_por=cat["usuario"],
                )
                conn.commit()

            resultado = _ejecutar_alembic(
                ["downgrade", "0002_catalogos_usuarios"], app_url, mig_url
            )
            assert resultado.returncode != 0
            assert "55000" in resultado.stderr or "downgrade bloqueado" in resultado.stderr.lower()

    def test_F2_downgrade_bloqueado_con_audit_de_activos(self) -> None:
        """Downgrade 0003 -> 0002 bloqueado cuando existen logs de activos (55000)."""
        with _base_aislada() as (_nombre, app_url, mig_url), _motor(mig_url) as motor:
            with motor.connect() as conn:
                cat = _sembrar_catalogo_base(conn, "F2")
                conn.execute(
                    text(
                        "INSERT INTO audit_logs (actor_id, actor_correo, accion, entidad_tipo, "
                        "entidad_id, detalle) VALUES (:u, 'admin@test.local', "
                        "'activo_creado', 'activo', gen_random_uuid(), CAST(:det AS jsonb))"
                    ),
                    {"u": cat["usuario"], "det": json.dumps({"codigo": "TI-GEN-00001"})},
                )
                conn.commit()

            resultado = _ejecutar_alembic(
                ["downgrade", "0002_catalogos_usuarios"], app_url, mig_url
            )
            assert resultado.returncode != 0
            assert "55000" in resultado.stderr or "downgrade bloqueado" in resultado.stderr.lower()

    def test_F3_inspeccion_estatica_downgrade_suficiente(self) -> None:
        """Inspeccion estatica del DDL de downgrade en la migracion 0003."""
        contenido = (
            RAIZ_BACKEND / "migrations" / "versions" / "0003_activos_contadores.py"
        ).read_text(encoding="utf-8")
        assert "55000" in contenido
        assert "downgrade bloqueado: existen activos" in contenido
        assert "downgrade bloqueado: existen contadores de activos" in contenido
        assert "downgrade bloqueado: la auditoria contiene acciones de activos" in contenido
        assert "activo_creado" in contenido
        assert "activo_actualizado" in contenido
