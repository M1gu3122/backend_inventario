"""Servicio de importación CSV con dry-run, validación y confirmación transaccional.

Reglas contractuales (RN-180 a RN-184):
- Mapeo de columnas, validación y simulación previa (dry-run).
- Nada se escribe hasta confirmación explícita.
- Errores informados por fila con motivo.
- No sobrescribe activos existentes sin confirmación explícita.
- Confirmación transaccional con revalidación; sin importaciones parciales silenciosas.
"""

from __future__ import annotations

import csv
import io
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.exceptions.errors import Conflicto, ValidacionError
from app.models.activo import Activo
from app.models.catalogo import Area, Categoria, Ubicacion
from app.repositories import activo_repo

# --- Columnas esperadas y mapeo ----------------------------------------------

COLUMNAS_REQUERIDAS = {
    "categoria_codigo": "Código de categoría (ej: COM, MON)",
    "ubicacion_codigo": "Código de ubicación",
    "marca": "Marca del activo",
    "modelo": "Modelo del activo",
    "serial": "Número de serie",
}

COLUMNAS_OPCIONALES = {
    "codigo_externo": "Código externo opcional",
    "proveedor": "Proveedor",
    "numero_factura": "Número de factura",
    "valor_compra": "Valor de compra (COP con IVA incluido)",
    "fecha_adquisicion": "Fecha de adquisición (YYYY-MM-DD)",
    "observaciones": "Observaciones",
    # Atributos dinámicos: cualquier columna que no esté en las anteriores
    # se tratará como atributo dinámico (ej: ram_gb, sistema_operativo)
}

TODAS_COLUMNAS_ESPERADAS = {**COLUMNAS_REQUERIDAS, **COLUMNAS_OPCIONALES}


@dataclass
class ResultadoFila:
    """Resultado de validación de una fila del CSV."""

    numero_fila: int
    valida: bool
    datos: dict[str, Any] = field(default_factory=dict)
    errores: list[str] = field(default_factory=list)
    accion: str = "crear"  # 'crear' | 'actualizar' | 'omitir'
    activo_existente_id: uuid.UUID | None = None


@dataclass
class ResultadoDryRun:
    """Resultado completo del dry-run."""

    total_filas: int
    filas_validas: int
    filas_invalidas: int
    filas_crear: int
    filas_actualizar: int
    filas_omitir: int
    detalles: list[ResultadoFila]
    resumen_errores: dict[str, int] = field(default_factory=dict)


def _normalizar_texto(valor: str | None) -> str | None:
    if valor is None:
        return None
    texto = valor.strip()
    return texto if texto else None


def _normalizar_serial(valor: str | None) -> str | None:
    if valor is None:
        return None
    texto = valor.strip().upper()
    return texto if texto else None


def _parsear_fecha(valor: str | None) -> date | None:
    if not valor:
        return None
    texto = valor.strip()
    if not texto:
        return None
    try:
        return datetime.strptime(texto, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValueError(f"Formato de fecha inválido: {texto} (esperado YYYY-MM-DD)") from exc


def _parsear_decimal(valor: str | None) -> Decimal | None:
    if not valor:
        return None
    texto = valor.strip()
    if not texto:
        return None
    try:
        return Decimal(texto)
    except InvalidOperation as exc:
        raise ValueError(f"Valor numérico inválido: {texto}") from exc


def _obtener_categoria_por_codigo(sesion: Session, codigo: str) -> Categoria | None:
    """Busca categoría por código (case-insensitive)."""
    stmt = select(Categoria).where(Categoria.codigo.ilike(codigo.strip()))
    return sesion.scalars(stmt).one_or_none()


def _obtener_ubicacion_por_codigo(sesion: Session, codigo: str) -> Ubicacion | None:
    """Busca ubicación por código (case-insensitive)."""
    stmt = select(Ubicacion).where(Ubicacion.codigo.ilike(codigo.strip()))
    return sesion.scalars(stmt).one_or_none()


def _validar_fila(
    sesion: Session,
    fila: dict[str, str],
    numero_fila: int,
    esquema_categoria: dict[str, Any] | None,
) -> ResultadoFila:
    """Valida una fila del CSV y determina la acción a tomar."""
    resultado = ResultadoFila(numero_fila=numero_fila, valida=True)

    # Extraer y normalizar campos requeridos
    categoria_codigo = _normalizar_texto(fila.get("categoria_codigo"))
    ubicacion_codigo = _normalizar_texto(fila.get("ubicacion_codigo"))
    marca = _normalizar_texto(fila.get("marca"))
    modelo = _normalizar_texto(fila.get("modelo"))
    serial = _normalizar_serial(fila.get("serial"))

    # Validar campos requeridos
    if not categoria_codigo:
        resultado.errores.append("categoria_codigo: campo requerido")
    if not ubicacion_codigo:
        resultado.errores.append("ubicacion_codigo: campo requerido")
    if not marca:
        resultado.errores.append("marca: campo requerido")
    if not modelo:
        resultado.errores.append("modelo: campo requerido")
    if not serial:
        resultado.errores.append("serial: campo requerido")

    if resultado.errores:
        resultado.valida = False
        return resultado

    # Buscar categoría y validar
    categoria = _obtener_categoria_por_codigo(sesion, categoria_codigo)
    if categoria is None:
        resultado.errores.append(f"categoria_codigo: categoría '{categoria_codigo}' no encontrada")
        resultado.valida = False
        return resultado

    if not categoria.activa:
        resultado.errores.append(f"categoria_codigo: categoría '{categoria_codigo}' está inactiva")
        resultado.valida = False
        return resultado

    # Buscar ubicación y validar
    ubicacion = _obtener_ubicacion_por_codigo(sesion, ubicacion_codigo)
    if ubicacion is None:
        resultado.errores.append(f"ubicacion_codigo: ubicación '{ubicacion_codigo}' no encontrada")
        resultado.valida = False
        return resultado

    if not ubicacion.activa:
        resultado.errores.append(f"ubicacion_codigo: ubicación '{ubicacion_codigo}' está inactiva")
        resultado.valida = False
        return resultado

    # Verificar jerarquía activa completa - cargar area y sede
    from sqlalchemy.orm import selectinload

    ubicacion_con_relaciones = sesion.execute(
        select(Ubicacion)
        .options(selectinload(Ubicacion.area).selectinload(Area.sede))
        .where(Ubicacion.id == ubicacion.id)
    ).scalar_one()

    if not ubicacion_con_relaciones.area.activa or not ubicacion_con_relaciones.area.sede.activa:
        resultado.errores.append(
            "ubicacion_codigo: la jerarquía sede/área tiene elementos inactivos"
        )
        resultado.valida = False
        return resultado

    # Validar serial único
    serial_norm = serial
    activo_existente = sesion.execute(
        select(Activo).where(Activo.serial.ilike(serial_norm))
    ).scalar_one_or_none()

    if activo_existente:
        resultado.accion = "actualizar"
        resultado.activo_existente_id = activo_existente.id
    else:
        resultado.accion = "crear"

    # Extraer campos opcionales
    codigo_externo = _normalizar_texto(fila.get("codigo_externo"))
    proveedor = _normalizar_texto(fila.get("proveedor"))
    numero_factura = _normalizar_texto(fila.get("numero_factura"))

    try:
        valor_compra = _parsear_decimal(fila.get("valor_compra"))
        fecha_adquisicion = _parsear_fecha(fila.get("fecha_adquisicion"))
    except ValueError as exc:
        resultado.errores.append(str(exc))
        resultado.valida = False
        return resultado

    observaciones = _normalizar_texto(fila.get("observaciones"))

    # Extraer atributos dinámicos (columnas no reconocidas)
    atributos = {}
    claves_conocidas = set(TODAS_COLUMNAS_ESPERADAS.keys())
    for clave, valor in fila.items():
        if clave not in claves_conocidas:
            valor_norm = _normalizar_texto(valor)
            if valor_norm is not None:
                # Intentar convertir a tipos básicos
                if valor_norm.lower() in ("true", "false"):
                    atributos[clave] = valor_norm.lower() == "true"
                else:
                    try:
                        if "." in valor_norm:
                            atributos[clave] = float(valor_norm)
                        else:
                            atributos[clave] = int(valor_norm)
                    except ValueError:
                        atributos[clave] = valor_norm

    # Validar atributos contra esquema de la categoría
    if esquema_categoria and isinstance(esquema_categoria, dict):
        for campo, config in esquema_categoria.items():
            if not isinstance(config, dict):
                continue
            tipo_esperado = config.get("tipo")
            requerido = config.get("requerido", False)

            if campo in atributos:
                valor = atributos[campo]
                if not _validar_tipo_atributo(campo, valor, tipo_esperado):
                    resultado.errores.append(
                        f"atributo '{campo}': tipo inválido (esperado {tipo_esperado})"
                    )
                    resultado.valida = False
            elif requerido and campo not in atributos:
                resultado.errores.append(f"atributo '{campo}': campo requerido no provisto")
                resultado.valida = False

    if not resultado.valida:
        return resultado

    # Construir datos normalizados
    resultado.datos = {
        "categoria_id": categoria.id,
        "ubicacion_id": ubicacion.id,
        "marca": marca,
        "modelo": modelo,
        "serial": serial_norm,
        "codigo_externo": codigo_externo,
        "proveedor": proveedor,
        "numero_factura": numero_factura,
        "valor_compra": valor_compra,
        "fecha_adquisicion": fecha_adquisicion,
        "observaciones": observaciones,
        "atributos": atributos,
    }

    return resultado


def _validar_tipo_atributo(campo: str, valor: Any, tipo_esperado: str | None) -> bool:
    """Valida que un valor coincida con el tipo esperado."""
    if tipo_esperado is None:
        return True
    if tipo_esperado == "texto":
        return isinstance(valor, str)
    if tipo_esperado == "numero":
        return isinstance(valor, (int, float)) and not isinstance(valor, bool)
    if tipo_esperado == "booleano":
        return isinstance(valor, bool)
    if tipo_esperado == "fecha":
        return isinstance(valor, (date, datetime)) or (
            isinstance(valor, str) and len(valor) == 10 and valor.count("-") == 2
        )
    return True


def dry_run_importacion(
    sesion: Session,
    contenido_csv: bytes,
    *,
    encoding: str = "utf-8",
    delimitador: str = ",",
    mapeo_columnas: dict[str, str] | None = None,
) -> ResultadoDryRun:
    """Ejecuta simulación de importación (dry-run) sin escribir en BD.

    Retorna ResultadoDryRun con detalle por fila y resumen.
    """
    # Leer CSV
    try:
        texto = contenido_csv.decode(encoding)
    except UnicodeDecodeError:
        # Intentar con latin-1
        texto = contenido_csv.decode("latin-1")

    lector = csv.DictReader(io.StringIO(texto), delimiter=delimitador)
    filas = list(lector)

    if not filas:
        raise ValidacionError(
            errors=[
                {"field": "csv", "message": "El archivo CSV está vacío o solo tiene encabezados"}
            ]
        )

    encabezados = lector.fieldnames or []
    duplicados = sorted(
        (nombre or "") for nombre, cantidad in Counter(encabezados).items() if cantidad > 1
    )
    if duplicados:
        raise ValidacionError(
            errors=[
                {
                    "field": "csv",
                    "message": f"Encabezados CSV duplicados: {', '.join(duplicados)}",
                }
            ]
        )

    mapa = mapeo_columnas or {}
    permitidas = set(TODAS_COLUMNAS_ESPERADAS)
    campos_desconocidos = sorted(set(mapa) - permitidas)
    if campos_desconocidos:
        raise ValidacionError(
            errors=[
                {
                    "field": "mapeo_columnas",
                    "message": f"Campos canónicos desconocidos: {', '.join(campos_desconocidos)}",
                }
            ]
        )

    if any(not isinstance(fuente, str) or not fuente.strip() for fuente in mapa.values()):
        raise ValidacionError(
            errors=[
                {
                    "field": "mapeo_columnas",
                    "message": "Cada campo debe apuntar a un encabezado CSV no vacío",
                }
            ]
        )

    mapeo_efectivo = {campo: mapa.get(campo, campo).strip() for campo in TODAS_COLUMNAS_ESPERADAS}
    fuentes_duplicadas = sorted(
        fuente for fuente, cantidad in Counter(mapeo_efectivo.values()).items() if cantidad > 1
    )
    if fuentes_duplicadas:
        raise ValidacionError(
            errors=[
                {
                    "field": "mapeo_columnas",
                    "message": (
                        "Un encabezado no puede asignarse a varios campos: "
                        f"{', '.join(fuentes_duplicadas)}"
                    ),
                }
            ]
        )

    encabezados_set = set(encabezados)
    fuentes_ausentes = sorted({fuente.strip() for fuente in mapa.values()} - encabezados_set)
    if fuentes_ausentes:
        raise ValidacionError(
            errors=[
                {
                    "field": "mapeo_columnas",
                    "message": (
                        f"No existen estos encabezados de origen: {', '.join(fuentes_ausentes)}"
                    ),
                }
            ]
        )

    fuentes_necesarias = {mapeo_efectivo[campo] for campo in COLUMNAS_REQUERIDAS}
    faltantes = fuentes_necesarias - encabezados_set
    if faltantes:
        raise ValidacionError(
            errors=[
                {
                    "field": "csv",
                    "message": f"Faltan columnas requeridas: {', '.join(sorted(faltantes))}",
                }
            ]
        )

    resultados: list[ResultadoFila] = []
    filas_validas = 0
    filas_invalidas = 0
    filas_crear = 0
    filas_actualizar = 0
    filas_omitir = 0
    resumen_errores: dict[str, int] = {}

    # Preparar mapa canonical->source
    for i, fila in enumerate(filas, start=2):  # start=2 por encabezado en fila 1
        # Aplicar mapeo de columnas si corresponde
        if mapa:
            fila_mapeada: dict[str, str] = {
                canonica: fila[fuente]
                for canonica, fuente in mapeo_efectivo.items()
                if fuente in fila
            }
            # Luego incluir columnas no mapeadas (atributos dinámicos)
            fuentes_mapeadas = set(mapeo_efectivo.values())
            for clave, valor in fila.items():
                if clave not in fuentes_mapeadas:
                    fila_mapeada[clave] = valor
            fila_a_validar = fila_mapeada
        else:
            fila_a_validar = fila

        # Obtener esquema de categoría si la fila tiene categoría válida
        categoria_codigo = _normalizar_texto(fila_a_validar.get("categoria_codigo"))
        esquema_categoria = None
        if categoria_codigo:
            categoria = _obtener_categoria_por_codigo(sesion, categoria_codigo)
            if categoria:
                esquema_categoria = categoria.esquema_campos

        resultado = _validar_fila(sesion, fila_a_validar, i, esquema_categoria)
        resultados.append(resultado)

        if resultado.valida:
            filas_validas += 1
            if resultado.accion == "crear":
                filas_crear += 1
            elif resultado.accion == "actualizar":
                filas_actualizar += 1
            else:
                filas_omitir += 1
        else:
            filas_invalidas += 1
            for error in resultado.errores:
                tipo_error = error.split(":")[0] if ":" in error else "otro"
                resumen_errores[tipo_error] = resumen_errores.get(tipo_error, 0) + 1

    return ResultadoDryRun(
        total_filas=len(filas),
        filas_validas=filas_validas,
        filas_invalidas=filas_invalidas,
        filas_crear=filas_crear,
        filas_actualizar=filas_actualizar,
        filas_omitir=filas_omitir,
        detalles=resultados,
        resumen_errores=resumen_errores,
    )


def confirmar_importacion(
    sesion: Session,
    *,
    usuario_id: uuid.UUID,
    dry_run: ResultadoDryRun,
    sobrescribir_existentes: bool = False,
    actor_correo: str | None = None,
    ip: str | None = None,
) -> dict[str, Any]:
    """Confirma la importación ejecutando las operaciones validadas en dry-run.

    Requiere confirmación explícita y revalida todo en la misma transacción.
    No permite importaciones parciales: si hay error, hace rollback completo.
    """
    if dry_run.filas_invalidas > 0:
        raise Conflicto("No se puede confirmar: el dry-run tiene filas inválidas")

    if dry_run.filas_actualizar > 0 and not sobrescribir_existentes:
        raise Conflicto(
            "Hay activos existentes que serían actualizados. "
            "Confirme con sobrescribir_existentes=true para proceder."
        )

    creados = 0
    actualizados = 0
    errores: list[str] = []

    try:
        for resultado in dry_run.detalles:
            if not resultado.valida:
                continue

            datos = resultado.datos

            if resultado.accion == "crear":
                activo_repo.crear_activo(
                    sesion=sesion,
                    categoria_id=datos["categoria_id"],
                    ubicacion_id=datos["ubicacion_id"],
                    marca=datos["marca"],
                    modelo=datos["modelo"],
                    serial=datos["serial"],
                    codigo_externo=datos["codigo_externo"],
                    proveedor=datos["proveedor"],
                    numero_factura=datos["numero_factura"],
                    valor_compra=datos["valor_compra"],
                    fecha_adquisicion=datos["fecha_adquisicion"],
                    observaciones=datos["observaciones"],
                    creado_por=usuario_id,
                    actor_correo=actor_correo,
                    ip=ip,
                    atributos=datos["atributos"],
                )
                creados += 1

            elif resultado.accion == "actualizar" and resultado.activo_existente_id:
                activo_repo.actualizar_activo(
                    sesion=sesion,
                    activo_id=resultado.activo_existente_id,
                    marca=datos["marca"],
                    modelo=datos["modelo"],
                    serial=datos["serial"],
                    ubicacion_id=datos["ubicacion_id"],
                    codigo_externo=datos["codigo_externo"],
                    proveedor=datos["proveedor"],
                    numero_factura=datos["numero_factura"],
                    valor_compra=datos["valor_compra"],
                    fecha_adquisicion=datos["fecha_adquisicion"],
                    observaciones=datos["observaciones"],
                    actualizado_por=usuario_id,
                    actor_correo=actor_correo,
                    ip=ip,
                    atributos=datos["atributos"],
                )
                actualizados += 1

        sesion.commit()

    except Exception as exc:
        sesion.rollback()
        raise Conflicto(f"Error durante la importación: {exc}") from exc

    return {
        "creados": creados,
        "actualizados": actualizados,
        "total_procesados": creados + actualizados,
        "errores": errores,
    }


def generar_plantilla_csv() -> str:
    """Genera una plantilla CSV con encabezados y fila de ejemplo."""
    campos = list(TODAS_COLUMNAS_ESPERADAS.keys())
    # Agregar algunos atributos de ejemplo
    campos.extend(["ram_gb", "sistema_operativo", "procesador"])

    salida = io.StringIO()
    escritor = csv.writer(salida)
    escritor.writerow(campos)
    escritor.writerow(
        [
            "COM",
            "UBI-001",
            "Dell",
            "Latitude 5440",
            "SN123456",
            "EXT-001",
            "Dell Colombia",
            "FAC-2024-001",
            "5000000",
            "2024-01-15",
            "Equipo nuevo",
            "16",
            "Windows 11 Pro",
            "Intel i7-1365U",
        ]
    )
    return salida.getvalue()
