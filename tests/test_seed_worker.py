"""Seed idempotente, worker inicial y esquema reproducible."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

from tests.helpers import iniciar_sesion

RAIZ_BACKEND = Path(__file__).resolve().parents[1]
DEMO_PASSWORD = "Demo-Password-2026"


def _entorno(**extra: str) -> dict[str, str]:
    entorno = {**os.environ, **extra}
    entorno["PYTHONPATH"] = str(RAIZ_BACKEND)
    return entorno


def _ejecutar_modulo(
    modulo: str, *argumentos: str, **extra_env: str
) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", modulo, *argumentos],
        cwd=RAIZ_BACKEND,
        env=_entorno(**extra_env),
        capture_output=True,
        text=True,
        timeout=180,
    )


def test_seed_demo_es_idempotente(consulta) -> None:
    primero = _ejecutar_modulo("app.core.seed", APP_ENV="demo", DEMO_PASSWORD=DEMO_PASSWORD)
    assert primero.returncode == 0, primero.stderr
    assert "5 creados" in primero.stdout
    assert DEMO_PASSWORD not in primero.stdout + primero.stderr

    usuarios = consulta("SELECT count(*) AS total FROM usuarios")[0].total
    roles = consulta("SELECT count(*) AS total FROM roles")[0].total
    assert usuarios == 5
    assert roles == 4

    segundo = _ejecutar_modulo("app.core.seed", APP_ENV="demo", DEMO_PASSWORD=DEMO_PASSWORD)
    assert segundo.returncode == 0, segundo.stderr
    assert "0 creados" in segundo.stdout
    assert consulta("SELECT count(*) AS total FROM usuarios")[0].total == usuarios
    assert consulta("SELECT count(*) AS total FROM roles")[0].total == roles


def test_seed_demo_no_se_ejecuta_en_produccion(consulta) -> None:
    resultado = _ejecutar_modulo(
        "app.core.seed",
        APP_ENV="production",
        DEMO_PASSWORD=DEMO_PASSWORD,
        COOKIE_SECURE="true",
    )
    assert resultado.returncode == 2
    assert "produccion" in resultado.stderr
    assert consulta("SELECT count(*) AS total FROM usuarios")[0].total == 0


def test_seed_exige_password_de_entorno() -> None:
    entorno = _entorno(APP_ENV="demo", DEMO_PASSWORD="")
    resultado = subprocess.run(
        [sys.executable, "-m", "app.core.seed"],
        cwd=RAIZ_BACKEND,
        env=entorno,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert resultado.returncode == 2
    assert "DEMO_PASSWORD" in resultado.stderr


async def test_login_con_usuarios_demo(cliente: httpx.AsyncClient) -> None:
    _ejecutar_modulo("app.core.seed", APP_ENV="demo", DEMO_PASSWORD=DEMO_PASSWORD)
    respuesta = await iniciar_sesion(cliente, "encargado@inventario.local", DEMO_PASSWORD)
    assert respuesta.status_code == 200
    assert respuesta.json()["user"]["roles"] == ["encargado"]


def test_worker_arranca_y_espera() -> None:
    proceso = subprocess.Popen(
        [sys.executable, "-m", "app.workers", "--intervalo", "0.2"],
        cwd=RAIZ_BACKEND,
        env=_entorno(APP_ENV="test"),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        time.sleep(2)
        assert proceso.poll() is None, "el worker termino en lugar de esperar"
    finally:
        proceso.terminate()
        salida, _ = proceso.communicate(timeout=15)
    assert "Worker de INVENTARIO_IT iniciado" in salida


def test_worker_check() -> None:
    resultado = _ejecutar_modulo("app.workers", "--check", APP_ENV="test")
    assert resultado.returncode == 0, resultado.stderr
    assert "Comprobacion de arranque completada" in resultado.stderr


def test_seed_en_proceso_para_cobertura(motor_app) -> None:
    from sqlalchemy.orm import Session

    from app.core.seed import ejecutar_seed

    with Session(motor_app) as sesion:
        resultado = ejecutar_seed(sesion, DEMO_PASSWORD)
    assert resultado["usuarios_creados"] == 5
    with Session(motor_app) as sesion:
        repetido = ejecutar_seed(sesion, DEMO_PASSWORD)
    assert repetido["usuarios_creados"] == 0
    assert repetido["usuarios_existentes"] == 5


def test_worker_en_proceso_para_cobertura() -> None:
    from app.workers.__main__ import main as worker_main

    assert worker_main(["--check"]) == 0
