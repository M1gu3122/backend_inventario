from __future__ import annotations

import hashlib
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.documents import (
    MAXIMO_BYTES_DOCUMENTO,
    DocumentoOCR,
    ElementoPropuestoOCR,
    ErrorFuenteDocumento,
    FuenteCarpetaLocal,
)


def test_fuente_local_devuelve_metadatos_hash_y_contenido(tmp_path):
    contenido = b"%PDF-1.7\ncontenido de prueba"
    (tmp_path / "factura.pdf").write_bytes(contenido)
    fuente = FuenteCarpetaLocal(tmp_path)

    documento = fuente.leer("factura.pdf")

    assert documento.clave == "factura.pdf"
    assert documento.nombre == "factura.pdf"
    assert documento.mime_type == "application/pdf"
    assert documento.contenido == contenido
    assert documento.sha256 == hashlib.sha256(contenido).hexdigest()


def test_fuente_local_lista_solo_archivos_admitidos_y_en_orden(tmp_path):
    (tmp_path / "b.pdf").write_bytes(b"%PDF-1.7\nB")
    carpeta = tmp_path / "subcarpeta"
    carpeta.mkdir()
    (carpeta / "a.png").write_bytes(b"\x89PNG\r\n\x1a\nA")
    (tmp_path / "ignorado.txt").write_text("sin soporte")
    fuente = FuenteCarpetaLocal(tmp_path)

    referencias = fuente.listar()

    assert [referencia.clave for referencia in referencias] == ["b.pdf", "subcarpeta/a.png"]
    assert all(not referencia.enlace for referencia in referencias)


@pytest.mark.parametrize("clave", ["", ".", "..", "../secreto.pdf", "sub/../../secreto.pdf"])
def test_fuente_local_rechaza_rutas_fuera_de_la_raiz(tmp_path, clave):
    fuente = FuenteCarpetaLocal(tmp_path)

    with pytest.raises(ErrorFuenteDocumento):
        fuente.leer(clave)


def test_fuente_local_rechaza_directorio_inexistente(tmp_path):
    fuente = FuenteCarpetaLocal(tmp_path)

    with pytest.raises(ErrorFuenteDocumento, match="no existe"):
        fuente.leer("no-existe.pdf")


@pytest.mark.parametrize(
    ("nombre", "contenido"),
    [
        ("notas.txt", b"texto"),
        ("factura.pdf", b"no es un pdf"),
        ("vacio.pdf", b""),
    ],
)
def test_fuente_local_rechaza_tipo_contenido_o_archivo_invalido(tmp_path, nombre, contenido):
    (tmp_path / nombre).write_bytes(contenido)
    fuente = FuenteCarpetaLocal(tmp_path)

    with pytest.raises(ErrorFuenteDocumento):
        fuente.leer(nombre)


def test_fuente_local_rechaza_archivo_mayor_al_limite(tmp_path):
    (tmp_path / "grande.pdf").write_bytes(b"%PDF-" + b"x" * MAXIMO_BYTES_DOCUMENTO)
    fuente = FuenteCarpetaLocal(tmp_path)

    with pytest.raises(ErrorFuenteDocumento, match="4 MB"):
        fuente.leer("grande.pdf")


def test_contrato_ocr_limita_paginas_confianzas_y_campos_desconocidos():
    assert DocumentoOCR(paginas=2, elementos=[]).paginas == 2
    with pytest.raises(ValidationError):
        DocumentoOCR(paginas=3)
    with pytest.raises(ValidationError):
        ElementoPropuestoOCR(confianzas_campos={"serial": 1.01})
    with pytest.raises(ValidationError):
        ElementoPropuestoOCR(campo_no_permitido="valor")


def test_documento_sharepoint_exige_enlace_https_y_conserva_metadatos(
    motor_migrador, crear_usuario
):
    actor = crear_usuario("documento@pruebas.local")
    documento_id = uuid4()
    insertar = text(
        "INSERT INTO documentos "
        "(id,tipo,fuente,clave_fuente,enlace,nombre,mime_type,sha256,tamanio_bytes,registrado_por) "
        "VALUES (:id,'factura',:fuente,:clave,:enlace,'factura.pdf','application/pdf',"
        ":hash,5,:actor)"
    )
    with motor_migrador.begin() as conexion:
        conexion.execute(
            insertar,
            {
                "id": documento_id,
                "fuente": "sharepoint",
                "clave": "item-123",
                "enlace": "https://tenant.sharepoint.com/sites/inventario/factura.pdf",
                "hash": "a" * 64,
                "actor": actor["id"],
            },
        )
        with pytest.raises(IntegrityError), conexion.begin_nested():
            conexion.execute(
                insertar,
                {
                    "id": uuid4(),
                    "fuente": "sharepoint",
                    "clave": "item-124",
                    "enlace": "http://no-seguro/factura.pdf",
                    "hash": "b" * 64,
                    "actor": actor["id"],
                },
            )
        with pytest.raises(DBAPIError), conexion.begin_nested():
            conexion.execute(
                text("UPDATE documentos SET enlace='https://otro.enlace/doc.pdf' WHERE id=:id"),
                {"id": documento_id},
            )
        with pytest.raises(DBAPIError), conexion.begin_nested():
            conexion.execute(text("DELETE FROM documentos WHERE id=:id"), {"id": documento_id})
