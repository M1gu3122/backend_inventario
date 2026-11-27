"""Pruebas API para importación CSV."""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from tests.helpers import PASSWORD_PRUEBA, autorizacion, sesion_valida


async def _token_encargado(cliente, crear_usuario) -> str:
    correo = "encargado@importacion.test"
    crear_usuario(correo, roles=("encargado",))
    _, access, _ = await sesion_valida(cliente, correo, PASSWORD_PRUEBA)
    return access


def _crear_datos_base(sesion: Session, usuario_id: uuid.UUID) -> dict:
    """Crea categorías y ubicaciones base para tests."""
    from app.models.catalogo import Area, Categoria, Sede, Ubicacion

    cat = Categoria(codigo="COM", nombre="Computador", esquema_campos={}, activa=True)
    sesion.add(cat)
    sede = Sede(codigo="SEDE1", nombre="Sede Principal", activa=True)
    sesion.add(sede)
    sesion.flush()  # Flush para obtener sede.id
    area = Area(sede_id=sede.id, codigo="AREA1", nombre="Área 1", activa=True)
    sesion.add(area)
    sesion.flush()  # Flush para obtener area.id
    ubi = Ubicacion(area_id=area.id, codigo="UBI1", nombre="Ubicación 1", activa=True)
    sesion.add(ubi)
    sesion.commit()
    return {
        "categoria_id": cat.id,
        "ubicacion_id": ubi.id,
    }


def _csv_bytes(contenido: str) -> bytes:
    return contenido.encode("utf-8")


@pytest.mark.asyncio
@pytest.mark.parametrize("endpoint", ["dry-run", "confirmar"])
async def test_importacion_rechaza_csv_mayor_de_5_mib(cliente, crear_usuario, endpoint):
    """Los dos endpoints limitan la lectura antes de procesar el CSV."""
    token = await _token_encargado(cliente, crear_usuario)
    archivo = b"x" * (5 * 1024 * 1024 + 1)

    respuesta = await cliente.post(
        f"/api/v1/importacion/{endpoint}",
        files={"archivo": ("grande.csv", archivo, "text/csv")},
        data={"sobrescribir_existentes": "false"} if endpoint == "confirmar" else None,
        headers=autorizacion(token),
    )

    assert respuesta.status_code == 422, respuesta.text
    assert "5MB" in respuesta.text


@pytest.mark.asyncio
async def test_importacion_plantilla(cliente, crear_usuario):
    """Descarga de plantilla CSV."""
    token = await _token_encargado(cliente, crear_usuario)
    r = await cliente.get("/api/v1/importacion/plantilla", headers=autorizacion(token))
    assert r.status_code == 200
    data = r.json()
    assert "contenido" in data
    assert "categoria_codigo" in data["contenido"]
    assert "serial" in data["contenido"]


@pytest.mark.asyncio
async def test_importacion_dry_run_valido(cliente, crear_usuario, motor_app):
    """Dry-run con CSV válido crea filas para crear."""
    token = await _token_encargado(cliente, crear_usuario)

    with Session(motor_app) as sesion:
        user = sesion.execute(
            text("SELECT id FROM usuarios WHERE correo = :correo"),
            {"correo": "encargado@importacion.test"},
        ).scalar_one()
        _crear_datos_base(sesion, user)

    csv_content = (
        "categoria_codigo,ubicacion_codigo,marca,modelo,serial,"
        "codigo_externo,proveedor,numero_factura,"
        "valor_compra,fecha_adquisicion,observaciones\n"
        "COM,UBI1,Dell,Latitude 5440,SN-IMPORT-001,EXT-001,Dell Colombia,"
        "FAC-001,5000000,2024-01-15,Equipo importado\n"
    )

    r = await cliente.post(
        "/api/v1/importacion/dry-run",
        files={"archivo": ("test.csv", _csv_bytes(csv_content), "text/csv")},
        headers=autorizacion(token),
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["total_filas"] == 1
    assert data["filas_validas"] == 1
    assert data["filas_invalidas"] == 0
    assert data["filas_crear"] == 1
    assert data["filas_actualizar"] == 0
    assert len(data["detalles"]) == 1
    assert data["detalles"][0]["valida"] is True
    assert data["detalles"][0]["accion"] == "crear"


@pytest.mark.asyncio
async def test_importacion_dry_run_mapeo_columnas(cliente, crear_usuario, motor_app):
    """El dry-run normaliza encabezados de origen y conserva atributos dinámicos."""
    token = await _token_encargado(cliente, crear_usuario)

    with Session(motor_app) as sesion:
        user = sesion.execute(
            text("SELECT id FROM usuarios WHERE correo = :correo"),
            {"correo": "encargado@importacion.test"},
        ).scalar_one()
        base = _crear_datos_base(sesion, user)

    csv_content = (
        "Category,Site,Brand,Model,Serial Number,RAM\nCOM,UBI1,Dell,Latitude,SN-MAPPED-001,16\n"
    )
    mapeo = {
        "categoria_codigo": "Category",
        "ubicacion_codigo": "Site",
        "marca": "Brand",
        "modelo": "Model",
        "serial": "Serial Number",
    }

    respuesta = await cliente.post(
        "/api/v1/importacion/dry-run",
        files={"archivo": ("mapeo.csv", _csv_bytes(csv_content), "text/csv")},
        data={"mapeo_columnas": json.dumps(mapeo)},
        headers=autorizacion(token),
    )

    assert respuesta.status_code == 200, respuesta.text
    fila = respuesta.json()["detalles"][0]["datos"]
    assert fila["serial"] == "SN-MAPPED-001"
    assert fila["categoria_id"] == str(base["categoria_id"])
    assert fila["ubicacion_id"] == str(base["ubicacion_id"])
    assert fila["marca"] == "Dell"
    assert fila["modelo"] == "Latitude"
    assert fila["atributos"] == {"RAM": 16}


@pytest.mark.asyncio
async def test_importacion_mapeo_columnas_rechaza_origenes_invalidos(
    cliente, crear_usuario, motor_app
):
    """Rechaza JSON inválido, fuentes ausentes/duplicadas y encabezados duplicados."""
    token = await _token_encargado(cliente, crear_usuario)

    with Session(motor_app) as sesion:
        user = sesion.execute(
            text("SELECT id FROM usuarios WHERE correo = :correo"),
            {"correo": "encargado@importacion.test"},
        ).scalar_one()
        _crear_datos_base(sesion, user)

    casos = [
        (
            "Category,Site,Brand,Model,Serial Number\nCOM,UBI1,Dell,Latitude,SN-1\n",
            "{",
        ),
        (
            "Category,Site,Brand,Model,Serial Number\nCOM,UBI1,Dell,Latitude,SN-1\n",
            '{"serial":"Missing"}',
        ),
        (
            "categoria_codigo,ubicacion_codigo,marca,modelo,serial\nCOM,UBI1,Dell,Latitude,SN-1\n",
            '{"campo_desconocido":"serial"}',
        ),
        (
            "categoria_codigo,ubicacion_codigo,marca,modelo,serial\nCOM,UBI1,Dell,Latitude,SN-1\n",
            '{"serial":"serial","serial":"serial"}',
        ),
        (
            "Category,Site,Brand,Model,Serial Number,Shared\nCOM,UBI1,Dell,Latitude,SN-1,X\n",
            '{"serial":"Shared","marca":"Shared"}',
        ),
        (
            "categoria_codigo,ubicacion_codigo,marca,modelo,serial,serial\n"
            "COM,UBI1,Dell,Latitude,SN-1,SN-2\n",
            None,
        ),
    ]
    for contenido, mapeo in casos:
        data = {"mapeo_columnas": mapeo} if mapeo is not None else None
        respuesta = await cliente.post(
            "/api/v1/importacion/dry-run",
            files={"archivo": ("invalido.csv", _csv_bytes(contenido), "text/csv")},
            data=data,
            headers=autorizacion(token),
        )
        assert respuesta.status_code == 422, respuesta.text
        assert "mapeo_columnas" in respuesta.text or "duplicados" in respuesta.text


@pytest.mark.asyncio
async def test_importacion_confirmar_reutiliza_mapeo_y_persiste(cliente, crear_usuario, motor_app):
    """Confirmar valida con el mismo mapeo y persiste los datos normalizados."""
    token = await _token_encargado(cliente, crear_usuario)

    with Session(motor_app) as sesion:
        user = sesion.execute(
            text("SELECT id FROM usuarios WHERE correo = :correo"),
            {"correo": "encargado@importacion.test"},
        ).scalar_one()
        _crear_datos_base(sesion, user)

    csv_content = (
        "Category,Site,Brand,Model,Serial Number\nCOM,UBI1,HP,EliteBook,SN-MAPPED-CONFIRM\n"
    )
    mapeo = json.dumps(
        {
            "categoria_codigo": "Category",
            "ubicacion_codigo": "Site",
            "marca": "Brand",
            "modelo": "Model",
            "serial": "Serial Number",
        }
    )
    respuesta = await cliente.post(
        "/api/v1/importacion/confirmar",
        files={"archivo": ("mapeo.csv", _csv_bytes(csv_content), "text/csv")},
        data={"mapeo_columnas": mapeo, "sobrescribir_existentes": "false"},
        headers=autorizacion(token),
    )

    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.json()["creados"] == 1
    from app.models.activo import Activo

    with Session(motor_app) as sesion:
        activo = sesion.query(Activo).filter_by(serial="SN-MAPPED-CONFIRM").one()
        assert activo.marca == "HP"
        assert activo.modelo == "EliteBook"


@pytest.mark.asyncio
async def test_importacion_dry_run_actualiza_existente(cliente, crear_usuario, motor_app):
    """Dry-run detecta serial existente y marca para actualizar."""
    token = await _token_encargado(cliente, crear_usuario)

    from app.models.activo import Activo

    with Session(motor_app) as sesion:
        user = sesion.execute(
            text("SELECT id FROM usuarios WHERE correo = :correo"),
            {"correo": "encargado@importacion.test"},
        ).scalar_one()
        base = _crear_datos_base(sesion, user)
        cat_id = base["categoria_id"]
        ubi_id = base["ubicacion_id"]

        # Crear activo existente
        activo = Activo(
            id=uuid.uuid4(),
            codigo_interno="TI-COM-00001",
            serial="SN-EXISTENTE",
            categoria_id=cat_id,
            ubicacion_id=ubi_id,
            marca="Dell",
            modelo="Latitude",
            estado="disponible",
            creado_por=user,
        )
        sesion.add(activo)
        sesion.commit()

    csv_content = (
        "categoria_codigo,ubicacion_codigo,marca,modelo,serial\nCOM,UBI1,"
        "HP,EliteBook,SN-EXISTENTE\n"
    )

    r = await cliente.post(
        "/api/v1/importacion/dry-run",
        files={"archivo": ("test.csv", _csv_bytes(csv_content), "text/csv")},
        headers=autorizacion(token),
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["filas_actualizar"] == 1
    assert data["detalles"][0]["accion"] == "actualizar"
    assert data["detalles"][0]["activo_existente_id"] is not None


@pytest.mark.asyncio
async def test_importacion_dry_run_errores_validacion(cliente, crear_usuario, motor_app):
    """Dry-run reporta errores por fila."""
    token = await _token_encargado(cliente, crear_usuario)

    with Session(motor_app) as sesion:
        user = sesion.execute(
            text("SELECT id FROM usuarios WHERE correo = :correo"),
            {"correo": "encargado@importacion.test"},
        ).scalar_one()
        _crear_datos_base(sesion, user)

    csv_content = (
        "categoria_codigo,ubicacion_codigo,marca,modelo,serial\n"
        "INVALID,UBI1,Dell,Latitude,SN-001\n"
        "COM,INVALID,HP,EliteBook,SN-002\n"
        "COM,UBI1,,Latitude,SN-003\n"
        "COM,UBI1,HP,,SN-004\n"
        "COM,UBI1,HP,EliteBook,\n"
    )

    r = await cliente.post(
        "/api/v1/importacion/dry-run",
        files={"archivo": ("test.csv", _csv_bytes(csv_content), "text/csv")},
        headers=autorizacion(token),
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["total_filas"] == 5
    assert data["filas_invalidas"] == 5
    assert data["filas_validas"] == 0
    for detalle in data["detalles"]:
        assert detalle["valida"] is False
        assert len(detalle["errores"]) > 0


@pytest.mark.asyncio
async def test_importacion_confirmar_crea_activos(cliente, crear_usuario, motor_app):
    """Confirmar importación crea activos en BD."""
    token = await _token_encargado(cliente, crear_usuario)

    with Session(motor_app) as sesion:
        user = sesion.execute(
            text("SELECT id FROM usuarios WHERE correo = :correo"),
            {"correo": "encargado@importacion.test"},
        ).scalar_one()
        _crear_datos_base(sesion, user)

    csv_content = (
        "categoria_codigo,ubicacion_codigo,marca,modelo,serial,"
        "codigo_externo,proveedor,numero_factura,"
        "valor_compra,fecha_adquisicion,observaciones\n"
        "COM,UBI1,Dell,Latitude 5440,SN-CONFIRM-001,EXT-001,Dell Colombia,"
        "FAC-001,5000000,2024-01-15,Importado OK\n"
        "COM,UBI1,HP,EliteBook 840,SN-CONFIRM-002,EXT-002,HP Colombia,"
        "FAC-002,6000000,2024-02-20,Otro importado\n"
    )

    r = await cliente.post(
        "/api/v1/importacion/confirmar",
        files={"archivo": ("test.csv", _csv_bytes(csv_content), "text/csv")},
        data={"sobrescribir_existentes": "false"},
        headers=autorizacion(token),
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["creados"] == 2
    assert data["actualizados"] == 0
    assert data["total_procesados"] == 2

    # Verificar en BD
    from app.models.activo import Activo

    with Session(motor_app) as sesion:
        activos = (
            sesion.query(Activo)
            .filter(Activo.serial.in_(["SN-CONFIRM-001", "SN-CONFIRM-002"]))
            .all()
        )
        assert len(activos) == 2
        for a in activos:
            assert a.estado == "disponible"
            assert a.marca in ("Dell", "HP")


@pytest.mark.asyncio
async def test_importacion_confirmar_actualiza_existente(cliente, crear_usuario, motor_app):
    """Confirmar con sobrescribir_existentes=true actualiza activos existentes."""
    token = await _token_encargado(cliente, crear_usuario)

    from app.models.activo import Activo

    with Session(motor_app) as sesion:
        user = sesion.execute(
            text("SELECT id FROM usuarios WHERE correo = :correo"),
            {"correo": "encargado@importacion.test"},
        ).scalar_one()
        base = _crear_datos_base(sesion, user)
        cat_id = base["categoria_id"]
        ubi_id = base["ubicacion_id"]

        # Crear activo existente
        activo = Activo(
            id=uuid.uuid4(),
            codigo_interno="TI-COM-00001",
            serial="SN-UPDATE-001",
            categoria_id=cat_id,
            ubicacion_id=ubi_id,
            marca="Dell",
            modelo="Old Model",
            estado="disponible",
            creado_por=user,
        )
        sesion.add(activo)
        sesion.commit()
        activo_id = activo.id

    csv_content = (
        "categoria_codigo,ubicacion_codigo,marca,modelo,serial\nCOM,UBI1,"
        "HP,New Model,SN-UPDATE-001\n"
    )

    # Sin sobrescribir -> debe fallar
    r = await cliente.post(
        "/api/v1/importacion/confirmar",
        files={"archivo": ("test.csv", _csv_bytes(csv_content), "text/csv")},
        data={"sobrescribir_existentes": "false"},
        headers=autorizacion(token),
    )
    assert r.status_code == 409

    # Con sobrescribir -> debe actualizar
    r = await cliente.post(
        "/api/v1/importacion/confirmar",
        files={"archivo": ("test.csv", _csv_bytes(csv_content), "text/csv")},
        data={"sobrescribir_existentes": "true"},
        headers=autorizacion(token),
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["actualizados"] == 1

    with Session(motor_app) as sesion:
        act = sesion.get(Activo, activo_id)
        assert act.modelo == "New Model"
        assert act.marca == "HP"


@pytest.mark.asyncio
async def test_importacion_atributos_dinamicos(cliente, crear_usuario, motor_app):
    """Importación procesa atributos dinámicos."""
    token = await _token_encargado(cliente, crear_usuario)

    from app.models.catalogo import Categoria

    with Session(motor_app) as sesion:
        user = sesion.execute(
            text("SELECT id FROM usuarios WHERE correo = :correo"),
            {"correo": "encargado@importacion.test"},
        ).scalar_one()
        _crear_datos_base(sesion, user)
        # Actualizar categoría con esquema
        cat = sesion.query(Categoria).filter(Categoria.codigo == "COM").one()
        cat.esquema_campos = {"ram_gb": {"tipo": "numero", "requerido": True}}
        sesion.commit()

    csv_content = (
        "categoria_codigo,ubicacion_codigo,marca,modelo,serial,ram_gb,"
        "sistema_operativo\nCOM,UBI1,Dell,Latitude 5440,SN-ATTR-001,16,Windows 11\n"
    )

    r = await cliente.post(
        "/api/v1/importacion/dry-run",
        files={"archivo": ("test.csv", _csv_bytes(csv_content), "text/csv")},
        headers=autorizacion(token),
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["filas_validas"] == 1
    assert data["detalles"][0]["datos"]["atributos"]["ram_gb"] == 16
    assert data["detalles"][0]["datos"]["atributos"]["sistema_operativo"] == "Windows 11"
