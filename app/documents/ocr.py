"""Adaptadores OCR. Los campos sin evidencia quedan para revisión humana."""

from __future__ import annotations

import base64
import re
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.parse import urlsplit

import httpx
from pydantic import ValidationError

from app.documents.contracts import (
    MAXIMO_PAGINAS_DOCUMENTO,
    ContenidoDocumento,
    DocumentoOCR,
    ElementoPropuestoOCR,
    OcrProvider,
    TipoDocumento,
)

_VERSION = "2024-11-30"
_CAMPOS_FACTURA = {
    "VendorName": ("proveedor", "valueString"),
    "VendorTaxId": ("nit", "valueString"),
    "InvoiceId": ("numero_factura", "valueString"),
    "InvoiceDate": ("fecha", "valueDate"),
    "SubTotal": ("subtotal", "valueCurrency"),
    "TotalTax": ("iva", "valueCurrency"),
    "InvoiceTotal": ("total", "valueCurrency"),
}
_CAMPOS_ORDEN = {
    "VendorName": ("proveedor", "valueString"),
    "PurchaseOrder": ("numero_orden", "valueString"),
    "InvoiceDate": ("fecha", "valueDate"),
}
_CAMPOS_LINEA = {
    "Description": ("descripcion", "valueString"),
    "Quantity": ("cantidad", "valueNumber"),
    "UnitPrice": ("valor_unitario", "valueCurrency"),
    "Amount": ("valor", "valueCurrency"),
}
_ROTULOS = {
    "factura": {
        "proveedor": "proveedor|razón social",
        "nit": "nit",
        "numero_factura": "factura(?: electrónica)?(?: n[úu]mero| n[°º])?",
        "fecha": "fecha(?: de emisión)?",
        "subtotal": "subtotal",
        "iva": "iva",
        "total": "total(?: a pagar)?",
    },
    "orden_compra": {
        "numero_orden": "orden de compra(?: n[úu]mero| n[°º])?",
        "fecha": "fecha",
        "proveedor": "proveedor",
    },
    "acta": {
        "tipo_acta": "tipo(?: de acta)?",
        "fecha": "fecha",
        "responsable": "responsable",
        "firmas": "firmas?",
    },
    "certificado_garantia": {
        "proveedor": "proveedor",
        "vigencia": "vigencia",
        "condiciones": "condiciones",
    },
}
_SERIAL = re.compile(r"^\s*(?:serial|n[úu]mero de serie|s/n)\s*[:#]\s*(\S.*?)\s*$", re.I)


class ErrorOCR(Exception):
    """El proveedor no pudo entregar una extracción utilizable."""


def _candidatos_factura(elementos: list, campos: dict, confianza: dict) -> list:
    if not elementos:
        elementos = [
            ElementoPropuestoOCR(
                datos={"observaciones": linea.get("descripcion")},
                confianzas_campos={"observaciones": linea["confianzas"]["descripcion"]}
                if "descripcion" in linea["confianzas"]
                else {},
            )
            for linea in campos.get("lineas", [])
        ]
    for elemento in elementos:
        for clave in ("proveedor", "numero_factura"):
            valor = campos.get(clave)
            if isinstance(valor, str) and 0 < len(valor) <= 255:
                elemento.datos[clave] = valor
                if clave in confianza:
                    elemento.confianzas_campos[clave] = confianza[clave]
    return elementos


def _leer_rotulos(lineas, tipo: TipoDocumento, campos: dict, confianza: dict) -> list:
    elementos = []
    seriales = set()
    for texto, puntuacion in lineas:
        for clave, rotulo in _ROTULOS[tipo].items():
            hallado = re.match(rf"^\s*(?:{rotulo})\s*:\s*(.+)", texto, re.I)
            if hallado and clave not in campos:
                campos[clave] = hallado[1].strip()
                if puntuacion is not None:
                    confianza[clave] = puntuacion
        if hallado := _SERIAL.match(texto):
            serial = hallado[1]
            if 0 < len(serial) <= 255 and serial.upper() not in seriales:
                seriales.add(serial.upper())
                elementos.append(
                    ElementoPropuestoOCR(
                        datos={"serial": serial},
                        confianzas_campos={"serial": puntuacion} if puntuacion is not None else {},
                    )
                )
    return elementos


def _extraer_campos(origen: dict, correspondencia: dict) -> tuple[dict, dict]:
    campos = {}
    confianza = {}
    for campo, (nombre, tipo) in correspondencia.items():
        dato = origen.get(campo, {})
        valor = dato.get(tipo)
        if tipo == "valueCurrency" and isinstance(valor, dict):
            valor = valor.get("amount")
        if valor is not None:
            campos[nombre] = valor
            if dato.get("confidence") is not None:
                confianza[nombre] = dato["confidence"]
    return campos, confianza


class AzureOCR:
    def __init__(self, cliente: httpx.Client, endpoint: str, clave: str) -> None:
        self.cliente = cliente
        destino = urlsplit(endpoint)
        if (
            destino.scheme != "https"
            or not destino.hostname
            or destino.username is not None
            or destino.path not in {"", "/"}
            or destino.query
            or destino.fragment
        ):
            raise ValueError("El endpoint OCR debe ser un origen HTTPS")
        self.endpoint = endpoint.rstrip("/")
        self.clave = clave

    def extraer(self, contenido: ContenidoDocumento, tipo: TipoDocumento) -> DocumentoOCR:
        modelo = (
            "prebuilt-invoice"
            if tipo in {TipoDocumento.FACTURA, TipoDocumento.ORDEN_COMPRA}
            else "prebuilt-layout"
        )
        base = f"{self.endpoint}/documentintelligence/documentModels/{modelo}"
        cabeceras = {"Ocp-Apim-Subscription-Key": self.clave}
        respuesta = self.cliente.post(
            f"{base}:analyze",
            headers={**cabeceras, "Content-Type": "application/json"},
            params={"api-version": _VERSION},
            json={"base64Source": base64.b64encode(contenido.contenido).decode("ascii")},
        )
        respuesta.raise_for_status()
        url = respuesta.headers.get("operation-location", "")
        if not url.startswith(f"{base}/analyzeResults/"):
            raise ErrorOCR("Azure devolvió una URL de operación inesperada")
        limite = monotonic() + 120
        while monotonic() < limite:
            consulta = self.cliente.get(url, headers=cabeceras)
            consulta.raise_for_status()
            estado = consulta.json()
            if estado["status"] == "succeeded":
                try:
                    return normalizar_azure(estado["analyzeResult"], tipo)
                except (KeyError, TypeError, ValidationError) as exc:
                    raise ErrorOCR("Respuesta de Azure OCR no utilizable") from exc
            if estado["status"] not in {"notStarted", "running"}:
                break
            sleep(2)
        raise ErrorOCR("La operación OCR de Azure no terminó correctamente")


def normalizar_azure(resultado: dict, tipo: TipoDocumento) -> DocumentoOCR:
    paginas = resultado["pages"]
    documentos = resultado.get("documents") or []
    encontrados = documentos[0].get("fields", {}) if documentos else {}
    correspondencia = {
        TipoDocumento.FACTURA: _CAMPOS_FACTURA,
        TipoDocumento.ORDEN_COMPRA: _CAMPOS_ORDEN,
    }.get(tipo, {})
    campos, confianza = _extraer_campos(encontrados, correspondencia)
    lineas = [(linea["content"], None) for pagina in paginas for linea in pagina.get("lines", [])]
    if not encontrados and not lineas and not resultado.get("tables"):
        raise ErrorOCR("Azure OCR no encontró texto ni campos")
    elementos = _leer_rotulos(lineas, tipo, campos, confianza)
    if tipo in {TipoDocumento.FACTURA, TipoDocumento.ORDEN_COMPRA}:
        lineas_factura = []
        for item in encontrados.get("Items", {}).get("valueArray", []):
            valores, puntajes = _extraer_campos(item.get("valueObject", {}), _CAMPOS_LINEA)
            if valores:
                if len(valores.get("descripcion", "")) > 4000:
                    valores.pop("descripcion")
                    puntajes.pop("descripcion", None)
                lineas_factura.append({**valores, "confianzas": puntajes})
        if lineas_factura:
            campos["lineas"] = lineas_factura
    if tipo == TipoDocumento.FACTURA:
        elementos = _candidatos_factura(elementos, campos, confianza)
    if resultado.get("tables"):
        campos["tablas"] = [
            [
                {
                    "fila": celda["rowIndex"],
                    "columna": celda["columnIndex"],
                    "texto": celda["content"],
                }
                for celda in tabla["cells"]
            ]
            for tabla in resultado["tables"]
        ]
    campos["texto"] = "\n".join(texto for texto, _ in lineas)
    campos["confianzas"] = confianza
    return DocumentoOCR(paginas=len(paginas), campos_documento=campos, elementos=elementos)


class PaddleOCRLocal:
    def __init__(self, predecir: Callable) -> None:
        self.predecir = predecir

    def extraer(self, contenido: ContenidoDocumento, tipo: TipoDocumento) -> DocumentoOCR:
        extension = {"application/pdf": ".pdf", "image/jpeg": ".jpg", "image/png": ".png"}
        lineas = []
        paginas = 0
        with TemporaryDirectory() as directorio:
            archivo = Path(directorio) / ("documento" + extension[contenido.mime_type])
            archivo.write_bytes(contenido.contenido)
            for pagina in self.predecir(str(archivo)):
                paginas += 1
                if paginas > MAXIMO_PAGINAS_DOCUMENTO:
                    raise ErrorOCR("El documento supera el límite de páginas")
                lineas.extend(
                    (texto, float(score))
                    for texto, score in zip(pagina["rec_texts"], pagina["rec_scores"], strict=True)
                )

        campos: dict = {}
        confianza: dict = {}
        if not lineas:
            raise ErrorOCR("PaddleOCR no encontró texto")
        elementos = _leer_rotulos(lineas, tipo, campos, confianza)
        if tipo == TipoDocumento.FACTURA:
            elementos = _candidatos_factura(elementos, campos, confianza)
        campos["texto"] = "\n".join(texto for texto, _ in lineas)
        campos["confianzas"] = confianza
        return DocumentoOCR(paginas=paginas, campos_documento=campos, elementos=elementos)


class OCRConRespaldo:
    def __init__(self, principal: OcrProvider, respaldo: OcrProvider) -> None:
        self.principal = principal
        self.respaldo = respaldo

    def extraer(self, contenido: ContenidoDocumento, tipo: TipoDocumento) -> DocumentoOCR:
        try:
            return self.principal.extraer(contenido, tipo)
        except (ErrorOCR, httpx.HTTPError):
            return self.respaldo.extraer(contenido, tipo)
