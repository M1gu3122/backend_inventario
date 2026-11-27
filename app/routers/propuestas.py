"""REST manual de propuestas; todas las operaciones son exclusivas de encargado."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config.database import get_db
from app.core.deps import ContextoUsuario, ip_cliente, requerir_permiso
from app.schemas.common import Pagina, ProblemDetail
from app.schemas.propuesta import (
    AprobarEntrada,
    AprobarLoteEntrada,
    EstadoPropuesta,
    Justificacion,
    LoteSalida,
    PropuestaGuardar,
    PropuestaSalida,
    RechazarEntrada,
    RevisionEntrada,
    VincularEntrada,
)
from app.services import propuesta_service as servicio

Contexto = Annotated[ContextoUsuario, Depends(requerir_permiso("propuestas:revisar"))]
Sesion = Annotated[Session, Depends(get_db)]
Ip = Annotated[str | None, Depends(ip_cliente)]
PROBLEMA = ProblemDetail.model_json_schema()
PROBLEMA["properties"]["errors"]["anyOf"][0]["items"] = PROBLEMA.pop("$defs")["ErrorCampo"]
RESPUESTAS = {
    estado: {
        "description": descripcion,
        "content": {"application/problem+json": {"schema": PROBLEMA}},
    }
    for estado, descripcion in {
        401: "Sesion invalida o usuario inactivo.",
        500: "Error interno generico; no expone trazas ni credenciales.",
        403: "Solo encargado; admin sin encargado, tecnico y auditor no tienen acceso.",
        404: "No existe la propuesta, categoria o activo referenciado.",
        409: "Estado terminal, revision pendiente, duplicado, contador agotado "
        "o conflicto de integridad; rollback completo.",
        422: "Cuerpo, campo, revision, motivo, justificacion o atributos "
        "dinamicos invalidos; rollback completo.",
    }.items()
}
router = APIRouter(prefix="/api/v1/propuestas", tags=["Propuestas"], responses=RESPUESTAS)


class DuplicadoSalida(BaseModel):
    tipo: Literal["activo", "propuesta"]
    id: UUID


@router.get("", response_model=Pagina[PropuestaSalida])
def listar(
    contexto: Contexto,
    sesion: Sesion,
    estado: EstadoPropuesta | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    """Solo encargado: coleccion paginada y filtrada por estado."""
    items, total = servicio.listar(sesion, estado=estado, offset=offset, limit=limit)
    return Pagina(
        items=[PropuestaSalida.model_validate(p) for p in items],
        total=total,
        offset=offset,
        limit=limit,
    )


@router.post("", response_model=PropuestaSalida, status_code=201)
def crear(datos: PropuestaGuardar, contexto: Contexto, sesion: Sesion, ip: Ip):
    """Solo encargado: crea borrador manual pendiente, incluso incompleto. Nunca crea activo."""
    return servicio.crear(sesion, datos=datos, contexto=contexto, ip=ip)


@router.post("/aprobar-lote", response_model=LoteSalida)
def aprobar_lote(datos: AprobarLoteEntrada, contexto: Contexto, sesion: Sesion, ip: Ip):
    """Solo encargado: aprueba IDs distintos ya revisados individualmente, incluido el propio autor.

    Una sola transaccion; UUID comun sin tabla de lotes. Cualquier error revierte propuestas,
    activos, contadores y auditoria. Forzar exige justificacion y conserva unicidades duras.
    """
    items, lote_id = servicio.aprobar(
        sesion, propuesta_ids=datos.propuesta_ids, datos=datos, contexto=contexto, ip=ip, lote=True
    )
    return LoteSalida(
        lote_aprobacion_id=lote_id, items=[PropuestaSalida.model_validate(p) for p in items]
    )


@router.get("/{propuesta_id}", response_model=PropuestaSalida)
def obtener(propuesta_id: UUID, contexto: Contexto, sesion: Sesion):
    """Solo encargado: consulta datos, revisiones, decisiones y vinculos trazables."""
    return servicio.obtener(sesion, propuesta_id)


@router.put("/{propuesta_id}", response_model=PropuestaSalida)
def guardar(
    propuesta_id: UUID, datos: PropuestaGuardar, contexto: Contexto, sesion: Sesion, ip: Ip
):
    """Solo encargado: reemplaza el borrador completo; omitir campos los restablece a null/default.

    Cada valor cambiado invalida su revision; cambiar categoria invalida atributos.
    Un cambio exige otra revision humana antes de decidir. Aprobada/rechazada son inmutables.
    """
    return servicio.guardar(
        sesion, propuesta_id=propuesta_id, datos=datos, contexto=contexto, ip=ip
    )


@router.get("/{propuesta_id}/duplicados", response_model=Pagina[DuplicadoSalida])
def duplicados(
    propuesta_id: UUID,
    contexto: Contexto,
    sesion: Sesion,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    """Solo encargado: candidatos actuales por serial/codigo o proveedor+factura, trim/mayusculas.

    Incluye activos y otras propuestas pendiente/en_revision; no fusiona ni escribe.
    candidato_duplicado_id conserva el primer activo detectado en la ultima mutacion pertinente.
    """
    items = servicio.duplicados(sesion, servicio.obtener(sesion, propuesta_id))
    return Pagina[DuplicadoSalida](
        items=[DuplicadoSalida.model_validate(p) for p in items[offset : offset + limit]],
        total=len(items),
        offset=offset,
        limit=limit,
    )


@router.post("/{propuesta_id}/revisar", response_model=PropuestaSalida)
def revisar(propuesta_id: UUID, datos: RevisionEntrada, contexto: Contexto, sesion: Sesion, ip: Ip):
    """Solo encargado: revisa campos actuales y pasa a en_revision; registra actor/UTC por campo.

    Permite reabrir duplicada con revision auditada; limpia vinculo y revisiones anteriores
    al reabrir. Aprobar exige serial, numero_factura y valor_compra revisados incluso nulos.
    La revision es individual: no existe revision por lote ni autoaprobacion.
    """
    return servicio.revisar(
        sesion, propuesta_id=propuesta_id, datos=datos, contexto=contexto, ip=ip
    )


@router.post("/{propuesta_id}/aprobar", response_model=PropuestaSalida)
def aprobar(propuesta_id: UUID, datos: AprobarEntrada, contexto: Contexto, sesion: Sesion, ip: Ip):
    """Solo encargado, incluido autor: aprueba tras revision humana explicita del valor actual.

    Valida contrato B2, categoria y atributos dinamicos. Crea activo disponible con serial
    normalizado unico y codigo automatico/categoria inmutables; guarda activo_creado_id.
    Posibles duplicados requieren forzar=true y justificacion; no omite serial/codigo unicos.
    """
    items, _ = servicio.aprobar(
        sesion, propuesta_ids=[propuesta_id], datos=datos, contexto=contexto, ip=ip
    )
    return items[0]


@router.post("/{propuesta_id}/rechazar", response_model=PropuestaSalida)
def rechazar(
    propuesta_id: UUID, datos: RechazarEntrada, contexto: Contexto, sesion: Sesion, ip: Ip
):
    """Solo encargado: rechaza tras revision humana explicita con motivo; conserva propuesta
    terminal."""
    return servicio.rechazar(
        sesion, propuesta_id=propuesta_id, datos=datos, contexto=contexto, ip=ip
    )


@router.post("/{propuesta_id}/duplicada", response_model=PropuestaSalida)
def marcar_duplicada(
    propuesta_id: UUID, datos: Justificacion, contexto: Contexto, sesion: Sesion, ip: Ip
):
    """Solo encargado: marca duplicada con justificacion auditada; conserva propuesta sin crear
    activo."""
    return servicio.marcar_duplicada(
        sesion, propuesta_id=propuesta_id, datos=datos, contexto=contexto, ip=ip
    )


@router.post("/{propuesta_id}/vincular", response_model=PropuestaSalida)
def vincular(
    propuesta_id: UUID, datos: VincularEntrada, contexto: Contexto, sesion: Sesion, ip: Ip
):
    """Solo encargado: vincula un activo existente con justificacion y queda duplicada; nunca
    fusiona."""
    return servicio.marcar_duplicada(
        sesion, propuesta_id=propuesta_id, datos=datos, contexto=contexto, ip=ip, vincular=True
    )
