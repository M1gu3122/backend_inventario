"""Endpoints de auditoría (solo lectura) y reportes básicos.

Solo accesible para roles ``admin`` y ``auditor`` (permiso auditoria:consultar).
Reportes: inventario, asignados/disponibles/mantenimiento, propuestas pendientes,
vencimientos, responsables, historial, licencias/garantías, mantenimiento y auditoría.
Excluye activos de baja de los totales operativos (RN-175).
Notificaciones MVP: solo in-app (RN-173).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.config.database import get_db
from app.core.deps import ContextoUsuario, requerir_permiso
from app.models.activo import Activo
from app.models.audit_log import AuditLog
from app.models.catalogo import Area, Categoria, Empleado, Sede, Ubicacion
from app.models.garantia import Garantia
from app.models.licencia import Licencia
from app.models.movimiento import Asignacion, Mantenimiento, Movimiento
from app.models.propuesta import Propuesta
from app.schemas.common import Pagina, problem_example

_AUDITOR = requerir_permiso("auditoria:consultar")
ContextoAuditor = Annotated[ContextoUsuario, Depends(_AUDITOR)]
Sesion = Annotated[Session, Depends(get_db)]
Offset = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=100)]

_RESPUESTAS_AUDITOR = {
    401: problem_example(401, "sesion_invalida", "Sesión inválida", "Falta el token de acceso"),
    403: problem_example(
        403,
        "permiso_denegado",
        "Permiso denegado",
        "Solo admin y auditor pueden consultar auditoría",
    ),
    422: problem_example(
        422, "validacion", "Solicitud inválida", "La solicitud contiene campos inválidos"
    ),
}

router = APIRouter(prefix="/api/v1/auditoria", tags=["Auditoría y Reportes"])


# --- Auditoría (append-only, solo lectura) -----------------------------------


@router.get("/logs", response_model=Pagina[dict], responses=_RESPUESTAS_AUDITOR)
async def consultar_auditoria(
    contexto: ContextoAuditor,
    sesion: Sesion,
    accion: str | None = Query(None, description="Filtrar por tipo de acción"),
    entidad_tipo: str | None = Query(None, description="Filtrar por tipo de entidad"),
    entidad_id: Annotated[uuid.UUID | None, Query(description="Filtrar por ID de entidad")] = None,
    actor_id: Annotated[uuid.UUID | None, Query(description="Filtrar por actor (usuario)")] = None,
    desde: Annotated[datetime | None, Query(description="Desde fecha (ISO8601 UTC)")] = None,
    hasta: Annotated[datetime | None, Query(description="Hasta fecha (ISO8601 UTC)")] = None,
    offset: Offset = 0,
    limit: Limit = 20,
) -> Pagina[dict]:
    """Consulta paginada de logs de auditoría (append-only, solo lectura).

    Filtros opcionales: acción, tipo de entidad, ID de entidad, actor, rango de fechas.
    """
    stmt = select(AuditLog).order_by(AuditLog.ocurrido_en.desc())
    count_stmt = select(func.count()).select_from(AuditLog)

    if accion:
        stmt = stmt.where(AuditLog.accion == accion)
        count_stmt = count_stmt.where(AuditLog.accion == accion)
    if entidad_tipo:
        stmt = stmt.where(AuditLog.entidad_tipo == entidad_tipo)
        count_stmt = count_stmt.where(AuditLog.entidad_tipo == entidad_tipo)
    if entidad_id:
        stmt = stmt.where(AuditLog.entidad_id == entidad_id)
        count_stmt = count_stmt.where(AuditLog.entidad_id == entidad_id)
    if actor_id:
        stmt = stmt.where(AuditLog.actor_id == actor_id)
        count_stmt = count_stmt.where(AuditLog.actor_id == actor_id)
    if desde:
        stmt = stmt.where(AuditLog.ocurrido_en >= desde)
        count_stmt = count_stmt.where(AuditLog.ocurrido_en >= desde)
    if hasta:
        stmt = stmt.where(AuditLog.ocurrido_en <= hasta)
        count_stmt = count_stmt.where(AuditLog.ocurrido_en <= hasta)

    stmt = stmt.offset(offset).limit(limit)
    items = list(sesion.scalars(stmt).unique())
    total = sesion.scalar(count_stmt) or 0

    resultados = [
        {
            "id": item.id,
            "accion": item.accion,
            "actor_id": item.actor_id,
            "actor_correo": item.actor_correo,
            "entidad_tipo": item.entidad_tipo,
            "entidad_id": item.entidad_id,
            "detalle": item.detalle,
            "ip": item.ip,
            "creado_en": item.ocurrido_en,
        }
        for item in items
    ]

    return Pagina(items=resultados, total=total, offset=offset, limit=limit)


@router.get("/acciones", response_model=list[str], responses=_RESPUESTAS_AUDITOR)
async def listar_acciones_auditoria(
    contexto: ContextoAuditor,
) -> list[str]:
    """Lista de acciones de auditoría disponibles para filtrar."""
    from app.core.constants import ACCIONES_AUDITORIA

    return sorted(ACCIONES_AUDITORIA)


# --- Reportes básicos (RN-170 a RN-175) --------------------------------------


@router.get("/reportes/kpis", response_model=dict, responses=_RESPUESTAS_AUDITOR)
async def kpis_dashboard(
    contexto: ContextoAuditor,
    sesion: Sesion,
) -> dict:
    """KPIs del panel (RN-170): total, asignados, disponibles, en mantenimiento,
    propuestas pendientes, vencimientos a 30/60/90 días.

    Excluye activos de baja de los totales operativos (RN-175).
    """
    hoy = date.today()
    limite_30 = hoy + timedelta(days=30)
    limite_60 = hoy + timedelta(days=60)
    limite_90 = hoy + timedelta(days=90)

    # Total operativos (sin baja)
    total_operativos = (
        sesion.scalar(select(func.count()).select_from(Activo).where(Activo.estado != "de baja"))
        or 0
    )

    # Por estado (operativos)
    asignados = (
        sesion.scalar(select(func.count()).select_from(Activo).where(Activo.estado == "asignado"))
        or 0
    )
    disponibles = (
        sesion.scalar(select(func.count()).select_from(Activo).where(Activo.estado == "disponible"))
        or 0
    )
    en_mantenimiento = (
        sesion.scalar(
            select(func.count()).select_from(Activo).where(Activo.estado == "en mantenimiento")
        )
        or 0
    )
    en_traslado = (
        sesion.scalar(
            select(func.count()).select_from(Activo).where(Activo.estado == "en traslado")
        )
        or 0
    )
    de_baja = (
        sesion.scalar(select(func.count()).select_from(Activo).where(Activo.estado == "de baja"))
        or 0
    )

    # Propuestas pendientes
    propuestas_pendientes = (
        sesion.scalar(
            select(func.count())
            .select_from(Propuesta)
            .where(Propuesta.estado.in_(["pendiente", "en_revision"]))
        )
        or 0
    )

    # Licencias por vencer
    licencias_30 = (
        sesion.scalar(
            select(func.count())
            .select_from(Licencia)
            .where(Licencia.vigencia_fin >= hoy, Licencia.vigencia_fin <= limite_30)
        )
        or 0
    )
    licencias_60 = (
        sesion.scalar(
            select(func.count())
            .select_from(Licencia)
            .where(Licencia.vigencia_fin > limite_30, Licencia.vigencia_fin <= limite_60)
        )
        or 0
    )
    licencias_90 = (
        sesion.scalar(
            select(func.count())
            .select_from(Licencia)
            .where(Licencia.vigencia_fin > limite_60, Licencia.vigencia_fin <= limite_90)
        )
        or 0
    )

    preventivos_30 = (
        sesion.scalar(
            select(func.count())
            .select_from(Mantenimiento)
            .where(
                Mantenimiento.tipo == "preventivo",
                Mantenimiento.proximo_mantenimiento >= hoy,
                Mantenimiento.proximo_mantenimiento <= limite_30,
            )
        )
        or 0
    )
    preventivos_60 = (
        sesion.scalar(
            select(func.count())
            .select_from(Mantenimiento)
            .where(
                Mantenimiento.tipo == "preventivo",
                Mantenimiento.proximo_mantenimiento > limite_30,
                Mantenimiento.proximo_mantenimiento <= limite_60,
            )
        )
        or 0
    )
    preventivos_90 = (
        sesion.scalar(
            select(func.count())
            .select_from(Mantenimiento)
            .where(
                Mantenimiento.tipo == "preventivo",
                Mantenimiento.proximo_mantenimiento > limite_60,
                Mantenimiento.proximo_mantenimiento <= limite_90,
            )
        )
        or 0
    )

    from app.services.garantia_service import conteos_vencimiento

    garantias_vencimiento = conteos_vencimiento(sesion)

    return {
        "total_operativos": total_operativos,
        "asignados": asignados,
        "disponibles": disponibles,
        "en_mantenimiento": en_mantenimiento,
        "en_traslado": en_traslado,
        "de_baja": de_baja,
        "propuestas_pendientes": propuestas_pendientes,
        "licencias_vencimiento": {
            "a_30_dias": licencias_30,
            "a_60_dias": licencias_60,
            "a_90_dias": licencias_90,
        },
        "garantias_vencimiento": garantias_vencimiento,
        "mantenimientos_preventivos_vencimiento": {
            "a_30_dias": preventivos_30,
            "a_60_dias": preventivos_60,
            "a_90_dias": preventivos_90,
        },
    }


@router.get("/reportes/inventario", response_model=Pagina[dict], responses=_RESPUESTAS_AUDITOR)
async def reporte_inventario(
    contexto: ContextoAuditor,
    sesion: Sesion,
    categoria_id: Annotated[uuid.UUID | None, Query(description="Filtrar por categoría")] = None,
    ubicacion_id: Annotated[uuid.UUID | None, Query(description="Filtrar por ubicación")] = None,
    estado: str | None = Query(None, description="Filtrar por estado"),
    incluir_baja: bool = Query(False, description="Incluir activos de baja"),
    offset: Offset = 0,
    limit: Limit = 20,
) -> Pagina[dict]:
    """Inventario por ubicación, categoría y estado (RN-171).

    Excluye activos de baja por defecto (RN-175).
    """
    stmt = (
        select(
            Activo.id,
            Activo.codigo_interno,
            Activo.serial,
            Activo.marca,
            Activo.modelo,
            Activo.estado,
            Activo.ubicacion_id,
            Activo.categoria_id,
            Activo.valor_compra,
            Activo.fecha_adquisicion,
            Categoria.codigo.label("categoria_codigo"),
            Categoria.nombre.label("categoria_nombre"),
            Ubicacion.codigo.label("ubicacion_codigo"),
            Ubicacion.nombre.label("ubicacion_nombre"),
            Area.codigo.label("area_codigo"),
            Area.nombre.label("area_nombre"),
            Sede.codigo.label("sede_codigo"),
            Sede.nombre.label("sede_nombre"),
        )
        .select_from(Activo)
        .join(Categoria, Activo.categoria_id == Categoria.id)
        .join(Ubicacion, Activo.ubicacion_id == Ubicacion.id)
        .join(Area, Ubicacion.area_id == Area.id)
        .join(Sede, Area.sede_id == Sede.id)
    )

    count_stmt = select(func.count()).select_from(Activo)

    if not incluir_baja:
        stmt = stmt.where(Activo.estado != "de baja")
        count_stmt = count_stmt.where(Activo.estado != "de baja")

    if categoria_id:
        stmt = stmt.where(Activo.categoria_id == categoria_id)
        count_stmt = count_stmt.where(Activo.categoria_id == categoria_id)
    if ubicacion_id:
        stmt = stmt.where(Activo.ubicacion_id == ubicacion_id)
        count_stmt = count_stmt.where(Activo.ubicacion_id == ubicacion_id)
    if estado:
        stmt = stmt.where(Activo.estado == estado)
        count_stmt = count_stmt.where(Activo.estado == estado)

    stmt = stmt.order_by(Activo.codigo_interno).offset(offset).limit(limit)
    items = sesion.execute(stmt).all()
    total = sesion.scalar(count_stmt) or 0

    resultados = [
        {
            "id": item.id,
            "codigo_interno": item.codigo_interno,
            "serial": item.serial,
            "marca": item.marca,
            "modelo": item.modelo,
            "estado": item.estado,
            "valor_compra": item.valor_compra,
            "fecha_adquisicion": item.fecha_adquisicion,
            "categoria": {"codigo": item.categoria_codigo, "nombre": item.categoria_nombre},
            "ubicacion": {
                "codigo": item.ubicacion_codigo,
                "nombre": item.ubicacion_nombre,
                "area": {"codigo": item.area_codigo, "nombre": item.area_nombre},
                "sede": {"codigo": item.sede_codigo, "nombre": item.sede_nombre},
            },
        }
        for item in items
    ]

    return Pagina(items=resultados, total=total, offset=offset, limit=limit)


@router.get(
    "/reportes/activos-por-responsable", response_model=Pagina[dict], responses=_RESPUESTAS_AUDITOR
)
async def reporte_activos_por_responsable(
    contexto: ContextoAuditor,
    sesion: Sesion,
    solo_asignados: bool = Query(True, description="Solo empleados con asignaciones activas"),
    offset: Offset = 0,
    limit: Limit = 20,
) -> Pagina[dict]:
    """Activos por responsable (empleado) (RN-171)."""
    # Subquery para contar activos asignados por empleado
    subq = (
        select(
            Asignacion.empleado_id,
            func.count(Asignacion.id).label("total_asignados"),
            func.count(case((Activo.estado == "asignado", 1))).label("estado_asignado"),
            func.count(case((Activo.estado == "en_mantenimiento", 1))).label(
                "estado_mantenimiento"
            ),
        )
        .join(Activo, Asignacion.activo_id == Activo.id)
        .where(Asignacion.devuelta_en.is_(None))
        .group_by(Asignacion.empleado_id)
        .subquery()
    )

    stmt = (
        select(
            Empleado.id,
            Empleado.documento,
            Empleado.nombre_completo,
            Empleado.cargo,
            Empleado.activo.label("empleado_activo"),
            subq.c.total_asignados,
            subq.c.estado_asignado,
            subq.c.estado_mantenimiento,
            Ubicacion.codigo.label("ubicacion_codigo"),
            Ubicacion.nombre.label("ubicacion_nombre"),
        )
        .select_from(Empleado)
        .outerjoin(subq, Empleado.id == subq.c.empleado_id)
        .join(Ubicacion, Empleado.ubicacion_id == Ubicacion.id)
    )

    count_stmt = select(func.count()).select_from(Empleado)

    if solo_asignados:
        stmt = stmt.where(subq.c.total_asignados > 0)
        count_stmt = count_stmt.where(Empleado.id.in_(select(subq.c.empleado_id)))

    stmt = stmt.order_by(Empleado.nombre_completo).offset(offset).limit(limit)
    items = sesion.execute(stmt).all()
    total = sesion.scalar(count_stmt) or 0

    resultados = [
        {
            "empleado_id": item.id,
            "documento": item.documento,
            "nombre_completo": item.nombre_completo,
            "cargo": item.cargo,
            "empleado_activo": item.empleado_activo,
            "ubicacion": {"codigo": item.ubicacion_codigo, "nombre": item.ubicacion_nombre},
            "total_asignados": item.total_asignados or 0,
            "estado_asignado": item.estado_asignado or 0,
            "estado_mantenimiento": item.estado_mantenimiento or 0,
        }
        for item in items
    ]

    return Pagina(items=resultados, total=total, offset=offset, limit=limit)


@router.get(
    "/reportes/historial-activo/{activo_id}",
    response_model=Pagina[dict],
    responses=_RESPUESTAS_AUDITOR,
)
async def reporte_historial_activo(
    contexto: ContextoAuditor,
    sesion: Sesion,
    activo_id: uuid.UUID,
    offset: Offset = 0,
    limit: Limit = 20,
) -> Pagina[dict]:
    """Historial completo por activo:

    asignaciones, movimientos, mantenimientos, auditoría (RN-171)."""

    # Verificar que el activo existe
    activo = sesion.get(Activo, activo_id)
    if activo is None:
        from app.exceptions.errors import NoEncontrado

        raise NoEncontrado(f"Activo {activo_id} no encontrado")

    stmt = (
        select(Movimiento)
        .where(Movimiento.activo_id == activo_id)
        .order_by(Movimiento.ocurrido_en.desc(), Movimiento.id.desc())
    )
    count_stmt = (
        select(func.count()).select_from(Movimiento).where(Movimiento.activo_id == activo_id)
    )

    stmt = stmt.offset(offset).limit(limit)
    items = list(sesion.scalars(stmt).unique())
    total = sesion.scalar(count_stmt) or 0

    resultados = [
        {
            "id": item.id,
            "tipo": item.tipo,
            "estado_anterior": item.estado_anterior,
            "estado_nuevo": item.estado_nuevo,
            "ocurrido_en": item.ocurrido_en,
            "actor_id": item.actor_id,
            "observacion": item.observacion,
            "ubicacion_origen_id": item.ubicacion_origen_id,
            "ubicacion_destino_id": item.ubicacion_destino_id,
            "asignacion_id": item.asignacion_id,
            "traslado_id": item.traslado_id,
            "mantenimiento_id": item.mantenimiento_id,
            "baja_id": item.baja_id,
        }
        for item in items
    ]

    return Pagina(items=resultados, total=total, offset=offset, limit=limit)


@router.get("/reportes/licencias", response_model=Pagina[dict], responses=_RESPUESTAS_AUDITOR)
async def reporte_licencias(
    contexto: ContextoAuditor,
    sesion: Sesion,
    solo_vigentes: bool = Query(False, description="Solo licencias vigentes hoy"),
    por_vencer: bool = Query(False, description="Solo licencias por vencer (30 días)"),
    offset: Offset = 0,
    limit: Limit = 20,
) -> Pagina[dict]:
    """Licencias y garantías por vencer (RN-171)."""
    from app.services.licencia_service import obtener_resumen_licencias

    resumen = obtener_resumen_licencias(sesion)

    if solo_vigentes:
        hoy = date.today()
        resumen = [r for r in resumen if r["vigencia_inicio"] <= hoy <= r["vigencia_fin"]]
    if por_vencer:
        resumen = [r for r in resumen if r["por_vencer"]]

    # Paginación en memoria
    total = len(resumen)
    paginados = resumen[offset : offset + limit]

    return Pagina(items=paginados, total=total, offset=offset, limit=limit)


@router.get("/reportes/garantias", response_model=Pagina[dict], responses=_RESPUESTAS_AUDITOR)
async def reporte_garantias(
    contexto: ContextoAuditor,
    sesion: Sesion,
    por_vencer: bool = Query(
        False, description="Solo garantías que vencen en los próximos 30 días"
    ),
    offset: Offset = 0,
    limit: Limit = 20,
) -> Pagina[dict]:
    """Garantías por activo, con los identificadores que permiten localizarlo."""
    desde = date.today() if por_vencer else None
    hasta = date.today() + timedelta(days=30) if por_vencer else None
    stmt = select(Garantia, Activo.codigo_interno, Activo.serial).join(
        Activo, Activo.id == Garantia.activo_id
    )
    count = select(func.count()).select_from(Garantia)
    if desde:
        stmt = stmt.where(Garantia.vigencia_fin >= desde, Garantia.vigencia_fin <= hasta)
        count = count.where(Garantia.vigencia_fin >= desde, Garantia.vigencia_fin <= hasta)
    total = sesion.scalar(count) or 0
    filas = sesion.execute(
        stmt.order_by(Garantia.vigencia_fin, Garantia.id).offset(offset).limit(limit)
    ).all()
    items = []
    for garantia, codigo, serial in filas:
        items.append(
            {
                "id": str(garantia.id),
                "activo_id": str(garantia.activo_id),
                "codigo_interno": codigo,
                "serial": serial,
                "proveedor": garantia.proveedor,
                "vigencia_inicio": garantia.vigencia_inicio,
                "vigencia_fin": garantia.vigencia_fin,
                "condiciones": garantia.condiciones,
                "documento_id": str(garantia.documento_id) if garantia.documento_id else None,
                "dias_para_vencer": (garantia.vigencia_fin - date.today()).days,
            }
        )
    return Pagina(items=items, total=total, offset=offset, limit=limit)


@router.get("/reportes/mantenimientos", response_model=Pagina[dict], responses=_RESPUESTAS_AUDITOR)
async def reporte_mantenimientos(
    contexto: ContextoAuditor,
    sesion: Sesion,
    tipo: str | None = Query(None, description="Filtrar por tipo (preventivo|correctivo)"),
    estado: str | None = Query(None, description="Filtrar por estado (abierto|cerrado)"),
    activo_id: Annotated[uuid.UUID | None, Query(description="Filtrar por activo")] = None,
    offset: Offset = 0,
    limit: Limit = 20,
) -> Pagina[dict]:
    """Mantenimientos (RN-171)."""
    from app.models.movimiento import Mantenimiento

    stmt = select(Mantenimiento)
    count_stmt = select(func.count()).select_from(Mantenimiento)

    if tipo:
        stmt = stmt.where(Mantenimiento.tipo == tipo)
        count_stmt = count_stmt.where(Mantenimiento.tipo == tipo)
    if estado:
        stmt = stmt.where(Mantenimiento.estado == estado)
        count_stmt = count_stmt.where(Mantenimiento.estado == estado)
    if activo_id:
        stmt = stmt.where(Mantenimiento.activo_id == activo_id)
        count_stmt = count_stmt.where(Mantenimiento.activo_id == activo_id)

    stmt = stmt.order_by(Mantenimiento.fecha_inicio.desc()).offset(offset).limit(limit)
    items = list(sesion.scalars(stmt).unique())
    total = sesion.scalar(count_stmt) or 0

    resultados = [
        {
            "id": item.id,
            "activo_id": item.activo_id,
            "tipo": item.tipo,
            "descripcion": item.descripcion,
            "estado": item.estado,
            "estado_activo_previo": item.estado_activo_previo,
            "fecha_inicio": item.fecha_inicio,
            "fecha_cierre": item.fecha_cierre,
            "proveedor": item.proveedor,
            "tecnico": item.tecnico,
            "costo": item.costo,
            "proximo_mantenimiento": item.proximo_mantenimiento,
            "referencia_documental": item.referencia_documental,
        }
        for item in items
    ]

    return Pagina(items=resultados, total=total, offset=offset, limit=limit)


@router.get("/reportes/propuestas", response_model=Pagina[dict], responses=_RESPUESTAS_AUDITOR)
async def reporte_propuestas(
    contexto: ContextoAuditor,
    sesion: Sesion,
    estado: str | None = Query(None, description="Filtrar por estado"),
    offset: Offset = 0,
    limit: Limit = 20,
) -> Pagina[dict]:
    """Propuestas pendientes y su estado (RN-171)."""
    stmt = select(Propuesta)
    count_stmt = select(func.count()).select_from(Propuesta)

    if estado:
        stmt = stmt.where(Propuesta.estado == estado)
        count_stmt = count_stmt.where(Propuesta.estado == estado)

    stmt = stmt.order_by(Propuesta.creado_en.desc()).offset(offset).limit(limit)
    items = list(sesion.scalars(stmt).unique())
    total = sesion.scalar(count_stmt) or 0

    resultados = [
        {
            "id": item.id,
            "estado": item.estado,
            "origen": item.origen,
            "categoria_id": item.categoria_id,
            "activo_creado_id": item.activo_creado_id,
            "candidato_duplicado_id": item.candidato_duplicado_id,
            "activo_vinculado_id": item.activo_vinculado_id,
            "forzado": item.forzado,
            "revisado_por": item.revisado_por,
            "revisado_en": item.revisado_en,
            "motivo_rechazo": item.motivo_rechazo,
            "creado_por": item.creado_por,
            "creado_en": item.creado_en,
        }
        for item in items
    ]

    return Pagina(items=resultados, total=total, offset=offset, limit=limit)


# --- Notificaciones in-app MVP (RN-173) --------------------------------------


@router.get("/notificaciones", response_model=list[dict], responses=_RESPUESTAS_AUDITOR)
async def obtener_notificaciones(
    contexto: ContextoAuditor,
    sesion: Sesion,
) -> list[dict]:
    """Notificaciones in-app para el usuario actual (MVP).

    Incluye: licencias por vencer, propuestas pendientes, activos en mantenimiento,
    mantenimientos próximos, propuestas asignadas al usuario (si es encargado).
    """
    es_encargado = "encargado" in contexto.roles
    notificaciones = []

    # Licencias por vencer (próximos 30 días)
    licencias_por_vencer = (
        sesion.execute(
            select(Licencia)
            .where(
                Licencia.vigencia_fin >= date.today(),
                Licencia.vigencia_fin <= date.today() + timedelta(days=30),
            )
            .order_by(Licencia.vigencia_fin)
        )
        .scalars()
        .all()
    )

    for lic in licencias_por_vencer:
        dias = (lic.vigencia_fin - date.today()).days
        notificaciones.append(
            {
                "tipo": "licencia_por_vencer",
                "prioridad": "alta" if dias <= 7 else "media",
                "titulo": f"Licencia por vencer: {lic.producto}",
                "mensaje": (
                    f"La licencia '{lic.producto}' ({lic.proveedor}) vence en {dias} días "
                    f"({lic.vigencia_fin})."
                ),
                "entidad_tipo": "licencia",
                "entidad_id": str(lic.id),
                "fecha": datetime.now().isoformat(),
            }
        )

    garantias_proximas = sesion.execute(
        select(Garantia, Activo.codigo_interno)
        .join(Activo, Activo.id == Garantia.activo_id)
        .where(
            Garantia.vigencia_fin >= date.today(),
            Garantia.vigencia_fin <= date.today() + timedelta(days=30),
        )
        .order_by(Garantia.vigencia_fin)
    ).all()
    for garantia, codigo in garantias_proximas:
        dias = (garantia.vigencia_fin - date.today()).days
        notificaciones.append(
            {
                "tipo": "garantia_por_vencer",
                "prioridad": "alta" if dias <= 7 else "media",
                "titulo": f"Garantía por vencer: {codigo}",
                "mensaje": (
                    f"La garantía de {codigo} ({garantia.proveedor}) vence en {dias} días "
                    f"({garantia.vigencia_fin})."
                ),
                "entidad_tipo": "garantia",
                "entidad_id": str(garantia.id),
                "fecha": datetime.now().isoformat(),
            }
        )

    # Propuestas pendientes (solo para encargado)
    if es_encargado:
        propuestas_pendientes = (
            sesion.execute(
                select(Propuesta)
                .where(Propuesta.estado == "pendiente")
                .order_by(Propuesta.creado_en)
            )
            .scalars()
            .all()
        )

        for prop in propuestas_pendientes:
            notificaciones.append(
                {
                    "tipo": "propuesta_pendiente",
                    "prioridad": "media",
                    "titulo": "Nueva propuesta pendiente de revisión",
                    "mensaje": f"Propuesta {prop.id} ({prop.estado}) esperando revisión.",
                    "entidad_tipo": "propuesta",
                    "entidad_id": str(prop.id),
                    "fecha": prop.creado_en.isoformat(),
                }
            )

    # Correctivos abiertos con fecha próxima conservan la alerta de 15 días.
    mantenimientos_proximos = (
        sesion.execute(
            select(Mantenimiento)
            .where(
                Mantenimiento.estado == "abierto",
                Mantenimiento.tipo == "correctivo",
                Mantenimiento.proximo_mantenimiento.is_not(None),
                Mantenimiento.proximo_mantenimiento >= date.today(),
                Mantenimiento.proximo_mantenimiento <= date.today() + timedelta(days=15),
            )
            .order_by(Mantenimiento.proximo_mantenimiento)
        )
        .scalars()
        .all()
    )

    # El próximo preventivo pertenece al historial de mantenimiento y puede
    # seguir vigente aunque el trabajo que lo programó ya esté cerrado.
    preventivos_proximos = sesion.execute(
        select(Mantenimiento, Activo.codigo_interno)
        .join(Activo, Activo.id == Mantenimiento.activo_id)
        .where(
            Mantenimiento.tipo == "preventivo",
            Mantenimiento.proximo_mantenimiento >= date.today(),
            Mantenimiento.proximo_mantenimiento <= date.today() + timedelta(days=90),
        )
        .order_by(Mantenimiento.proximo_mantenimiento, Mantenimiento.id)
    ).all()
    for mantenimiento, codigo in preventivos_proximos:
        dias = (mantenimiento.proximo_mantenimiento - date.today()).days
        notificaciones.append(
            {
                "tipo": "mantenimiento_preventivo_programado",
                "prioridad": "alta" if dias <= 30 else "media" if dias <= 60 else "baja",
                "titulo": f"Mantenimiento preventivo programado: {codigo}",
                "mensaje": (
                    f"El activo {codigo} tiene mantenimiento preventivo programado para "
                    f"{mantenimiento.proximo_mantenimiento} (en {dias} días)."
                ),
                "entidad_tipo": "mantenimiento",
                "entidad_id": str(mantenimiento.id),
                "fecha": datetime.now().isoformat(),
            }
        )

    for mant in mantenimientos_proximos:
        dias = (mant.proximo_mantenimiento - date.today()).days
        notificaciones.append(
            {
                "tipo": "mantenimiento_proximo",
                "prioridad": "alta" if dias <= 3 else "media",
                "titulo": "Mantenimiento programado próximo",
                "mensaje": (
                    f"Mantenimiento {mant.tipo} para activo {mant.activo_id} en {dias} días."
                ),
                "entidad_tipo": "mantenimiento",
                "entidad_id": str(mant.id),
                "fecha": datetime.now().isoformat(),
            }
        )

    # Ordenar por prioridad y fecha
    prioridad_orden = {"alta": 0, "media": 1, "baja": 2}
    notificaciones.sort(key=lambda n: (prioridad_orden.get(n["prioridad"], 3), n["fecha"]))

    return notificaciones[:50]  # Limitar a 50 notificaciones


Routers = (router,)

__all__ = ["Routers"]
