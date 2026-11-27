"""CRUD logico de catalogos con jerarquia activa, bloqueos y auditoria.

Reglas B1:
* Los codigos se normalizan con ``strip`` + mayusculas y son unicos sin
  distinguir mayusculas (global o dentro del padre, segun el recurso).
* Crear o reactivar exige la cadena completa de padres activa.
* Cambiar el padre solo se permite sin hijos activos; inactivar un padre con
  hijos activos devuelve 409 y nunca propaga el cambio.
* La fila propia y los padres se bloquean con ``FOR UPDATE`` para que una
  creacion concurrente de hijos y una inactivacion no se crucen.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.exceptions.errors import Conflicto, NoEncontrado, ValidacionError
from app.models.catalogo import Area, Categoria, Empleado, Sede, Ubicacion
from app.models.movimiento import Asignacion
from app.repositories import audit_repo


@dataclass(frozen=True)
class DefinicionCatalogo:
    clave: str
    entidad_tipo: str
    etiqueta: str
    modelo: type[Any]
    campo_codigo: str
    campos_busqueda: tuple[str, ...]
    campo_activo: str = "activa"
    padre: DefinicionCatalogo | None = None
    campo_padre: str | None = None
    unicidad: str = "global"
    codigo_alfabetico: bool = False


SEDES = DefinicionCatalogo(
    clave="sedes",
    entidad_tipo="sede",
    etiqueta="Sede",
    modelo=Sede,
    campo_codigo="codigo",
    campos_busqueda=("codigo", "nombre", "direccion"),
)
AREAS = DefinicionCatalogo(
    clave="areas",
    entidad_tipo="area",
    etiqueta="Area",
    modelo=Area,
    campo_codigo="codigo",
    campos_busqueda=("codigo", "nombre"),
    padre=SEDES,
    campo_padre="sede_id",
    unicidad="padre",
)
UBICACIONES = DefinicionCatalogo(
    clave="ubicaciones",
    entidad_tipo="ubicacion",
    etiqueta="Ubicacion",
    modelo=Ubicacion,
    campo_codigo="codigo",
    campos_busqueda=("codigo", "nombre"),
    padre=AREAS,
    campo_padre="area_id",
    unicidad="padre",
)
EMPLEADOS = DefinicionCatalogo(
    clave="empleados",
    entidad_tipo="empleado",
    etiqueta="Empleado",
    modelo=Empleado,
    campo_codigo="documento",
    campos_busqueda=("documento", "nombre_completo", "cargo", "correo"),
    campo_activo="activo",
    padre=UBICACIONES,
    campo_padre="ubicacion_id",
)
CATEGORIAS = DefinicionCatalogo(
    clave="categorias",
    entidad_tipo="categoria",
    etiqueta="Categoria",
    modelo=Categoria,
    campo_codigo="codigo",
    campos_busqueda=("codigo", "nombre"),
    codigo_alfabetico=True,
)

# Hijos que impiden inactivar o mover a un padre: (modelo, FK, columna activa).
HIJOS: dict[str, tuple[tuple[type[Any], str, str], ...]] = {
    "sedes": ((Area, "sede_id", "activa"),),
    "areas": ((Ubicacion, "area_id", "activa"),),
    "ubicaciones": ((Empleado, "ubicacion_id", "activo"),),
}

_PATRON_ALFABETICO = re.compile(r"^[A-Z]+$")


def _escapar_busqueda(texto: str) -> str:
    return texto.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _filtros(
    definicion: DefinicionCatalogo,
    *,
    q: str | None,
    activo: bool | None,
    padre_id: uuid.UUID | None,
) -> list[Any]:
    filtros: list[Any] = []
    if q:
        patron = f"%{_escapar_busqueda(q)}%"
        filtros.append(
            or_(
                *(
                    getattr(definicion.modelo, campo).ilike(patron, escape="\\")
                    for campo in definicion.campos_busqueda
                )
            )
        )
    if activo is not None:
        filtros.append(getattr(definicion.modelo, definicion.campo_activo).is_(activo))
    if padre_id is not None and definicion.campo_padre is not None:
        filtros.append(getattr(definicion.modelo, definicion.campo_padre) == padre_id)
    return filtros


def listar(
    sesion: Session,
    definicion: DefinicionCatalogo,
    *,
    q: str | None,
    activo: bool | None,
    padre_id: uuid.UUID | None,
    offset: int,
    limit: int,
) -> tuple[list[Any], int]:
    filtros = _filtros(definicion, q=q, activo=activo, padre_id=padre_id)
    total = sesion.scalar(select(func.count()).select_from(definicion.modelo).where(*filtros))
    consulta = (
        select(definicion.modelo)
        .where(*filtros)
        .order_by(definicion.modelo.creado_en.desc(), definicion.modelo.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return list(sesion.scalars(consulta)), int(total or 0)


def obtener(sesion: Session, definicion: DefinicionCatalogo, recurso_id: uuid.UUID) -> Any:
    obj = sesion.get(definicion.modelo, recurso_id)
    if obj is None:
        raise NoEncontrado(
            f"No existe un registro de {definicion.etiqueta.lower()} con ese identificador"
        )
    return obj


def _bloquear(sesion: Session, definicion: DefinicionCatalogo, recurso_id: uuid.UUID) -> Any | None:
    consulta = select(definicion.modelo).where(definicion.modelo.id == recurso_id).with_for_update()
    return sesion.scalars(consulta).one_or_none()


def _validar_cadena_activa(
    sesion: Session,
    definicion: DefinicionCatalogo,
    recurso_id: uuid.UUID,
    *,
    exigir_activo: bool,
) -> Any:
    obj = _bloquear(sesion, definicion, recurso_id)
    if obj is None:
        raise Conflicto(f"La referencia a {definicion.etiqueta.lower()} no existe")
    if exigir_activo and not getattr(obj, definicion.campo_activo):
        raise Conflicto(f"La {definicion.etiqueta.lower()} de la jerarquia esta inactiva")
    if definicion.padre is not None:
        assert definicion.campo_padre is not None
        _validar_cadena_activa(
            sesion,
            definicion.padre,
            getattr(obj, definicion.campo_padre),
            exigir_activo=exigir_activo,
        )
    return obj


def _validar_jerarquia(
    sesion: Session, definicion: DefinicionCatalogo, valores: dict[str, Any], *, activo: bool
) -> None:
    if definicion.padre is None:
        return
    assert definicion.campo_padre is not None
    _validar_cadena_activa(
        sesion,
        definicion.padre,
        valores[definicion.campo_padre],
        exigir_activo=activo,
    )


def _contar_hijos_activos(
    sesion: Session, definicion: DefinicionCatalogo, recurso_id: uuid.UUID
) -> int:
    total = 0
    for modelo_hijo, campo_fk, campo_activo in HIJOS.get(definicion.clave, ()):
        total += int(
            sesion.scalar(
                select(func.count())
                .select_from(modelo_hijo)
                .where(
                    getattr(modelo_hijo, campo_fk) == recurso_id,
                    getattr(modelo_hijo, campo_activo).is_(True),
                )
            )
            or 0
        )
    return total


def _datos_normalizados(definicion: DefinicionCatalogo, datos: dict[str, Any]) -> dict[str, Any]:
    valores = dict(datos)
    codigo = valores.get(definicion.campo_codigo)
    if codigo is not None:
        normalizado = str(codigo).strip().upper()
        if definicion.codigo_alfabetico and not _PATRON_ALFABETICO.match(normalizado):
            raise ValidacionError(
                errors=[
                    {
                        "field": definicion.campo_codigo,
                        "message": "El codigo de categoria solo admite letras A-Z",
                    }
                ]
            )
        valores[definicion.campo_codigo] = normalizado
    for opcional in ("direccion", "correo"):
        if opcional in valores and isinstance(valores[opcional], str):
            texto = valores[opcional].strip()
            valores[opcional] = texto or None
    return valores


def _verificar_unicidad(
    sesion: Session,
    definicion: DefinicionCatalogo,
    valores: dict[str, Any],
    *,
    excluir_id: uuid.UUID | None = None,
) -> None:
    columna = getattr(definicion.modelo, definicion.campo_codigo)
    codigo = str(valores[definicion.campo_codigo]).upper()
    consulta = select(definicion.modelo.id).where(func.upper(func.btrim(columna)) == codigo)
    if definicion.unicidad == "padre":
        assert definicion.campo_padre is not None
        consulta = consulta.where(
            getattr(definicion.modelo, definicion.campo_padre) == valores[definicion.campo_padre]
        )
    if excluir_id is not None:
        consulta = consulta.where(definicion.modelo.id != excluir_id)
    if sesion.scalar(consulta) is not None:
        raise Conflicto(
            f"El codigo ya esta registrado para {definicion.etiqueta.lower()} en el ambito indicado"
        )


def _snapshot(obj: Any) -> dict[str, Any]:
    resultado: dict[str, Any] = {}
    for columna in obj.__table__.columns:
        valor = getattr(obj, columna.name)
        if isinstance(valor, uuid.UUID):
            valor = str(valor)
        elif isinstance(valor, datetime):
            valor = valor.isoformat()
        elif isinstance(valor, dict):
            valor = dict(valor)
        resultado[columna.name] = valor
    return resultado


def _auditar(
    sesion: Session,
    definicion: DefinicionCatalogo,
    *,
    accion: str,
    obj: Any,
    detalle: dict[str, Any],
    actor_id: uuid.UUID,
    actor_correo: str,
    ip: str | None,
) -> None:
    audit_repo.registrar(
        sesion,
        accion=accion,
        actor_id=actor_id,
        actor_correo=actor_correo,
        entidad_tipo=definicion.entidad_tipo,
        entidad_id=obj.id,
        detalle=detalle,
        ip=ip,
    )


def crear(
    sesion: Session,
    definicion: DefinicionCatalogo,
    datos: dict[str, Any],
    *,
    actor_id: uuid.UUID,
    actor_correo: str,
    ip: str | None,
) -> Any:
    valores = _datos_normalizados(definicion, datos)
    valores[definicion.campo_activo] = True
    _validar_jerarquia(sesion, definicion, valores, activo=True)
    _verificar_unicidad(sesion, definicion, valores)

    obj = definicion.modelo(**valores)
    sesion.add(obj)
    try:
        sesion.flush()
        sesion.refresh(obj)
        _auditar(
            sesion,
            definicion,
            accion="catalogo_creado",
            obj=obj,
            detalle={"despues": _snapshot(obj)},
            actor_id=actor_id,
            actor_correo=actor_correo,
            ip=ip,
        )
        sesion.commit()
    except IntegrityError as exc:
        sesion.rollback()
        raise Conflicto(
            f"No fue posible crear {definicion.etiqueta.lower()}: conflicto de integridad"
        ) from exc
    return obj


def actualizar(
    sesion: Session,
    definicion: DefinicionCatalogo,
    recurso_id: uuid.UUID,
    datos: dict[str, Any],
    *,
    actor_id: uuid.UUID,
    actor_correo: str,
    ip: str | None,
) -> Any:
    obj = _bloquear(sesion, definicion, recurso_id)
    if obj is None:
        raise NoEncontrado(
            f"No existe un registro de {definicion.etiqueta.lower()} con ese identificador"
        )
    antes = _snapshot(obj)
    valores = _datos_normalizados(definicion, datos)
    activo_actual = bool(getattr(obj, definicion.campo_activo))
    activo_nuevo = bool(valores[definicion.campo_activo])

    if definicion.padre is not None:
        assert definicion.campo_padre is not None
        padre_nuevo = valores[definicion.campo_padre]
        padre_actual = getattr(obj, definicion.campo_padre)
        if definicion.clave == "empleados" and padre_nuevo != padre_actual:
            # La asignacion tambien bloquea al empleado antes de validar su ubicacion.
            # La consulta posterior al bloqueo ve las asignaciones ya confirmadas.
            asignacion_activa = sesion.scalar(
                select(Asignacion.id)
                .where(Asignacion.empleado_id == obj.id, Asignacion.devuelta_en.is_(None))
                .limit(1)
            )
            if asignacion_activa is not None:
                raise Conflicto(
                    "No se puede cambiar la ubicacion del empleado mientras tenga "
                    "asignaciones activas; debe devolver los activos primero"
                )
        if padre_nuevo != padre_actual and _contar_hijos_activos(sesion, definicion, obj.id):
            raise Conflicto(
                f"No se puede cambiar el padre de {definicion.etiqueta.lower()} "
                "mientras tenga hijos activos"
            )
        _validar_jerarquia(sesion, definicion, valores, activo=activo_nuevo)

    if activo_actual and not activo_nuevo and _contar_hijos_activos(sesion, definicion, obj.id):
        raise Conflicto(
            f"No se puede inactivar {definicion.etiqueta.lower()} mientras tenga hijos activos"
        )

    _verificar_unicidad(sesion, definicion, valores, excluir_id=obj.id)
    for campo, valor in valores.items():
        setattr(obj, campo, valor)
    obj.actualizado_en = utcnow()
    try:
        sesion.flush()
        sesion.refresh(obj)
        _auditar(
            sesion,
            definicion,
            accion="catalogo_actualizado",
            obj=obj,
            detalle={"antes": antes, "despues": _snapshot(obj)},
            actor_id=actor_id,
            actor_correo=actor_correo,
            ip=ip,
        )
        sesion.commit()
    except IntegrityError as exc:
        sesion.rollback()
        raise Conflicto(
            f"No fue posible actualizar {definicion.etiqueta.lower()}: conflicto de integridad"
        ) from exc
    return obj
