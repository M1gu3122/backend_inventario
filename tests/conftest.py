"""Fixtures de pruebas: PostgreSQL 16 aislado, migracion real y cliente httpx."""

from __future__ import annotations

import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from tests.helpers import PASSWORD_PRUEBA, sesion_valida
from tests.provision_postgres import asegurar_postgres

RAIZ_BACKEND = Path(__file__).resolve().parents[1]
ORIGEN = "http://localhost:5173"

ROLES_SEMILLA = (
    ("admin", "Admin", "Configuracion, usuarios, roles y catalogos."),
    ("encargado", "Encargado", "Revisa y aprueba propuestas; crea y edita activos."),
    ("tecnico", "Tecnico", "Registra movimientos y mantenimientos."),
    ("auditor", "Auditor", "Solo lectura de inventario, reportes y auditoria."),
)


def _configurar_entorno(config: dict[str, object]) -> None:
    os.environ.update(
        {
            "APP_ENV": "test",
            "DATABASE_URL": str(config["app_url"]),
            "MIGRATION_DATABASE_URL": str(config["migration_url"]),
            "JWT_SECRET": secrets.token_urlsafe(48),
            "ALLOWED_ORIGINS": "http://localhost:5173,http://localhost:3000",
            "COOKIE_SECURE": "false",
            "DEMO_PASSWORD": "Demo-Password-2026",
        }
    )
    from app.config.settings import get_settings

    get_settings.cache_clear()
    from app.config import database

    database.get_engine.cache_clear()
    database.get_session_factory.cache_clear()


def _aplicar_migraciones(config: dict[str, object]) -> None:
    entorno = {
        **os.environ,
        "MIGRATION_DATABASE_URL": str(config["migration_url"]),
        "PYTHONPATH": str(RAIZ_BACKEND),
    }
    resultado = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", "upgrade", "head"],
        cwd=RAIZ_BACKEND,
        env=entorno,
        capture_output=True,
        text=True,
    )
    if resultado.returncode != 0:
        raise RuntimeError(
            "Fallo `alembic upgrade head` sobre la base de pruebas:\n"
            f"STDOUT:\n{resultado.stdout}\nSTDERR:\n{resultado.stderr}"
        )


@pytest.fixture(scope="session")
def postgres() -> Iterator[dict[str, object]]:
    config = asegurar_postgres()
    _configurar_entorno(config)
    _aplicar_migraciones(config)
    yield config
    limpieza = config.get("cleanup")
    if callable(limpieza):
        limpieza()


@pytest.fixture(scope="session")
def motor_migrador(postgres: dict[str, object]) -> Iterator[Engine]:
    motor = create_engine(str(postgres["migration_url"]), pool_pre_ping=True)
    yield motor
    motor.dispose()


@pytest.fixture(scope="session")
def motor_app(postgres: dict[str, object]) -> Iterator[Engine]:
    motor = create_engine(str(postgres["app_url"]), pool_pre_ping=True)
    yield motor
    motor.dispose()


@pytest.fixture(autouse=True)
def base_limpia(postgres: dict[str, object], motor_migrador: Engine) -> Iterator[None]:
    with motor_migrador.begin() as conexion:
        conexion.execute(
            text(
                "TRUNCATE TABLE audit_logs, intentos_acceso, refresh_tokens, "
                "usuarios_roles, usuarios, roles, empleados, ubicaciones, areas, "
                "sedes, categorias RESTART IDENTITY CASCADE"
            )
        )
        for codigo, nombre, descripcion in ROLES_SEMILLA:
            conexion.execute(
                text(
                    "INSERT INTO roles (id, codigo, nombre, descripcion) "
                    "VALUES (gen_random_uuid(), :codigo, :nombre, :descripcion)"
                ),
                {"codigo": codigo, "nombre": nombre, "descripcion": descripcion},
            )
    yield


@pytest.fixture(scope="session")
def aplicacion(postgres: dict[str, object]):
    from app.main import app

    return app


@pytest.fixture
async def cliente(aplicacion) -> Iterator[httpx.AsyncClient]:
    transporte = httpx.ASGITransport(app=aplicacion)
    async with httpx.AsyncClient(transport=transporte, base_url="http://testserver") as http:
        yield http


@pytest.fixture
def sesion_migrador(motor_migrador: Engine) -> Iterator[Session]:
    with Session(motor_migrador) as sesion:
        yield sesion
        sesion.rollback()


@pytest.fixture
def sesion_app(motor_app: Engine) -> Iterator[Session]:
    with Session(motor_app) as sesion:
        yield sesion
        sesion.rollback()


@pytest.fixture
def consulta(motor_migrador: Engine):
    """Consulta directa con conexion nueva (ve los commits de la API)."""

    def _consulta(sql: str, **parametros: object):
        with motor_migrador.connect() as conexion:
            return conexion.execute(text(sql), parametros).all()

    return _consulta


@pytest.fixture
def ejecutar(motor_migrador: Engine):
    """Ejecuta SQL de preparacion con el rol migrador y confirma."""

    def _ejecutar(sql: str, **parametros: object) -> None:
        with motor_migrador.begin() as conexion:
            conexion.execute(text(sql), parametros)

    return _ejecutar


@pytest.fixture
def crear_usuario(motor_migrador: Engine):
    """Crea usuarios de prueba (activos o inactivos) con roles vigentes."""

    from app.config.security import hash_password

    def _crear(
        correo: str,
        *,
        password: str = PASSWORD_PRUEBA,
        roles: tuple[str, ...] = ("tecnico",),
        activo: bool = True,
        nombre: str = "Usuario de Prueba",
    ) -> dict[str, object]:
        with Session(motor_migrador) as sesion:
            fila = sesion.execute(
                text(
                    "INSERT INTO usuarios (id, correo, nombre_completo, hash_password, activo) "
                    "VALUES (gen_random_uuid(), :correo, :nombre, :hash, :activo) "
                    "RETURNING id"
                ),
                {
                    "correo": correo.strip().lower(),
                    "nombre": nombre,
                    "hash": hash_password(password),
                    "activo": activo,
                },
            ).one()
            for codigo in roles:
                sesion.execute(
                    text(
                        "INSERT INTO usuarios_roles (id, usuario_id, rol_id) "
                        "SELECT gen_random_uuid(), :usuario_id, id FROM roles "
                        "WHERE codigo = :codigo"
                    ),
                    {"usuario_id": fila.id, "codigo": codigo},
                )
            sesion.commit()
        return {
            "id": fila.id,
            "correo": correo.strip().lower(),
            "password": password,
            "roles": list(roles),
            "activo": activo,
        }

    return _crear


@pytest.fixture
async def admin(cliente: httpx.AsyncClient, crear_usuario) -> dict[str, object]:
    """Administrador activo con sesion iniciada y roles ordenados."""

    usuario = crear_usuario("admin@inventario.local", roles=("admin",))
    cuerpo, access, refresh = await sesion_valida(
        cliente, "admin@inventario.local", PASSWORD_PRUEBA
    )
    return {
        "usuario": usuario,
        "sesion": cuerpo,
        "access": access,
        "refresh": refresh,
    }


@pytest.fixture
def crear_sede(motor_migrador: Engine):
    from app.models.catalogo import Sede

    def _crear(
        codigo: str = "SEDE",
        *,
        nombre: str | None = None,
        activa: bool = True,
        direccion: str | None = None,
    ) -> dict[str, object]:
        with Session(motor_migrador) as sesion:
            fila = Sede(
                codigo=codigo.upper(),
                nombre=nombre or f"Sede {codigo}",
                direccion=direccion,
                activa=activa,
            )
            sesion.add(fila)
            sesion.commit()
            sesion.refresh(fila)
            return {
                "id": fila.id,
                "codigo": fila.codigo,
                "nombre": fila.nombre,
                "activa": fila.activa,
            }

    return _crear


@pytest.fixture
def crear_area(motor_migrador: Engine):
    from app.models.catalogo import Area

    def _crear(
        sede_id: object,
        codigo: str = "AREA",
        *,
        nombre: str | None = None,
        activa: bool = True,
    ) -> dict[str, object]:
        with Session(motor_migrador) as sesion:
            fila = Area(
                sede_id=sede_id,
                codigo=codigo.upper(),
                nombre=nombre or f"Area {codigo}",
                activa=activa,
            )
            sesion.add(fila)
            sesion.commit()
            sesion.refresh(fila)
            return {
                "id": fila.id,
                "sede_id": fila.sede_id,
                "codigo": fila.codigo,
                "activa": fila.activa,
            }

    return _crear


@pytest.fixture
def crear_ubicacion(motor_migrador: Engine):
    from app.models.catalogo import Ubicacion

    def _crear(
        area_id: object,
        codigo: str = "UBICACION",
        *,
        nombre: str | None = None,
        activa: bool = True,
    ) -> dict[str, object]:
        with Session(motor_migrador) as sesion:
            fila = Ubicacion(
                area_id=area_id,
                codigo=codigo.upper(),
                nombre=nombre or f"Ubicacion {codigo}",
                activa=activa,
            )
            sesion.add(fila)
            sesion.commit()
            sesion.refresh(fila)
            return {
                "id": fila.id,
                "area_id": fila.area_id,
                "codigo": fila.codigo,
                "activa": fila.activa,
            }

    return _crear


@pytest.fixture
def crear_empleado(motor_migrador: Engine):
    from app.models.catalogo import Empleado

    def _crear(
        ubicacion_id: object,
        documento: str = "EMP-001",
        *,
        nombre: str | None = None,
        cargo: str = "Cargo",
        correo: str | None = None,
        activo: bool = True,
    ) -> dict[str, object]:
        with Session(motor_migrador) as sesion:
            fila = Empleado(
                documento=documento.upper(),
                nombre_completo=nombre or f"Empleado {documento}",
                ubicacion_id=ubicacion_id,
                cargo=cargo,
                correo=correo,
                activo=activo,
            )
            sesion.add(fila)
            sesion.commit()
            sesion.refresh(fila)
            return {
                "id": fila.id,
                "documento": fila.documento,
                "ubicacion_id": fila.ubicacion_id,
                "activo": fila.activo,
            }

    return _crear


@pytest.fixture
def crear_categoria(motor_migrador: Engine):
    from app.models.catalogo import Categoria

    def _crear(
        codigo: str = "GEN",
        *,
        nombre: str | None = None,
        esquema: dict[str, object] | None = None,
        activa: bool = True,
    ) -> dict[str, object]:
        with Session(motor_migrador) as sesion:
            fila = Categoria(
                codigo=codigo.upper(),
                nombre=nombre or f"Categoria {codigo}",
                esquema_campos=esquema or {},
                activa=activa,
            )
            sesion.add(fila)
            sesion.commit()
            sesion.refresh(fila)
            return {
                "id": fila.id,
                "codigo": fila.codigo,
                "activa": fila.activa,
                "esquema_campos": fila.esquema_campos,
            }

    return _crear


@pytest.fixture
def jerarquia(crear_sede, crear_area, crear_ubicacion, crear_empleado) -> dict[str, object]:
    """Cadena activa minima sede -> area -> ubicacion -> empleado."""

    sede = crear_sede("SEDE-BASE")
    area = crear_area(sede["id"], "AREA-BASE")
    ubicacion = crear_ubicacion(area["id"], "UBI-BASE")
    empleado = crear_empleado(ubicacion["id"], "DOC-BASE")
    return {
        "sede": sede,
        "area": area,
        "ubicacion": ubicacion,
        "empleado": empleado,
    }
