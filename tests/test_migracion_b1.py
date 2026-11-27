"""Pruebas de migracion B1: 0001 + 0002 sobre base vacia y upgrade desde 0001.

Criterios:
A) Migracion 0001+0002 desde base VACIA exclusiva test y verificacion tablas.
B) Upgrade desde 0001 con usuario/auditoria semilla, upgrade 0002 y verificar registros intactos.
C) Privilegios tabla catalogo bajo rol app: SELECT/INSERT/UPDATE true, DELETE/TRUNCATE false;
   rol app sin CREATE schema ni owner tablas (no demostrar permisos mediante ausencia DROP).
D) Rechazo PUT usuario por correo duplicado 409 y snapshot datos/roles/audit antes/despues.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine, make_url

RAIZ_BACKEND = Path(__file__).resolve().parents[1]
ALEMBIC_INI = RAIZ_BACKEND / "alembic.ini"

TABLAS_0001 = {
    "usuarios",
    "roles",
    "usuarios_roles",
    "refresh_tokens",
    "intentos_acceso",
    "audit_logs",
    "alembic_version",
}
TABLAS_0002_CATALOGO = {"sedes", "areas", "ubicaciones", "empleados", "categorias"}
TABLAS_0003_ACTIVOS = {"activos", "contadores_activo"}
TABLAS_0004_MOVIMIENTOS = {"asignaciones", "traslados", "mantenimientos", "bajas", "movimientos"}
TABLAS_0005_PROPUESTAS = {"propuestas"}
TABLAS_0006_LICENCIAS = {"licencias", "licencias_asignaciones"}
TODAS_TABLAS_ESPERADAS = (
    TABLAS_0001
    | TABLAS_0002_CATALOGO
    | TABLAS_0003_ACTIVOS
    | TABLAS_0004_MOVIMIENTOS
    | TABLAS_0005_PROPUESTAS
    | TABLAS_0006_LICENCIAS
    | {"documentos"}
)

TABLAS_CATALOGO = {"sedes", "areas", "ubicaciones", "empleados", "categorias"}
ROLES_SEMILLA = {
    "admin": ("Admin", "Configuracion, usuarios, roles y catalogos."),
    "encargado": ("Encargado", "Revisa y aprueba propuestas; crea y edita activos."),
    "tecnico": ("Tecnico", "Registra movimientos y mantenimientos."),
    "auditor": ("Auditor", "Solo lectura de inventario, reportes y auditoria."),
}


def _obtener_entorno_pruebas() -> dict[str, str | None]:
    test_env = Path(r"C:/Users/mglmo/AppData/Local/InventarioIT/test_cluster.env")
    valores: dict[str, str] = {}
    if test_env.exists():
        for line in test_env.read_text(encoding="utf-8-sig").splitlines():
            limpia = line.strip()
            if not limpia or limpia.startswith("#") or "=" not in limpia:
                continue
            clave, valor = limpia.split("=", 1)
            valores[clave.strip()] = valor.strip().strip('"').strip("'")
    return {
        clave: valores.get(clave) or os.environ.get(clave)
        for clave in ("TEST_DATABASE_URL", "TEST_MIGRATION_DATABASE_URL", "TEST_SUPER_URL")
    }


def _obtener_super_url() -> str | None:
    return _obtener_entorno_pruebas()["TEST_SUPER_URL"]


def _ejecutar_alembic(
    comando: list[str], app_url: str, migration_url: str, cwd: Path = RAIZ_BACKEND
) -> subprocess.CompletedProcess:
    """Ejecuta comando alembic con entorno test."""
    env = {
        **os.environ,
        "APP_ENV": "test",
        "DATABASE_URL": app_url,
        "MIGRATION_DATABASE_URL": migration_url,
        "PYTHONPATH": str(RAIZ_BACKEND),
    }
    return subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(ALEMBIC_INI)] + comando,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


def _crear_base_datos_aislada(
    app_url: str, migration_url: str, super_url: str
) -> tuple[str, str, str]:
    """Crea una base de datos aislada con el creador/superusuario y configura roles."""
    urls = [make_url(url) for url in (app_url, migration_url, super_url)]
    destinos = {(url.host, url.port) for url in urls}
    if len(destinos) != 1:
        raise RuntimeError("Las URLs app, migrador y superusuario deben usar el mismo servidor")

    nombre_bd = f"inventario_it_mig_test_{uuid.uuid4().hex[:10]}"
    # Usar make_url().set().render_as_string() para preservar cada password propio
    url_app = make_url(app_url).set(database=nombre_bd).render_as_string(hide_password=False)
    url_mig = make_url(migration_url).set(database=nombre_bd).render_as_string(hide_password=False)

    super_engine = create_engine(super_url, isolation_level="AUTOCOMMIT")
    with super_engine.connect() as conn:
        conn.execute(text(f"CREATE DATABASE {nombre_bd} OWNER inventario_migrador"))
        conn.execute(text(f"GRANT ALL ON DATABASE {nombre_bd} TO inventario_migrador"))

    new_db_engine = create_engine(
        make_url(super_url).set(database=nombre_bd).render_as_string(hide_password=False),
        isolation_level="AUTOCOMMIT",
    )
    with new_db_engine.connect() as conn:
        conn.execute(text("ALTER SCHEMA public OWNER TO inventario_migrador"))
        conn.execute(text("REVOKE CREATE ON SCHEMA public FROM PUBLIC"))
        conn.execute(text("GRANT USAGE, CREATE ON SCHEMA public TO inventario_migrador"))
        conn.execute(text("GRANT USAGE ON SCHEMA public TO inventario_app"))
        conn.execute(text(f"GRANT CONNECT ON DATABASE {nombre_bd} TO inventario_app"))

    return nombre_bd, url_app, url_mig


# Patron valido para nombres de BD de prueba aisladas
_PATRON_BD_TEST = re.compile(r"^inventario_it_mig_test_[0-9a-f]{10}$")


def _validar_nombre_bd_test(nombre_bd: str) -> str:
    """Valida que el nombre cumpla el patron seguro y devuelve identificador quoted."""
    if not _PATRON_BD_TEST.fullmatch(nombre_bd):
        raise ValueError(f"Nombre de BD invalido o no permitido: {nombre_bd}")
    # Tras validar patron (solo alfanumericos y _), quoting manual seguro
    return f'"{nombre_bd}"'


def _eliminar_base_datos_aislada(super_url: str, nombre_bd: str) -> None:
    """Elimina la base de datos aislada terminando conexiones previas."""
    # Validar ANTES de abrir cualquier conexion
    nombre_quoted = _validar_nombre_bd_test(nombre_bd)

    super_engine = None
    try:
        super_engine = create_engine(super_url, isolation_level="AUTOCOMMIT")
        with super_engine.connect() as conn:
            # Terminar conexiones: datname es valor, parametro seguro
            conn.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = :bd AND pid <> pg_backend_pid()"
                ),
                {"bd": nombre_bd},
            )
            # DROP DATABASE: identificador no acepta parametro, usar quoted validado
            conn.execute(text(f"DROP DATABASE IF EXISTS {nombre_quoted}"))
    except Exception as e:
        import logging

        logging.getLogger(__name__).warning("No se pudo eliminar BD aislada %s: %s", nombre_bd, e)
    finally:
        if super_engine is not None:
            super_engine.dispose()


def _inspeccionar_tablas(engine: Engine) -> set[str]:
    """Devuelve conjunto de nombres de tablas en la base actual."""
    inspector = inspect(engine)
    return set(inspector.get_table_names())


def _inspeccionar_privilegios(
    engine: Engine, tablas: set[str], rol: str
) -> dict[str, dict[str, bool]]:
    """Consulta privilegios DML sobre tablas para un rol."""
    resultados: dict[str, dict[str, bool]] = {}
    with engine.connect() as conn:
        for tabla in tablas:
            query = text(
                """
                SELECT
                    has_table_privilege(:rol, :tabla, 'SELECT') as sel,
                    has_table_privilege(:rol, :tabla, 'INSERT') as ins,
                    has_table_privilege(:rol, :tabla, 'UPDATE') as upd,
                    has_table_privilege(:rol, :tabla, 'DELETE') as dele,
                    has_table_privilege(:rol, :tabla, 'TRUNCATE') as trc
                """
            )
            resultado = conn.execute(query, {"rol": rol, "tabla": tabla}).one()
            resultados[tabla] = {
                "SELECT": bool(resultado.sel),
                "INSERT": bool(resultado.ins),
                "UPDATE": bool(resultado.upd),
                "DELETE": bool(resultado.dele),
                "TRUNCATE": bool(resultado.trc),
            }
    return resultados


def _inspeccionar_esquema_owner(engine: Engine) -> tuple[str, bool]:
    """Devuelve owner del esquema public y si rol app tiene CREATEDB."""
    with engine.connect() as conn:
        owner = conn.execute(
            text("SELECT nspowner::regrole FROM pg_namespace WHERE nspname = 'public'")
        ).scalar()
        createdb = conn.execute(
            text("SELECT rolcreatedb FROM pg_roles WHERE rolname = 'inventario_app'")
        ).scalar()
    return str(owner) if owner else "?", bool(createdb) if createdb is not None else False


# =====================================================================
# TESTS - A) Migracion desde VACIO (demostrar 0 tablas y upgrade head)
# =====================================================================


class TestMigracionDesdeVacio:
    """A) Migraciones 0001-0003 desde base vacia, demostrando 0 tablas y upgrade head."""

    def test_001_alembic_heads_muestra_head_actual(self, postgres: dict[str, Any]) -> None:
        """alembic heads muestra 0009_documentos_sharepoint (head actual)."""
        resultado = _ejecutar_alembic(["heads"], postgres["app_url"], postgres["migration_url"])
        assert resultado.returncode == 0, f"alembic heads fallo: {resultado.stderr}"
        salida = resultado.stdout.strip()
        assert "0009_documentos_sharepoint" in salida
        assert "(head)" in salida

    def test_002_upgrade_head_desde_vacio_crea_todas_tablas(self) -> None:
        """Crear BD vacia, verificar 0 tablas, ejecutar upgrade head y verificar creacion."""
        entorno = _obtener_entorno_pruebas()
        app_url = entorno["TEST_DATABASE_URL"]
        migration_url = entorno["TEST_MIGRATION_DATABASE_URL"]
        super_url = entorno["TEST_SUPER_URL"]
        if not app_url or not migration_url or not super_url:
            pytest.skip("TEST_SUPER_URL no disponible para aprovisionar base vacia")

        nombre_bd, app_url, mig_url = _crear_base_datos_aislada(
            app_url, migration_url, super_url
        )
        try:
            eng_mig = create_engine(mig_url)
            try:
                # 1. Demostrar 0 tablas
                tablas_antes = _inspeccionar_tablas(eng_mig)
                assert len(tablas_antes) == 0, f"Base no inicio vacia: {tablas_antes}"

                # 2. Ejecutar upgrade head
                res_up = _ejecutar_alembic(["upgrade", "head"], app_url, mig_url)
                assert res_up.returncode == 0, f"upgrade head fallo: {res_up.stderr}"

                # 3. Verificar todas las tablas creadas
                tablas_despues = _inspeccionar_tablas(eng_mig)
                faltantes = TODAS_TABLAS_ESPERADAS - tablas_despues
                assert not faltantes, f"Tablas faltantes tras upgrade head: {faltantes}"
            finally:
                eng_mig.dispose()
        finally:
            _eliminar_base_datos_aislada(super_url, nombre_bd)


# =====================================================================
# TESTS - B) Upgrade desde 0001 conservando usuario y auditoria
# =====================================================================


class TestMigracionDesde0001:
    """B) Upgrade desde 0001 con usuario/auditoria semilla, upgrade 0002 y verificar integridad."""

    def test_001_upgrade_0001_a_0002_conserva_datos_semilla(self) -> None:
        """Ejecutar 0001 en BD aislada, insertar datos B0, upgrade 0002, verificar integridad."""
        entorno = _obtener_entorno_pruebas()
        app_url = entorno["TEST_DATABASE_URL"]
        migration_url = entorno["TEST_MIGRATION_DATABASE_URL"]
        super_url = entorno["TEST_SUPER_URL"]
        if not app_url or not migration_url or not super_url:
            pytest.skip("TEST_SUPER_URL no disponible para prueba de upgrade incremental")

        nombre_bd, app_url, mig_url = _crear_base_datos_aislada(
            app_url, migration_url, super_url
        )
        try:
            # 1. Aplicar migracion 0001
            res_0001 = _ejecutar_alembic(["upgrade", "0001_initial"], app_url, mig_url)
            assert res_0001.returncode == 0, f"Upgrade 0001 fallo: {res_0001.stderr}"

            eng_mig = create_engine(mig_url)
            try:
                tablas_0001 = _inspeccionar_tablas(eng_mig)
                assert "usuarios" in tablas_0001
                assert "sedes" not in tablas_0001

                # 2. Insertar roles, usuario y auditoria B0
                with eng_mig.begin() as conn:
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
                            "entidad_id, detalle) VALUES (:u, :c, :a, :e, :u, CAST(:det AS jsonb))"
                        ),
                        {
                            "u": u_id,
                            "c": "admin@test.local",
                            "a": "usuario_creado",
                            "e": "usuario",
                            "det": det_json,
                        },
                    )

                # 3. Aplicar migracion 0002
                res_0002 = _ejecutar_alembic(["upgrade", "head"], app_url, mig_url)
                assert res_0002.returncode == 0, f"Upgrade 0002 fallo: {res_0002.stderr}"

                # 4. Verificar tablas nuevas y datos anteriores intactos
                tablas_0002 = _inspeccionar_tablas(eng_mig)
                assert TABLAS_0002_CATALOGO.issubset(tablas_0002)

                with eng_mig.connect() as conn:
                    usr = conn.execute(
                        text(
                            "SELECT id, correo, nombre_completo, activo, hash_password "
                            "FROM usuarios WHERE id = :u"
                        ),
                        {"u": u_id},
                    ).one()
                    assert usr.correo == "migracion@test.local"
                    assert usr.nombre_completo == "Usuario Migracion"
                    assert usr.hash_password == "hash123"
                    assert usr.activo is True

                    rol = conn.execute(
                        text(
                            "SELECT r.codigo FROM usuarios_roles ur "
                            "JOIN roles r ON ur.rol_id = r.id WHERE ur.usuario_id = :u"
                        ),
                        {"u": u_id},
                    ).scalar_one()
                    assert rol == "admin"

                    audit = conn.execute(
                        text(
                            "SELECT accion, entidad_tipo, entidad_id, detalle "
                            "FROM audit_logs WHERE entidad_id = :u"
                        ),
                        {"u": u_id},
                    ).one()
                    assert audit.accion == "usuario_creado"
                    assert audit.detalle == {"origen": "test"}
            finally:
                eng_mig.dispose()
        finally:
            _eliminar_base_datos_aislada(super_url, nombre_bd)


# =====================================================================
# TESTS - C) Privilegios de tabla catalogo bajo rol app
# =====================================================================


class TestPrivilegiosCatalogo:
    """C) Privilegios tabla catalogo bajo rol app."""

    def test_007_app_role_dml_select_insert_update(self, postgres: dict[str, Any]) -> None:
        """Rol app tiene SELECT/INSERT/UPDATE true en tablas catalogo."""
        engine = create_engine(postgres["app_url"])
        try:
            privs = _inspeccionar_privilegios(engine, TABLAS_CATALOGO, "inventario_app")
            for tabla, priv in privs.items():
                assert priv["SELECT"] is True, f"{tabla}: SELECT false"
                assert priv["INSERT"] is True, f"{tabla}: INSERT false"
                assert priv["UPDATE"] is True, f"{tabla}: UPDATE false"
        finally:
            engine.dispose()

    def test_008_app_role_dml_delete_truncate_false(self, postgres: dict[str, Any]) -> None:
        """Rol app NO tiene DELETE/TRUNCATE en tablas catalogo."""
        engine = create_engine(postgres["app_url"])
        try:
            privs = _inspeccionar_privilegios(engine, TABLAS_CATALOGO, "inventario_app")
            for tabla, priv in privs.items():
                assert priv["DELETE"] is False, f"{tabla}: DELETE deberia ser false"
                assert priv["TRUNCATE"] is False, f"{tabla}: TRUNCATE deberia ser false"
        finally:
            engine.dispose()

    def test_009_app_role_no_create_schema_no_owner(self, postgres: dict[str, Any]) -> None:
        """Rol app no es owner de public ni tiene CREATEDB."""
        engine = create_engine(postgres["app_url"])
        try:
            owner, createdb = _inspeccionar_esquema_owner(engine)
            owner_lower = owner.lower()
            assert "inventario_app" not in owner_lower, f"Owner public es {owner}, no debe ser app"
            assert createdb is False, "Rol app no debe tener CREATEDB"
        finally:
            engine.dispose()

    def test_010_migrador_role_tiene_privilegios_completos(self, postgres: dict[str, Any]) -> None:
        """Rol migrador tiene privilegios completos incluyendo TRUNCATE."""
        engine = create_engine(postgres["migration_url"])
        try:
            with engine.connect() as conn:
                for tabla in TABLAS_CATALOGO:
                    trc = conn.execute(
                        text(
                            "SELECT has_table_privilege('inventario_migrador', :tabla, 'TRUNCATE')"
                        ),
                        {"tabla": tabla},
                    ).scalar()
                    assert trc is True, f"Migrador sin TRUNCATE en {tabla}"
        finally:
            engine.dispose()


# =====================================================================
# TESTS - D) Contrato y Rollback
# =====================================================================


class TestContratoAdicional:
    """D) Tests adicionales de contrato: rechazo duplicado y snapshot."""

    @pytest.mark.asyncio
    async def test_11_crear_usuario_correo_duplicado_409(self, cliente, admin) -> None:
        """POST /api/v1/usuarios con correo duplicado -> 409."""
        from tests.helpers import autorizacion

        admin_access = admin["access"]
        headers = autorizacion(admin_access)

        await cliente.post(
            "/api/v1/usuarios",
            json={
                "correo": "dup@test.local",
                "nombre_completo": "Dup",
                "password": "Pass1234",
                "roles": ["tecnico"],
            },
            headers=headers,
        )
        resp = await cliente.post(
            "/api/v1/usuarios",
            json={
                "correo": "dup@test.local",
                "nombre_completo": "Dup2",
                "password": "Pass1234",
                "roles": ["tecnico"],
            },
            headers=headers,
        )
        assert resp.status_code == 409

    @pytest.mark.asyncio
    async def test_12_auditoria_snapshot_antes_despues_put_usuario(
        self, cliente, admin, consulta
    ) -> None:
        """PUT /api/v1/usuarios: auditoria antes/despues sin password/hash."""
        from tests.helpers import PASSWORD_PRUEBA, autorizacion

        admin_access = admin["access"]
        headers = autorizacion(admin_access)

        resp = await cliente.post(
            "/api/v1/usuarios",
            json={
                "correo": "audit_put@test.local",
                "nombre_completo": "Audit Put",
                "password": PASSWORD_PRUEBA,
                "roles": ["tecnico"],
            },
            headers=headers,
        )
        assert resp.status_code == 201
        usuario = resp.json()
        usuario_id = usuario["id"]

        actualizado = await cliente.put(
            f"/api/v1/usuarios/{usuario_id}",
            json={
                "correo": "audit_put@test.local",
                "nombre_completo": "Audit Put Modificado",
                "activo": True,
                "roles": ["encargado"],
            },
            headers=headers,
        )
        assert actualizado.status_code == 200

        logs_despues = consulta(
            "SELECT accion, detalle, actor_id FROM audit_logs "
            "WHERE entidad_tipo='usuario' AND entidad_id=:uid ORDER BY id",
            uid=str(usuario_id),
        )

        log_actualizado = next(row for row in logs_despues if row.accion == "usuario_actualizado")
        detalle = log_actualizado.detalle
        assert "antes" in detalle and "despues" in detalle
        assert "password" not in str(detalle)
        assert "hash_password" not in str(detalle)
        assert "hash" not in str(detalle).lower()
        assert detalle["antes"]["roles"] == ["tecnico"]
        assert detalle["despues"]["roles"] == ["encargado"]
        assert "password" not in str(detalle["antes"])
        assert "password" not in str(detalle["despues"])

        log_rev = next(row for row in logs_despues if row.accion == "rol_revocado")
        assert log_rev.detalle.get("rol") == "tecnico"
        log_asig = next(row for row in logs_despues if row.accion == "rol_asignado")
        rol_asignado = log_asig.detalle.get("rol")
        assert rol_asignado in ["encargado", "tecnico"]
        assert "password" not in str(log_rev.detalle)
        assert "password" not in str(detalle)

    @pytest.mark.asyncio
    async def test_13_sin_mutacion_parcial_rollback_integrity(
        self, cliente, admin, consulta
    ) -> None:
        """Rechazo 422/409 no deja mutacion parcial (rollback transaccional)."""
        from tests.helpers import autorizacion

        admin_access = admin["access"]
        headers = autorizacion(admin_access)

        # 1. POST con roles duplicados -> 422
        resp = await cliente.post(
            "/api/v1/usuarios",
            json={
                "correo": "rollback@test.local",
                "nombre_completo": "Rollback Test",
                "password": "Pass1234",
                "roles": ["tecnico", "tecnico"],
            },
            headers=headers,
        )
        assert resp.status_code == 422
        existe = consulta("SELECT 1 FROM usuarios WHERE correo = 'rollback@test.local'")
        assert len(existe) == 0, "Mutacion parcial: usuario creado pese a 422"

        # 2. PUT con correo duplicado -> 409 y verificar sin mutacion parcial
        resp_crear = await cliente.post(
            "/api/v1/usuarios",
            json={
                "correo": "target_put@test.local",
                "nombre_completo": "Target Put",
                "password": "Pass1234",
                "roles": ["tecnico"],
            },
            headers=headers,
        )
        assert resp_crear.status_code == 201
        target_id = resp_crear.json()["id"]

        # Intentar PUT cambiando correo al de admin -> 409 Conflicto
        resp_dup = await cliente.put(
            f"/api/v1/usuarios/{target_id}",
            json={
                "correo": "admin@inventario.local",
                "nombre_completo": "Mutado Invalido",
                "activo": False,
                "roles": ["encargado"],
            },
            headers=headers,
        )
        assert resp_dup.status_code == 409

        # Comprobar que en BD no hubo mutacion parcial
        u_bd = consulta(
            "SELECT correo, nombre_completo, activo FROM usuarios WHERE id = :uid",
            uid=str(target_id),
        )[0]
        assert u_bd.correo == "target_put@test.local"
        assert u_bd.nombre_completo == "Target Put"
        assert u_bd.activo is True


# =====================================================================
# TESTS - Validacion de _eliminar_base_datos_aislada (sin conexion DB real)
# =====================================================================


class TestEliminarBaseDatosAisladaValidacion:
    """Tests de validacion de _eliminar_base_datos_aislada sin conexion real."""

    def test_nombre_valido_genera_identificador_correcto(self) -> None:
        """Nombre valido genera identificador quoted correctamente."""
        nombre = "inventario_it_mig_test_abc123def4"
        quoted = _validar_nombre_bd_test(nombre)
        assert quoted == '"inventario_it_mig_test_abc123def4"'

    def test_nombre_invalido_demo_rechazado(self) -> None:
        """Nombre 'demo' es rechazado sin abrir conexion."""
        with pytest.raises(ValueError, match="(?i)invalido"):
            _validar_nombre_bd_test("demo")

    def test_nombre_invalido_test_principal_rechazado(self) -> None:
        """Nombre 'test_principal' es rechazado sin abrir conexion."""
        with pytest.raises(ValueError, match="(?i)invalido"):
            _validar_nombre_bd_test("test_principal")

    def test_nombre_invalido_vacio_rechazado(self) -> None:
        """Nombre vacio es rechazado."""
        with pytest.raises(ValueError, match="(?i)invalido"):
            _validar_nombre_bd_test("")

    def test_nombre_invalido_patron_incorrecto_rechazado(self) -> None:
        """Nombre con patron incorrecto es rechazado."""
        with pytest.raises(ValueError, match="(?i)invalido"):
            _validar_nombre_bd_test("inventario_it_mig_test_abc")  # muy corto

    def test_nombre_invalido_caracteres_especiales_rechazado(self) -> None:
        """Nombre con caracteres especiales es rechazado."""
        with pytest.raises(ValueError, match="(?i)invalido"):
            _validar_nombre_bd_test("inventario_it_mig_test_abc123def!")  # ! invalido

    def test_patron_regex_exacto_10_hex(self) -> None:
        """El patron requiere exactamente 10 caracteres hexadecimales."""
        # Valido: 10 hex
        assert _PATRON_BD_TEST.fullmatch("inventario_it_mig_test_abcdef1234") is not None
        # Invalido: 9 hex
        assert _PATRON_BD_TEST.fullmatch("inventario_it_mig_test_abcdef123") is None
        # Invalido: 11 hex
        assert _PATRON_BD_TEST.fullmatch("inventario_it_mig_test_abcdef12345") is None
        # Invalido: mayusculas
        assert _PATRON_BD_TEST.fullmatch("inventario_it_mig_test_ABCDEF1234") is None
        # Invalido: prefijo diferente
        assert _PATRON_BD_TEST.fullmatch("otro_prefijo_abcdef1234") is None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
