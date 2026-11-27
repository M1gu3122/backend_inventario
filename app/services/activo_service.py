"""Servicio de logica de negocio para activos (etapa B2).

Reglas contractuales:
* Serial obligatorio normalizado (mayusculas y sin espacios marginales).
* Codigo automatico TI-<CAT>-00001 por categoria con serializacion y limite 99999.
* Codigo interno y categoria inmutables.
* Estado inicial disponible, estado no editable directamente.
* Validacion de atributos dinamicos segun esquema de la categoria:
  - {ram_gb: {tipo: numero, requerido: true}}
  - Tipos soportados: texto, numero, booleano, fecha.
  - Creacion: claves requeridas obligatorias y validacion de tipo.
  - Actualizacion: si se proveen atributos, validacion de tipo sobre claves enviadas.
  - Claves no definidas en el esquema permitidas (compatibilidad hacia atras).
  - Registros historicos existentes no se revalidan ante cambios de esquema.
* Acciones de auditoria: activo_creado y activo_actualizado.
* Sin comprobacion manual de permisos CRUD en servicio (enforzado por router/dependencias).
"""

from __future__ import annotations

import re
import uuid
from datetime import date, datetime
from decimal import Decimal
from math import isfinite
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.exceptions.errors import Conflicto, NoEncontrado, ValidacionError
from app.models.activo import Activo
from app.models.catalogo import Categoria
from app.repositories import activo_repo

_TIPOS_SOPORTADOS = frozenset({"texto", "numero", "booleano", "fecha"})
_PATRON_FECHA = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _validar_tipo_valor(clave: str, valor: Any, tipo_esperado: str) -> None:
    if tipo_esperado == "texto":
        if not isinstance(valor, str):
            raise ValueError(
                f"Tipo invalido para campo '{clave}': se esperaba texto, "
                f"recibido {type(valor).__name__}"
            )
    elif tipo_esperado == "numero":
        if (
            isinstance(valor, bool)
            or not isinstance(valor, (int, float))
            or isinstance(valor, float)
            and not isfinite(valor)
        ):
            raise ValueError(
                f"Tipo invalido para campo '{clave}': se esperaba numero, "
                f"recibido {type(valor).__name__}"
            )
    elif tipo_esperado == "booleano":
        if not isinstance(valor, bool):
            raise ValueError(
                f"Tipo invalido para campo '{clave}': se esperaba booleano, "
                f"recibido {type(valor).__name__}"
            )
    elif tipo_esperado == "fecha":
        if isinstance(valor, (date, datetime)):
            return
        if isinstance(valor, str):
            fecha = valor.strip()
            if not _PATRON_FECHA.fullmatch(fecha):
                raise ValueError(
                    f"Tipo invalido para campo '{clave}': formato de fecha invalido "
                    f"(esperado YYYY-MM-DD)"
                )
            try:
                date.fromisoformat(fecha)
            except ValueError as exc:
                raise ValueError(f"Tipo invalido para campo '{clave}': fecha inexistente") from exc
        else:
            raise ValueError(
                f"Tipo invalido para campo '{clave}': se esperaba fecha, "
                f"recibido {type(valor).__name__}"
            )


def validar_atributos_dinamicos(
    esquema_campos: dict[str, Any] | None,
    atributos: dict[str, Any] | None,
    *,
    es_creacion: bool = False,
) -> None:
    """Valida atributos dinamicos contra el esquema_campos de la categoria.

    Forma de esquema_campos: {campo_nombre: {"tipo": "...", "requerido": bool}}
    Tipos aprobados: texto, numero, booleano, fecha.

    Reglas:
    - Si es creacion: las claves con requerido=true deben estar presentes en atributos.
    - Tipos de las claves provistas deben corresponder con el tipo declarado.
    - Claves desconocidas no definidas en el esquema son permitidas para compatibilidad.
    - Si atributos es None y es creacion, se verifica si habia campos requeridos.
    """
    if not esquema_campos or not isinstance(esquema_campos, dict):
        return

    attrs = atributos if isinstance(atributos, dict) else {}

    if es_creacion:
        for campo, config in esquema_campos.items():
            if not isinstance(config, dict):
                continue
            requerido = config.get("requerido", False)
            if requerido and (campo not in attrs or attrs[campo] is None):
                raise ValidacionError(
                    errors=[
                        {
                            "field": f"atributos.{campo}",
                            "message": "El atributo dinamico requerido no fue provisto",
                        }
                    ]
                )

    for clave, valor in attrs.items():
        if clave not in esquema_campos:
            continue
        config = esquema_campos[clave]
        if not isinstance(config, dict):
            continue
        tipo_esperado = config.get("tipo")
        if tipo_esperado not in _TIPOS_SOPORTADOS:
            continue
        if valor is None:
            continue
        try:
            _validar_tipo_valor(clave, valor, tipo_esperado)
        except ValueError as exc:
            raise ValidacionError(
                errors=[{"field": f"atributos.{clave}", "message": str(exc)}]
            ) from exc


def listar(
    sesion: Session,
    *,
    categoria_id: uuid.UUID | None = None,
    estado: str | None = None,
) -> list[Activo]:
    """Lista activos con filtros opcionales."""
    return activo_repo.listar_activos(sesion, categoria_id=categoria_id, estado=estado)


def detalle(sesion: Session, *, activo_id: uuid.UUID) -> Activo:
    """Obtiene un activo por ID. Lanza NoEncontrado si no existe."""
    activo = activo_repo.obtener_por_id_para_actualizar(sesion, activo_id)
    if activo is None:
        raise NoEncontrado(f"No existe un activo con identificador {activo_id}")
    return activo


def crear(
    sesion: Session,
    *,
    usuario_id: uuid.UUID,
    categoria_id: uuid.UUID,
    ubicacion_id: uuid.UUID,
    marca: str,
    modelo: str,
    serial: str,
    codigo_externo: str | None = None,
    proveedor: str | None = None,
    numero_factura: str | None = None,
    valor_compra: Decimal | None = None,
    fecha_adquisicion: date | None = None,
    observaciones: str | None = None,
    atributos: dict[str, Any] | None = None,
    actor_correo: str | None = None,
    ip: str | None = None,
) -> Activo:
    """Crea un nuevo activo.

    Valida la existencia de la categoria y los atributos dinamicos contra su esquema.
    Sin verificaciones de permisos CRUD aqui; el router o dependencias lo gestionan.
    """
    cat = sesion.execute(
        select(Categoria).where(Categoria.id == categoria_id).with_for_update()
    ).scalar_one_or_none()
    if cat is None:
        raise NoEncontrado(f"Categoria {categoria_id} no encontrada")

    validar_atributos_dinamicos(cat.esquema_campos, atributos, es_creacion=True)

    try:
        activo = activo_repo.crear_activo(
            sesion=sesion,
            categoria_id=categoria_id,
            ubicacion_id=ubicacion_id,
            marca=marca,
            modelo=modelo,
            serial=serial,
            codigo_externo=codigo_externo,
            proveedor=proveedor,
            numero_factura=numero_factura,
            valor_compra=valor_compra,
            fecha_adquisicion=fecha_adquisicion,
            observaciones=observaciones,
            creado_por=usuario_id,
            actor_correo=actor_correo,
            ip=ip,
            atributos=atributos,
        )
        sesion.commit()
    except IntegrityError as exc:
        sesion.rollback()
        raise Conflicto("No fue posible crear el activo por un conflicto de integridad") from exc
    return activo


def actualizar(
    sesion: Session,
    *,
    usuario_id: uuid.UUID,
    activo_id: uuid.UUID,
    marca: str | None = None,
    modelo: str | None = None,
    serial: str | None = None,
    ubicacion_id: uuid.UUID | None = None,
    codigo_externo: str | None = None,
    proveedor: str | None = None,
    numero_factura: str | None = None,
    valor_compra: Decimal | None = None,
    fecha_adquisicion: date | None = None,
    observaciones: str | None = None,
    atributos: dict[str, Any] | None = None,
    actor_correo: str | None = None,
    ip: str | None = None,
) -> Activo:
    """Actualiza un activo existente.

    Valida atributos dinamicos provistos contra el esquema de la categoria actual.
    No revalida atributos no provistos ni registros historicos.
    """
    activo = activo_repo.obtener_por_id(sesion, activo_id)
    if activo is None:
        raise NoEncontrado(f"No existe un activo con identificador {activo_id}")

    if atributos is not None:
        cat = sesion.get(Categoria, activo.categoria_id)
        if cat is not None:
            validar_atributos_dinamicos(cat.esquema_campos, atributos, es_creacion=False)

    try:
        actualizado = activo_repo.actualizar_activo(
            sesion=sesion,
            activo_id=activo_id,
            marca=marca,
            modelo=modelo,
            serial=serial,
            ubicacion_id=ubicacion_id,
            codigo_externo=codigo_externo,
            proveedor=proveedor,
            numero_factura=numero_factura,
            valor_compra=valor_compra,
            fecha_adquisicion=fecha_adquisicion,
            observaciones=observaciones,
            actualizado_por=usuario_id,
            actor_correo=actor_correo,
            ip=ip,
            atributos=atributos,
        )
        sesion.commit()
    except IntegrityError as exc:
        sesion.rollback()
        raise Conflicto(
            "No fue posible actualizar el activo por un conflicto de integridad"
        ) from exc
    return actualizado
