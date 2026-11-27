"""Worker de la cola documental y comandos de operación."""

from __future__ import annotations

import argparse
import logging
import signal
import sys
import threading
from collections.abc import Mapping

import httpx
from sqlalchemy import text

from app.config.database import get_session_factory
from app.config.settings import get_settings
from app.documents.configuracion import fuentes_configuradas, ocr_configurado
from app.documents.contracts import DocumentSource, OcrProvider, ReferenciaDocumento, TipoDocumento
from app.documents.registro import registrar
from app.workers.cola_documentos import procesar_siguiente

logger = logging.getLogger("inventario_it.worker")


def ejecutar(
    *,
    intervalo: float = 5.0,
    una_vez: bool = False,
    fuentes: Mapping[str, DocumentSource] | None = None,
    proveedor: OcrProvider | None = None,
) -> int:
    crear_sesion = get_session_factory()
    if una_vez:
        with crear_sesion() as sesion:
            sesion.execute(text("SELECT id FROM documentos LIMIT 0"))
        logger.info("Comprobacion de arranque completada (--check).")
        return 0

    logger.info(
        "Worker de INVENTARIO_IT iniciado. Procesamiento documental habilitado: %s",
        bool(fuentes and proveedor),
    )
    detener = threading.Event()

    def _senal(_signum: int, _frame: object) -> None:
        logger.info("Senal de parada recibida; cerrando worker.")
        detener.set()

    for senal in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(senal, _senal)
        except (ValueError, OSError):  # plataformas sin soporte
            logger.debug("No fue posible registrar la senal %s", senal)

    while not detener.is_set():
        if fuentes and proveedor:
            try:
                estado = procesar_siguiente(crear_sesion, fuentes=fuentes, proveedor=proveedor)
                if estado == "procesado":
                    continue
            except Exception as exc:
                logger.error("No se pudo completar el ciclo del worker (%s)", type(exc).__name__)
        detener.wait(intervalo)
    logger.info("Worker detenido.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Worker de INVENTARIO_IT")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Valida configuracion y arranque, y termina sin esperar.",
    )
    parser.add_argument(
        "--intervalo",
        type=float,
        default=5.0,
        help="Segundos entre comprobaciones de la cola.",
    )
    operaciones = parser.add_subparsers(dest="operacion")
    listar = operaciones.add_parser("listar")
    listar.add_argument("fuente", choices=("local", "sharepoint"))
    alta = operaciones.add_parser("registrar")
    alta.add_argument("fuente", choices=("local", "sharepoint"))
    alta.add_argument("clave")
    alta.add_argument("tipo", type=TipoDocumento, choices=list(TipoDocumento))
    alta.add_argument("--correo", required=True)
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        with httpx.Client(timeout=20, follow_redirects=False) as cliente:
            settings = get_settings()
            fuentes = fuentes_configuradas(settings, cliente)
            if args.operacion:
                fuente = fuentes.get(args.fuente)
                if fuente is None:
                    parser.error("La fuente seleccionada no está configurada")
                if args.operacion == "listar":
                    for referencia in fuente.listar():
                        print(repr(referencia.clave), repr(referencia.nombre))
                    return 0
                contenido = fuente.leer(args.clave)
                referencia = ReferenciaDocumento(
                    contenido.clave,
                    contenido.nombre,
                    contenido.mime_type,
                    len(contenido.contenido),
                    contenido.sha256,
                    contenido.enlace,
                )
                with get_session_factory()() as sesion:
                    identificador, nuevo = registrar(
                        sesion,
                        correo=args.correo,
                        fuente=args.fuente,
                        referencia=referencia,
                        tipo=args.tipo,
                    )
                print(identificador, "registrado" if nuevo else "ya registrado")
                return 0
            proveedor = ocr_configurado(settings, cliente)
            return ejecutar(
                intervalo=max(0.1, args.intervalo),
                una_vez=args.check,
                fuentes=fuentes,
                proveedor=proveedor,
            )
    except KeyboardInterrupt:
        logger.info("Worker interrumpido.")
        return 0
    except Exception as exc:
        logger.error("Falló la operación documental (%s)", type(exc).__name__)
        return 1


if __name__ == "__main__":
    sys.exit(main())
