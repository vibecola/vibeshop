# services/api-gateway/Dockerfile
FROM python:3.13-slim AS builder

COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

# Финальный образ API
FROM python:3.13-slim

WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
COPY . .

ENV PATH="/app/.venv/bin:$PATH"

# Git sha сборки — release для Sentry/GlitchTip (NEC-589). CI передаёт тот же
# sha, что ставит тегом образа, так что release == тег == коммит. Последним
# слоем: меняется на каждой сборке и не должен сбивать кэш слоёв выше.
ARG SENTRY_RELEASE=
ENV SENTRY_RELEASE=${SENTRY_RELEASE}

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]