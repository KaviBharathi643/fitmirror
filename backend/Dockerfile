# syntax=docker/dockerfile:1

FROM python:3.11-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./

RUN mkdir -p app && touch app/__init__.py \
    && python -m venv /opt/venv \
    && /opt/venv/bin/pip install --upgrade pip \
    && /opt/venv/bin/pip install . \
    && rm -rf app

COPY app ./app

RUN /opt/venv/bin/pip install --no-deps --no-build-isolation .


FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    libgl1 \
    libglib2.0-0 \
    libgomp1 \
    libstdc++6 \
    libxcb1 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 fitmirror \
    && useradd --uid 10001 --gid fitmirror --shell /usr/sbin/nologin --create-home fitmirror

COPY --from=builder /opt/venv /opt/venv
COPY --chown=fitmirror:fitmirror alembic.ini ./
COPY --chown=fitmirror:fitmirror alembic ./alembic
COPY --chown=fitmirror:fitmirror app ./app

USER fitmirror

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
    CMD curl -fsS http://127.0.0.1:8000/api/v1/healthz || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
