"""Consulta documental y solicitud de reproceso; nunca recibe archivos."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.config.database import get_db
from app.config.settings import get_settings
from app.core.deps import ContextoUsuario, ip_cliente, requerir_permiso
from app.documents.configuracion import estado_configuracion, fuentes_configuradas
from app.documents.contracts import ReferenciaDocumento, TipoDocumento
from app.documents.local_source import ErrorFuenteDocumento
from app.documents.registro import registrar
from app.exceptions.errors import Conflicto, ErrorAplicacion, NoEncontrado
from app.schemas.common import Pagina, problem_example
from app.schemas.documento import (
    ConfiguracionDocumentalSalida,
    DocumentoDetalleSalida,
    DocumentoRegistroEntrada,
    DocumentoRegistroSalida,
    DocumentoSalida,
)
from app.services import documento_service

_LECTURA = requerir_permiso("documentos:ver")
_CONFIGURAR = requerir_permiso("ocr:configurar")
ContextoLectura = Annotated[ContextoUsuario, Depends(_LECTURA)]
ContextoAdmin = Annotated[ContextoUsuario, Depends(_CONFIGURAR)]
Sesion = Annotated[Session, Depends(get_db)]
Ip = Annotated[str | None, Depends(ip_cliente)]
Offset = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=100)]

_ERROR = {
    401: problem_example(401, "sesion_invalida", "Sesion invalida", "Falta el token de acceso"),
    403: problem_example(403, "permiso_denegado", "Permiso denegado", "Rol sin acceso"),
    404: problem_example(404, "no_encontrado", "No encontrado", "El documento no existe"),
    409: problem_example(
        409, "conflicto", "Estado incompatible", "El documento no se puede reprocesar ahora"
    ),
    422: problem_example(422, "validacion", "Solicitud invalida", "Filtro o pagina invalida"),
}

router = APIRouter(prefix="/api/v1/documentos", tags=["Documentos"], responses=_ERROR)


@router.get("", response_model=Pagina[DocumentoSalida])
def listar(
    contexto: ContextoLectura,
    sesion: Sesion,
    estado: Annotated[
        str | None,
        Query(pattern="^(pendiente|procesando|procesado|error)$"),
    ] = None,
    tipo: Annotated[
        str | None,
        Query(pattern="^(factura|orden_compra|acta|certificado_garantia)$"),
    ] = None,
    offset: Offset = 0,
    limit: Limit = 20,
) -> Pagina[DocumentoSalida]:
    items, total = documento_service.listar(
        sesion, estado=estado, tipo=tipo, offset=offset, limit=limit
    )
    return Pagina(
        items=[DocumentoSalida.model_validate(item) for item in items],
        total=total,
        offset=offset,
        limit=limit,
    )


@router.get("/configuracion", response_model=ConfiguracionDocumentalSalida)
def consultar_configuracion(contexto: ContextoAdmin) -> ConfiguracionDocumentalSalida:
    """Informa qué fuentes y proveedores se configuraron, sin devolver credenciales."""
    return ConfiguracionDocumentalSalida(**estado_configuracion(get_settings()))


@router.post(
    "",
    response_model=DocumentoRegistroSalida,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        503: problem_example(
            503,
            "fuente_no_disponible",
            "Fuente no disponible",
            "No se pudo consultar la fuente documental",
        )
    },
)
def registrar_referencia(
    entrada: DocumentoRegistroEntrada, contexto: ContextoAdmin, sesion: Sesion
) -> DocumentoRegistroSalida:
    """Registra una referencia existente y deja el OCR al worker."""
    with httpx.Client(timeout=10, follow_redirects=False) as cliente:
        try:
            fuente = fuentes_configuradas(get_settings(), cliente).get(entrada.fuente)
            if fuente is None:
                raise Conflicto("La fuente seleccionada no está configurada")
            contenido = fuente.leer(entrada.clave)
        except ErrorFuenteDocumento as exc:
            raise NoEncontrado("El archivo no está disponible en la fuente configurada") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise ErrorAplicacion(
                "No se pudo consultar la fuente documental",
                status_code=503,
                code="fuente_no_disponible",
                title="Fuente no disponible",
            ) from exc
    referencia = ReferenciaDocumento(
        contenido.clave,
        contenido.nombre,
        contenido.mime_type,
        len(contenido.contenido),
        contenido.sha256,
        contenido.enlace,
    )
    identificador, creado = registrar(
        sesion,
        correo=contexto.usuario.correo,
        fuente=entrada.fuente,
        referencia=referencia,
        tipo=TipoDocumento(entrada.tipo),
    )
    return DocumentoRegistroSalida(id=identificador, creado=creado)


@router.get("/{documento_id}", response_model=DocumentoDetalleSalida)
def obtener(
    documento_id: UUID, contexto: ContextoLectura, sesion: Sesion
) -> DocumentoDetalleSalida:
    documento = documento_service.obtener(sesion, documento_id)
    return DocumentoDetalleSalida.model_validate(documento)


@router.post(
    "/{documento_id}/reprocesar",
    response_model=DocumentoSalida,
    status_code=status.HTTP_202_ACCEPTED,
)
def reprocesar(
    documento_id: UUID,
    contexto: ContextoAdmin,
    sesion: Sesion,
    ip: Ip,
) -> DocumentoSalida:
    """Devuelve el documento a la cola persistente; solo admin y únicamente en estado error."""
    documento = documento_service.reprocesar(
        sesion, documento_id=documento_id, contexto=contexto, ip=ip
    )
    return DocumentoSalida.model_validate(documento)
