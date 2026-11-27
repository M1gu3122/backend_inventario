"""Fuente local de solo lectura, confinada a un directorio configurado."""

from __future__ import annotations

import hashlib
from pathlib import Path

from app.documents.contracts import (
    MAXIMO_BYTES_DOCUMENTO,
    ContenidoDocumento,
    ReferenciaDocumento,
)

_TIPOS_POR_EXTENSION = {
    ".pdf": ("application/pdf", b"%PDF-"),
    ".jpg": ("image/jpeg", b"\xff\xd8\xff"),
    ".jpeg": ("image/jpeg", b"\xff\xd8\xff"),
    ".png": ("image/png", b"\x89PNG\r\n\x1a\n"),
}


class ErrorFuenteDocumento(Exception):
    """Archivo ausente, inseguro o fuera del contrato documental local."""


class FuenteCarpetaLocal:
    def __init__(self, raiz: Path, *, maximo_bytes: int = MAXIMO_BYTES_DOCUMENTO):
        try:
            self.raiz = raiz.expanduser().resolve(strict=True)
        except (OSError, ValueError) as exc:
            raise ErrorFuenteDocumento("La carpeta documental local no existe") from exc
        if not self.raiz.is_dir():
            raise ErrorFuenteDocumento("La ruta documental local no es una carpeta")
        self.maximo_bytes = maximo_bytes

    def listar(self) -> list[ReferenciaDocumento]:
        referencias = []
        for archivo in sorted(self.raiz.rglob("*")):
            if not archivo.is_file():
                continue
            try:
                documento = self.leer(archivo.relative_to(self.raiz).as_posix())
            except ErrorFuenteDocumento:
                continue
            referencias.append(
                ReferenciaDocumento(
                    clave=documento.clave,
                    nombre=documento.nombre,
                    mime_type=documento.mime_type,
                    tamanio_bytes=len(documento.contenido),
                    sha256=documento.sha256,
                )
            )
        return referencias

    def leer(self, clave: str) -> ContenidoDocumento:
        relativa = Path(clave)
        if (
            not clave.strip()
            or relativa.is_absolute()
            or any(parte in {".", ".."} for parte in relativa.parts)
        ):
            raise ErrorFuenteDocumento("La clave debe ser una ruta relativa dentro de la carpeta")
        try:
            archivo = (self.raiz / relativa).resolve(strict=True)
            archivo.relative_to(self.raiz)
        except (OSError, ValueError) as exc:
            raise ErrorFuenteDocumento(
                "El documento no existe dentro de la carpeta configurada"
            ) from exc
        if not archivo.is_file():
            raise ErrorFuenteDocumento("La referencia no corresponde a un archivo")
        if archivo.suffix.lower() not in _TIPOS_POR_EXTENSION:
            raise ErrorFuenteDocumento("Solo se admiten PDF, JPEG y PNG")
        try:
            if archivo.stat().st_size > self.maximo_bytes:
                raise ErrorFuenteDocumento("El documento supera el limite de 4 MB")
            contenido = archivo.read_bytes()
        except OSError as exc:
            raise ErrorFuenteDocumento("No se pudo leer el documento local") from exc
        if not contenido:
            raise ErrorFuenteDocumento("El documento esta vacio")
        if len(contenido) > self.maximo_bytes:
            raise ErrorFuenteDocumento("El documento supera el limite de 4 MB")
        mime_type, firma = _TIPOS_POR_EXTENSION[archivo.suffix.lower()]
        if not contenido.startswith(firma):
            raise ErrorFuenteDocumento("El contenido no coincide con el tipo de archivo")
        return ContenidoDocumento(
            clave=archivo.relative_to(self.raiz).as_posix(),
            nombre=archivo.name,
            mime_type=mime_type,
            contenido=contenido,
            sha256=hashlib.sha256(contenido).hexdigest(),
        )
