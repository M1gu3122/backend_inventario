"""Matriz de permisos por rol (RN-020..RN-029). La API siempre revalida."""

from __future__ import annotations

from collections.abc import Iterable

from app.core.constants import PERMISOS, ROLES

_ORDEN_ROLES = {codigo: indice for indice, codigo in enumerate(ROLES)}


def ordenar_roles(roles: Iterable[str]) -> list[str]:
    """Orden estable y acumulable de los roles vigentes."""

    return sorted(set(roles), key=lambda codigo: _ORDEN_ROLES.get(codigo, len(ROLES)))


def tiene_permiso(roles: Iterable[str], permiso: str) -> bool:
    """True si alguno de los roles acumulados concede el permiso."""

    permitidos = PERMISOS.get(permiso)
    if permitidos is None:
        raise ValueError(f"Permiso desconocido: {permiso}")
    return bool(permitidos.intersection(roles))


def permisos_efectivos(roles: Iterable[str]) -> list[str]:
    roles = set(roles)
    return sorted(permiso for permiso, permitidos in PERMISOS.items() if permitidos & roles)
