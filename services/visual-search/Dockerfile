FROM python:3.11-slim AS builder

COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/

WORKDIR /app
# Зависимости строго из uv.lock, как у api-server. Раньше здесь стоял
# `uv pip install onnxruntime pillow numpy …` без версий: каждая сборка брала
# то, что вышло на PyPI к этому дню, и код, проверенный на одних версиях,
# уезжал на прод с другими. Так 2026-11-29 приехал sentry-sdk 3.0, который
# не знает опцию send_default_pii: init_sentry() падал первой строкой main(),
# контейнер перезапускался по кругу, и выкат откатился целиком.
# Экстры export (torch) и dev (grpcio-tools) сюда не попадают: uv sync без
# --extra ставит только [project].dependencies.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

FROM python:3.11-slim

WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH"

COPY app/ app/
COPY generated/ generated/
COPY protos/ protos/
COPY scripts/ scripts/
# Модель НЕ копируем в образ — монтируем :ro (см. docker-compose). Артефакт внешний.

# Git sha сборки — release для GlitchTip (NEC-589), тот же, что тег образа.
ARG SENTRY_RELEASE=
ENV SENTRY_RELEASE=${SENTRY_RELEASE}

CMD ["python", "-m", "app.main"]
