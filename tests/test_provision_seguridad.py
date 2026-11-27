"""Defensas del aprovisionamiento externo: nunca truncar demo/produccion."""

from __future__ import annotations

import pytest

from tests.provision_postgres import _verificar_postgres_16, asegurar_postgres

HOST_SIN_SERVICIO = "127.0.0.1:1"


def _url(usuario: str, base: str, puerto: str = HOST_SIN_SERVICIO) -> str:
    return f"postgresql+psycopg://{usuario}:secreto@{puerto}/{base}"


def _configurar(monkeypatch, app_url: str, mig_url: str, confirmacion: str | None) -> None:
    monkeypatch.setenv("TEST_DATABASE_URL", app_url)
    monkeypatch.setenv("TEST_MIGRATION_DATABASE_URL", mig_url)
    if confirmacion is None:
        monkeypatch.delenv("TEST_ALLOW_RESET_DATABASE", raising=False)
    else:
        monkeypatch.setenv("TEST_ALLOW_RESET_DATABASE", confirmacion)


def test_rechaza_base_demo_antes_de_conectar(monkeypatch) -> None:
    _configurar(
        monkeypatch,
        _url("inventario_app", "inventario_it_demo"),
        _url("inventario_migrador", "inventario_it_demo"),
        "inventario_it_demo",
    )
    with pytest.raises(RuntimeError) as error:
        asegurar_postgres()
    assert "inequivoco de pruebas" in str(error.value)


def test_rechaza_base_produccion_antes_de_conectar(monkeypatch) -> None:
    _configurar(
        monkeypatch,
        _url("inventario_app", "inventario_produccion"),
        _url("inventario_migrador", "inventario_produccion"),
        "inventario_produccion",
    )
    with pytest.raises(RuntimeError) as error:
        asegurar_postgres()
    assert "inequivoco de pruebas" in str(error.value)


def test_exige_confirmacion_explicita_antes_de_conectar(monkeypatch) -> None:
    _configurar(
        monkeypatch,
        _url("inventario_app", "inventario_it_test"),
        _url("inventario_migrador", "inventario_it_test"),
        None,
    )
    with pytest.raises(RuntimeError) as error:
        asegurar_postgres()
    assert "TEST_ALLOW_RESET_DATABASE=inventario_it_test" in str(error.value)


def test_confirmacion_con_otra_base_es_rechazada(monkeypatch) -> None:
    _configurar(
        monkeypatch,
        _url("inventario_app", "inventario_it_test"),
        _url("inventario_migrador", "inventario_it_test"),
        "otra_base",
    )
    with pytest.raises(RuntimeError) as error:
        asegurar_postgres()
    assert "TEST_ALLOW_RESET_DATABASE=inventario_it_test" in str(error.value)


def test_rechaza_instancias_distintas_sin_conectar(monkeypatch) -> None:
    _configurar(
        monkeypatch,
        _url("inventario_app", "inventario_it_test", "127.0.0.1:1"),
        _url("inventario_migrador", "inventario_it_test", "127.0.0.1:2"),
        "inventario_it_test",
    )
    with pytest.raises(RuntimeError) as error:
        asegurar_postgres()
    assert "mismo host, puerto y base" in str(error.value)


def test_rechaza_bases_distintas_sin_conectar(monkeypatch) -> None:
    _configurar(
        monkeypatch,
        _url("inventario_app", "inventario_it_test"),
        _url("inventario_migrador", "inventario_it_test_2"),
        "inventario_it_test",
    )
    with pytest.raises(RuntimeError) as error:
        asegurar_postgres()
    assert "mismo host, puerto y base" in str(error.value)


def test_rechaza_motor_no_postgres(monkeypatch) -> None:
    _configurar(monkeypatch, "sqlite:///tmp/test.db", "sqlite:///tmp/test.db", "test")
    with pytest.raises(RuntimeError) as error:
        asegurar_postgres()
    assert "PostgreSQL con psycopg 3" in str(error.value)


def test_configuracion_valida_llega_a_verificar_version(monkeypatch) -> None:
    _configurar(
        monkeypatch,
        _url("inventario_app", "inventario_it_test"),
        _url("inventario_migrador", "inventario_it_test"),
        "inventario_it_test",
    )
    with pytest.raises(RuntimeError) as error:
        asegurar_postgres()
    # Supera la validacion y falla al conectar: no se migra ni se trunca.
    assert "No fue posible verificar PostgreSQL 16" in str(error.value)


def test_version_real_es_postgresql_16(postgres, consulta) -> None:
    _verificar_postgres_16(str(postgres["app_url"]), "el rol de la aplicacion")
    fila = consulta("SELECT current_setting('server_version_num')::int AS version")[0]
    assert 160000 <= fila.version < 170000
