FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential libpq-dev curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt requirements-dev.txt ./
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY alembic.ini manage.py pytest.ini ./
COPY alembic ./alembic
COPY app ./app
COPY seed ./seed
COPY tests ./tests

RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /data/uploads /data/models \
    && chown -R appuser:appuser /app /data
USER appuser

ENV PYTHONPATH=/app \
    UPLOAD_DIR=/data/uploads \
    ARTIFACT_DIR=/data/models

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://localhost:8000/health || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
