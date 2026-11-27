"""Registro y consulta de intentos de acceso."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.constants import RESULTADOS_INTENTO
from app.models.intento_acceso import IntentoAcceso


def crear(
    sesion: Session,
    *,
    correo: str,
    ocurrido_en: datetime,
    resultado: str,
    usuario_id: uuid.UUID | None = None,
    ip: str | None = None,
) -> IntentoAcceso:
    if resultado not in RESULTADOS_INTENTO:
        raise ValueError(f"Resultado de intento invalido: {resultado}")
    intento = IntentoAcceso(
        correo=correo,
        usuario_id=usuario_id,
        ocurrido_en=ocurrido_en,
        resultado=resultado,
        ip=ip,
    )
    sesion.add(intento)
    sesion.flush()
    return intento


def ultimo_exito(sesion: Session, correo: str) -> datetime | None:
    return sesion.scalar(
        select(func.max(IntentoAcceso.ocurrido_en)).where(
            func.lower(IntentoAcceso.correo) == correo,
            IntentoAcceso.resultado == "exito",
        )
    )


def contar_fallos_desde(
    sesion: Session,
    *,
    correo: str,
    ventana_inicio: datetime,
    referencia: datetime | None,
) -> int:
    """Cuenta fallos elegibles dentro de la ventana movil de 15 minutos."""

    condiciones = [
        func.lower(IntentoAcceso.correo) == correo,
        IntentoAcceso.resultado == "fallo",
        IntentoAcceso.ocurrido_en >= ventana_inicio,
    ]
    if referencia is not None:
        condiciones.append(IntentoAcceso.ocurrido_en >= referencia)
    return int(
        sesion.scalar(select(func.count()).select_from(IntentoAcceso).where(*condiciones)) or 0
    )
