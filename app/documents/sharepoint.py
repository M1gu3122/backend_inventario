"""Fuente Microsoft Graph de solo lectura para una carpeta de SharePoint."""

from __future__ import annotations

import hashlib
from urllib.parse import quote, urlsplit

import httpx

from app.documents.contracts import (
    MAXIMO_BYTES_DOCUMENTO,
    ContenidoDocumento,
    ReferenciaDocumento,
)
from app.documents.local_source import _TIPOS_POR_EXTENSION, ErrorFuenteDocumento

_GRAPH = "https://graph.microsoft.com"
_REDIRECCIONES = {301, 302, 303, 307, 308}


class FuenteSharePoint:
    def __init__(
        self,
        cliente: httpx.Client,
        tenant: str,
        aplicacion: str,
        secreto: str,
        biblioteca: str,
        carpeta: str,
    ) -> None:
        self.cliente = cliente
        self.tenant = tenant
        self.aplicacion = aplicacion
        self.secreto = secreto
        self.base = f"{_GRAPH}/v1.0/drives/{quote(biblioteca, safe='')}/items"
        self.carpeta = carpeta

    def _autorizar(self) -> dict[str, str]:
        respuesta = self.cliente.post(
            f"https://login.microsoftonline.com/{quote(self.tenant, safe='')}/oauth2/v2.0/token",
            data={
                "client_id": self.aplicacion,
                "client_secret": self.secreto,
                "scope": f"{_GRAPH}/.default",
                "grant_type": "client_credentials",
            },
        )
        respuesta.raise_for_status()
        return {"Authorization": f"Bearer {respuesta.json()['access_token']}"}

    def _archivos(self, cabeceras: dict[str, str]):
        url = f"{self.base}/{quote(self.carpeta, safe='')}/children"
        visitadas = set()
        while url:
            if not url.startswith(self.base + "/") or url in visitadas:
                raise ErrorFuenteDocumento("Paginación inválida de SharePoint")
            visitadas.add(url)
            respuesta = self.cliente.get(url, headers=cabeceras)
            respuesta.raise_for_status()
            datos = respuesta.json()
            yield from (item for item in datos["value"] if "file" in item)
            url = datos.get("@odata.nextLink")

    def listar(self) -> list[ReferenciaDocumento]:
        cabeceras = self._autorizar()
        referencias = []
        for item in self._archivos(cabeceras):
            try:
                documento = self._descargar(item, cabeceras)
            except ErrorFuenteDocumento:
                continue
            referencias.append(
                ReferenciaDocumento(
                    documento.clave,
                    documento.nombre,
                    documento.mime_type,
                    len(documento.contenido),
                    documento.sha256,
                    documento.enlace,
                )
            )
        return referencias

    def leer(self, clave: str) -> ContenidoDocumento:
        if clave in {".", ".."}:
            raise ErrorFuenteDocumento("Identificador de SharePoint inválido")
        cabeceras = self._autorizar()
        respuesta = self.cliente.get(f"{self.base}/{quote(clave, safe='')}", headers=cabeceras)
        respuesta.raise_for_status()
        item = respuesta.json()
        if item.get("parentReference", {}).get("id") != self.carpeta or "file" not in item:
            raise ErrorFuenteDocumento("El archivo no pertenece a la carpeta configurada")
        return self._descargar(item, cabeceras)

    def _descargar(self, item: dict, cabeceras: dict[str, str]) -> ContenidoDocumento:
        nombre = item["name"]
        extension = "." + nombre.rsplit(".", 1)[-1].lower() if "." in nombre else ""
        enlace = item.get("webUrl")
        if (
            extension not in _TIPOS_POR_EXTENSION
            or not 0 < item.get("size", 0) <= MAXIMO_BYTES_DOCUMENTO
            or not enlace
            or urlsplit(enlace).scheme != "https"
        ):
            raise ErrorFuenteDocumento("Archivo de SharePoint fuera del contrato documental")
        clave = item["id"]
        url = f"{self.base}/{quote(clave, safe='')}/content"
        with self.cliente.stream("GET", url, headers=cabeceras, follow_redirects=False) as r:
            if r.status_code in _REDIRECCIONES:
                descarga = r.headers.get("location", "")
            else:
                descarga = None
                contenido = _leer_limitado(r)
        if descarga is not None:
            destino = urlsplit(descarga)
            if destino.scheme != "https" or not destino.hostname or destino.username is not None:
                raise ErrorFuenteDocumento("URL de descarga no válida")
            with self.cliente.stream("GET", descarga, follow_redirects=False) as r:
                contenido = _leer_limitado(r)
        mime, firma = _TIPOS_POR_EXTENSION[extension]
        if not contenido.startswith(firma):
            raise ErrorFuenteDocumento("El contenido no coincide con el tipo de archivo")
        return ContenidoDocumento(
            clave, nombre, mime, contenido, hashlib.sha256(contenido).hexdigest(), enlace
        )


def _leer_limitado(respuesta: httpx.Response) -> bytes:
    respuesta.raise_for_status()
    contenido = bytearray()
    for bloque in respuesta.iter_bytes(chunk_size=65536):
        if len(contenido) + len(bloque) > MAXIMO_BYTES_DOCUMENTO:
            raise ErrorFuenteDocumento("El documento supera el límite de 4 MiB")
        contenido.extend(bloque)
    return bytes(contenido)
