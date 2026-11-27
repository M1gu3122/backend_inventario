"""Normalizacion de datos de red para auditoria."""

from __future__ import annotations

import ipaddress


def normalizar_ip(valor: str | None) -> str | None:
    if not valor:
        return None
    try:
        return str(ipaddress.ip_address(valor))
    except ValueError:
        return None


def normalizar_user_agent(valor: str | None) -> str | None:
    if not valor:
        return None
    return valor[:512]
