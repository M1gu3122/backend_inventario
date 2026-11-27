"""Aprovisionamiento de PostgreSQL 16 aislado para las pruebas.

Preferencia: variables ``TEST_DATABASE_URL`` (rol app) y
``TEST_MIGRATION_DATABASE_URL`` (rol migrador). Si no existen, se crea un
contenedor Docker temporal con nombre exclusivo y se elimina al terminar.
Nunca se reutilizan contenedores, volumenes ni bases de datos ajenas.
"""

from __future__ import annotations

import os
import re
import secrets
import shutil
import subprocess
import time
import uuid
from collections.abc import Callable
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import SQLAlchemyError

RAIZ_BACKEND = Path(__file__).resolve().parents[1]
SQL_BOOTSTRAP = RAIZ_BACKEND / "migrations" / "roles_bootstrap.sql"

# Solo bases con nombre inequivoco de pruebas aceptan reset destructivo.
_PATRON_BASE_PRUEBAS = re.compile(r"(^|[_\-])test([_\-]|$)")


def _normalizar_url(url: str) -> str:
    url = url.strip()
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def _validar_url(nombre: str, url: str) -> URL:
    try:
        analizada = make_url(url)
    except Exception as exc:  # noqa: BLE001 - se traduce a error de configuracion
        raise RuntimeError(f"{nombre} no es una URL valida: {exc}") from exc
    if analizada.get_backend_name() != "postgresql" or analizada.get_driver_name() != "psycopg":
        raise RuntimeError(
            f"{nombre} debe usar PostgreSQL con psycopg 3 "
            "('postgresql+psycopg://...'); no se admite otro motor."
        )
    if not analizada.database:
        raise RuntimeError(f"{nombre} debe incluir el nombre de la base de datos")
    return analizada


def validar_urls_externas(app_url: str, migration_url: str) -> None:
    """Valida configuracion externa antes de conectar, migrar o truncar.

    Las suites truncan tablas: nunca deben apuntar a una base de demo o
    produccion, ni a una instancia distinta de la declarada por el migrador.
    """

    app = _validar_url("TEST_DATABASE_URL", app_url)
    migrador = _validar_url("TEST_MIGRATION_DATABASE_URL", migration_url)

    if (app.host, app.port, app.database) != (migrador.host, migrador.port, migrador.database):
        raise RuntimeError(
            "TEST_DATABASE_URL y TEST_MIGRATION_DATABASE_URL deben apuntar al "
            "mismo host, puerto y base de datos exclusiva de pruebas."
        )

    base = (app.database or "").lower()
    if (
        not _PATRON_BASE_PRUEBAS.search(base)
        or "demo" in base
        or "prod" in base
        or "produccion" in base
    ):
        raise RuntimeError(
            f"La base '{app.database}' no tiene un nombre inequivoco de pruebas "
            "(debe contener 'test' y no puede contener 'demo', 'prod' ni "
            "'produccion'). No se migra ni se trunca."
        )

    confirmacion = os.environ.get("TEST_ALLOW_RESET_DATABASE", "").strip()
    if confirmacion != app.database:
        raise RuntimeError(
            "Las URLs externas de pruebas permiten TRUNCATE: confirme la base "
            f"definiendo TEST_ALLOW_RESET_DATABASE={app.database}. "
            "No se conecta, migra ni trunca antes de esa confirmacion."
        )


def _verificar_postgres_16(url: str, descripcion: str) -> None:
    motor = create_engine(
        url,
        connect_args={"connect_timeout": 5},
        pool_pre_ping=True,
    )
    try:
        with motor.connect() as conexion:
            numero = int(conexion.execute(text("SHOW server_version_num")).scalar_one())
    except SQLAlchemyError as exc:
        raise RuntimeError(
            f"No fue posible verificar PostgreSQL 16 con {descripcion}: {exc}"
        ) from exc
    finally:
        motor.dispose()
    if not 160000 <= numero < 170000:
        raise RuntimeError(
            f"Se requiere PostgreSQL 16 (server_version_num 16xxxx); "
            f"{descripcion} reporto {numero}. No se usa SQLite ni otra version."
        )


def _escape_sql(valor: str) -> str:
    return valor.replace("'", "''")


def _docker_disponible() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        resultado = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            text=True,
            timeout=25,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return resultado.returncode == 0 and bool(resultado.stdout.strip())


def _esperar_postgres(nombre: str, intentos: int = 60) -> None:
    for _ in range(intentos):
        resultado = subprocess.run(
            ["docker", "exec", nombre, "pg_isready", "-U", "postgres", "-d", "inventario_it_test"],
            capture_output=True,
            text=True,
        )
        if resultado.returncode == 0:
            return
        time.sleep(1)
    raise RuntimeError(f"PostgreSQL no quedo listo en el contenedor temporal {nombre}")


def _bootstrap(nombre: str, app_password: str, migrador_password: str) -> None:
    contenido = SQL_BOOTSTRAP.read_text(encoding="utf-8")
    prefijo = (
        "\\set ON_ERROR_STOP on\n"
        f"\\set app_password '{_escape_sql(app_password)}'\n"
        f"\\set migrador_password '{_escape_sql(migrador_password)}'\n"
    )
    resultado = subprocess.run(
        [
            "docker",
            "exec",
            "-i",
            nombre,
            "psql",
            "-U",
            "postgres",
            "-d",
            "inventario_it_test",
            "-v",
            "db_name=inventario_it_test",
        ],
        input=prefijo + contenido,
        capture_output=True,
        text=True,
    )
    if resultado.returncode != 0:
        raise RuntimeError(
            f"Fallo el bootstrap de roles en PostgreSQL:\n{resultado.stdout}\n{resultado.stderr}"
        )


def _provisionar_docker() -> dict[str, object]:
    if not _docker_disponible():
        raise RuntimeError(
            "Docker no responde y no se definieron TEST_DATABASE_URL / "
            "TEST_MIGRATION_DATABASE_URL. Inicie PostgreSQL 16 aislado o "
            "exporte ambas URLs de una instancia exclusiva de pruebas. "
            "No se usa SQLite como sustituto."
        )

    nombre = f"inventario_it_b0_test_{uuid.uuid4().hex[:10]}"
    admin_password = secrets.token_urlsafe(24)
    app_password = secrets.token_urlsafe(24)
    migrador_password = secrets.token_urlsafe(24)

    ejecucion = subprocess.run(
        [
            "docker",
            "run",
            "-d",
            "--name",
            nombre,
            "-e",
            f"POSTGRES_PASSWORD={admin_password}",
            "-e",
            "POSTGRES_DB=inventario_it_test",
            "-p",
            "127.0.0.1::5432",
            "postgres:16-alpine",
        ],
        capture_output=True,
        text=True,
    )
    if ejecucion.returncode != 0:
        raise RuntimeError(
            "No fue posible crear el contenedor temporal de PostgreSQL:\n"
            f"{ejecucion.stdout}\n{ejecucion.stderr}"
        )

    def limpiar() -> None:
        subprocess.run(
            ["docker", "rm", "-f", "-v", nombre],
            capture_output=True,
            text=True,
        )

    try:
        _esperar_postgres(nombre)
        _bootstrap(nombre, app_password, migrador_password)
        puerto = subprocess.run(
            ["docker", "port", nombre, "5432/tcp"],
            capture_output=True,
            text=True,
        ).stdout.strip()
        if not puerto:
            raise RuntimeError("No fue posible resolver el puerto publicado del contenedor")
        puerto_host = puerto.rsplit(":", 1)[-1]
    except Exception:
        limpiar()
        raise

    base = "postgresql+psycopg://{usuario}:{password}@127.0.0.1:{puerto}/inventario_it_test"
    return {
        "app_url": base.format(usuario="inventario_app", password=app_password, puerto=puerto_host),
        "migration_url": base.format(
            usuario="inventario_migrador", password=migrador_password, puerto=puerto_host
        ),
        "cleanup": limpiar,
        "origen": f"docker:{nombre}",
    }


def asegurar_postgres() -> dict[str, object]:
    app_url = os.environ.get("TEST_DATABASE_URL")
    migracion_url = os.environ.get("TEST_MIGRATION_DATABASE_URL")
    if app_url and migracion_url:
        app_url = _normalizar_url(app_url)
        migracion_url = _normalizar_url(migracion_url)
        validar_urls_externas(app_url, migracion_url)
        _verificar_postgres_16(migracion_url, "el rol migrador")
        _verificar_postgres_16(app_url, "el rol de la aplicacion")
        return {
            "app_url": app_url,
            "migration_url": migracion_url,
            "cleanup": lambda: None,
            "origen": "variables de entorno",
        }
    return _provisionar_docker()


__all__ = ["asegurar_postgres", "validar_urls_externas", "Callable"]
