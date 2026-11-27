"""Constantes de fases B0-B3, alineadas con las migraciones."""

from __future__ import annotations

ROLES: tuple[str, ...] = ("admin", "encargado", "tecnico", "auditor")

DESCRIPCION_ROLES: dict[str, str] = {
    "admin": "Configuracion, usuarios, roles y catalogos.",
    "encargado": (
        "Revisa y aprueba propuestas; crea y edita activos; "
        "autoriza bajas; gestiona licencias; importa CSV."
    ),
    "tecnico": "Registra movimientos y mantenimientos; asigna/libera licencias.",
    "auditor": "Solo lectura de inventario, reportes y auditoria.",
}

ACCIONES_AUDITORIA: tuple[str, ...] = (
    "login_exitoso",
    "login_fallido",
    "logout",
    "refresh_rotado",
    "usuario_creado",
    "usuario_actualizado",
    "rol_asignado",
    "rol_revocado",
    "catalogo_creado",
    "catalogo_actualizado",
    "activo_creado",
    "activo_actualizado",
    "movimiento_asignacion",
    "movimiento_devolucion",
    "movimiento_traslado",
    "movimiento_confirmacion",
    "movimiento_mantenimiento",
    "movimiento_cierre",
    "movimiento_baja",
    "propuesta_creada",
    "propuesta_actualizada",
    "propuesta_revisada",
    "propuesta_aprobada",
    "propuesta_rechazada",
    "propuesta_duplicada",
    "propuesta_vinculada",
    "propuesta_forzada",
    "licencia_creada",
    "licencia_actualizada",
    "licencia_asignada",
    "licencia_liberada",
    "garantia_creada",
    "garantia_actualizada",
    "documento_registrado",
    "documento_procesado",
    "documento_error",
    "documento_reintento",
)

RESULTADOS_INTENTO: tuple[str, ...] = ("fallo", "exito", "bloqueado")

# Matriz RN-020..RN-029. Los permisos se acumulan entre roles.
PERMISOS: dict[str, frozenset[str]] = {
    "inventario:ver": frozenset(ROLES),
    "usuarios:gestionar": frozenset({"admin"}),
    "catalogos:gestionar": frozenset({"admin"}),
    "auditoria:consultar": frozenset({"admin", "auditor"}),
    "propuestas:revisar": frozenset({"encargado"}),
    "activos:crear": frozenset({"encargado"}),
    "activos:editar": frozenset({"encargado"}),
    "movimientos:registrar": frozenset({"encargado", "tecnico"}),
    "bajas:autorizar": frozenset({"encargado"}),
    "licencias:gestionar": frozenset({"encargado"}),
    "garantias:gestionar": frozenset({"encargado"}),
    "ocr:configurar": frozenset({"admin"}),
    "documentos:ver": frozenset({"admin", "encargado"}),
}
