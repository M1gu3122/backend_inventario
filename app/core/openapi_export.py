"""Exporta el esquema OpenAPI a un archivo reproducible.

Uso (desde ``backend/``)::

    APP_ENV=test DATABASE_URL=... JWT_SECRET=... python -m app.core.openapi_export
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def main(destino: str | None = None) -> int:
    from app.main import app

    ruta = Path(destino or "openapi.json")
    ruta.write_text(
        json.dumps(app.openapi(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Esquema OpenAPI escrito en {ruta}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
