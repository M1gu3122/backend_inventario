# Imagen de la API de INVENTARIO_IT (fase 0).
# Migraciones y seed se ejecutan como comandos separados con el rol migrador.
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN groupadd --system inventario \
    && useradd --system --gid inventario --create-home inventario

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

ARG INSTALL_PADDLE_OCR=false
RUN if [ "$INSTALL_PADDLE_OCR" = "true" ]; then \
      apt-get update && apt-get install -y --no-install-recommends libgl1 libgomp1 libglib2.0-0 \
      && rm -rf /var/lib/apt/lists/* \
      && pip install --no-cache-dir paddlepaddle==3.3.1 paddleocr==3.4.1; \
    fi

COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app

USER inventario

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
