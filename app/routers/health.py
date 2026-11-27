"""Sonda de salud del proceso (sin dependencia de base de datos)."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(tags=["Salud"])


@router.get("/health", summary="Estado de la API")
def health() -> dict[str, str]:
    return {"status": "ok"}
