"""Endpoints de importación CSV con dry-run y confirmación transaccional.

Reglas contractuales (RN-180 a RN-184):
- Mapeo de columnas, validación y simulación previa (dry-run).
- Nada se escribe hasta confirmación explícita.
- Errores informados por fila con motivo.
- No sobrescribe activos existentes sin confirmación explícita.
- Confirmación transaccional con revalidación; sin importaciones parciales silenciosas.
"""

from __future__ import annotations

import json
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.orm import Session

from app.config.database import get_db
from app.core.deps import ContextoUsuario, ip_cliente, requerir_permiso
from app.schemas.common import problem_example
from app.schemas.importacion import (
    ImportacionConfirmarRespuesta,
    ImportacionDryRunRespuesta,
    ImportacionPlantillaRespuesta,
)
from app.services import importacion_service

_LECTURA = requerir_permiso("inventario:ver")
_ESCRITURA = requerir_permiso("activos:crear")  # Solo encargado puede importar (crea activos)

ContextoLectura = Annotated[ContextoUsuario, Depends(_LECTURA)]
ContextoEscritura = Annotated[ContextoUsuario, Depends(_ESCRITURA)]
Sesion = Annotated[Session, Depends(get_db)]
Ip = Annotated[str | None, Depends(ip_cliente)]

_RESPUESTAS_LECTURA = {
    401: problem_example(401, "sesion_invalida", "Sesión inválida", "Falta el token de acceso"),
    403: problem_example(
        403, "permiso_denegado", "Permiso denegado", "El usuario no tiene el permiso requerido"
    ),
    422: problem_example(
        422, "validacion", "Solicitud inválida", "La solicitud contiene campos inválidos"
    ),
}
_RESPUESTAS_ESCRITURA = {
    **_RESPUESTAS_LECTURA,
    409: problem_example(
        409, "conflicto", "Conflicto de estado", "Conflicto de integridad o validación"
    ),
}


router = APIRouter(prefix="/api/v1/importacion", tags=["Importación CSV"])


MAXIMO_CSV_BYTES = 5 * 1024 * 1024


async def _leer_csv_limitado(archivo: UploadFile) -> bytes:
    """Lee como máximo 5 MiB más un byte para rechazar cargas sobredimensionadas."""
    from app.exceptions.errors import ValidacionError

    contenido = await archivo.read(MAXIMO_CSV_BYTES + 1)
    if len(contenido) > MAXIMO_CSV_BYTES:
        raise ValidacionError(
            errors=[{"field": "archivo", "message": "El archivo supera el tamaño máximo de 5MB"}]
        )
    if not contenido:
        raise ValidacionError(errors=[{"field": "archivo", "message": "El archivo está vacío"}])
    return contenido


def _cargar_mapeo_columnas(valor: str | None) -> dict[str, str] | None:
    """Parsea el objeto JSON enviado como campo multipart opcional."""
    if valor is None or not valor.strip():
        return None

    def objeto_sin_claves_duplicadas(pares: list[tuple[str, object]]) -> dict[str, object]:
        objeto: dict[str, object] = {}
        for clave, contenido in pares:
            if clave in objeto:
                raise ValueError(f"La clave {clave!r} está duplicada")
            objeto[clave] = contenido
        return objeto

    try:
        mapeo = json.loads(valor, object_pairs_hook=objeto_sin_claves_duplicadas)
    except (json.JSONDecodeError, ValueError) as exc:
        from app.exceptions.errors import ValidacionError

        raise ValidacionError(
            errors=[{"field": "mapeo_columnas", "message": f"JSON inválido: {exc}"}]
        ) from exc

    if not isinstance(mapeo, dict) or any(
        not isinstance(clave, str) or not isinstance(encabezado, str)
        for clave, encabezado in mapeo.items()
    ):
        from app.exceptions.errors import ValidacionError

        raise ValidacionError(
            errors=[
                {
                    "field": "mapeo_columnas",
                    "message": "Debe ser un objeto JSON de cadenas campo_canónico: encabezado_csv",
                }
            ]
        )
    return mapeo


@router.get(
    "/plantilla",
    response_model=ImportacionPlantillaRespuesta,
    responses=_RESPUESTAS_LECTURA,
)
async def obtener_plantilla(
    contexto: ContextoLectura,
) -> ImportacionPlantillaRespuesta:
    """Descarga una plantilla CSV con encabezados y fila de ejemplo."""
    contenido = importacion_service.generar_plantilla_csv()
    return ImportacionPlantillaRespuesta(contenido=contenido)


@router.post(
    "/dry-run",
    response_model=ImportacionDryRunRespuesta,
    responses=_RESPUESTAS_ESCRITURA,
)
async def dry_run_importacion(
    contexto: ContextoEscritura,
    sesion: Sesion,
    archivo: Annotated[UploadFile, File(description="Archivo CSV a validar")],
    encoding: Annotated[str, Form(description="Codificación del archivo")] = "utf-8",
    delimitador: Annotated[str, Form(description="Delimitador CSV")] = ",",
    mapeo_columnas: Annotated[
        str | None,
        Form(description="JSON opcional: campo canónico a encabezado CSV de origen"),
    ] = None,
    ip: Ip = None,
) -> ImportacionDryRunRespuesta:
    """Ejecuta simulación de importación (dry-run) sin escribir en BD.

    Valida cada fila, reporta errores por fila con motivo,
    y determina si cada fila crearía o actualizaría un activo.
    """
    contenido = await _leer_csv_limitado(archivo)

    mapping_dict = _cargar_mapeo_columnas(mapeo_columnas)

    resultado = importacion_service.dry_run_importacion(
        sesion, contenido, encoding=encoding, delimitador=delimitador, mapeo_columnas=mapping_dict
    )

    # Convertir a modelo de respuesta
    from app.schemas.importacion import ImportacionDryRunFila

    detalles_respuesta = [
        ImportacionDryRunFila(
            numero_fila=r.numero_fila,
            valida=r.valida,
            datos=r.datos,
            errores=r.errores,
            accion=r.accion,
            activo_existente_id=r.activo_existente_id,
        )
        for r in resultado.detalles
    ]

    return ImportacionDryRunRespuesta(
        total_filas=resultado.total_filas,
        filas_validas=resultado.filas_validas,
        filas_invalidas=resultado.filas_invalidas,
        filas_crear=resultado.filas_crear,
        filas_actualizar=resultado.filas_actualizar,
        filas_omitir=resultado.filas_omitir,
        detalles=detalles_respuesta,
        resumen_errores=resultado.resumen_errores,
    )


@router.post(
    "/confirmar",
    response_model=ImportacionConfirmarRespuesta,
    responses=_RESPUESTAS_ESCRITURA,
)
async def confirmar_importacion(
    contexto: ContextoEscritura,
    sesion: Sesion,
    ip: Ip,
    # En implementación real, se guardaría el dry-run y se referenciaría por ID.
    # Aquí aceptamos el dry-run completo en el body para simplicidad del MVP.
    archivo: Annotated[UploadFile, File(description="Mismo archivo CSV del dry-run")],
    sobrescribir_existentes: Annotated[
        bool, Form(description="Permitir actualizar activos existentes")
    ] = False,
    encoding: Annotated[str, Form(description="Codificación del archivo")] = "utf-8",
    delimitador: Annotated[str, Form(description="Delimitador CSV")] = ",",
    mapeo_columnas: Annotated[
        str | None,
        Form(description="JSON opcional: campo canónico a encabezado CSV de origen"),
    ] = None,
) -> ImportacionConfirmarRespuesta:
    """Confirma la importación ejecutando las operaciones validadas en dry-run.

    Requiere confirmación explícita (sobrescribir_existentes=true si hay actualizaciones).
    Revalida todo en la misma transacción; si hay error, rollback completo.
    """
    contenido = await _leer_csv_limitado(archivo)

    mapping_dict = _cargar_mapeo_columnas(mapeo_columnas)

    # Ejecutar dry-run de nuevo para revalidar con posible mapeo
    dry_run = importacion_service.dry_run_importacion(
        sesion, contenido, encoding=encoding, delimitador=delimitador, mapeo_columnas=mapping_dict
    )

    if dry_run.filas_invalidas > 0:
        from app.exceptions.errors import Conflicto

        raise Conflicto("No se puede confirmar: el archivo tiene filas inválidas")

    if dry_run.filas_actualizar > 0 and not sobrescribir_existentes:
        from app.exceptions.errors import Conflicto

        raise Conflicto(
            "Hay activos existentes que serían actualizados. "
            "Confirme con sobrescribir_existentes=true para proceder."
        )

    resultado = importacion_service.confirmar_importacion(
        sesion=sesion,
        usuario_id=contexto.usuario.id,
        dry_run=dry_run,
        sobrescribir_existentes=sobrescribir_existentes,
        actor_correo=contexto.usuario.correo,
        ip=ip,
    )

    return ImportacionConfirmarRespuesta(**resultado)


Routers = (router,)

__all__ = ["Routers"]
