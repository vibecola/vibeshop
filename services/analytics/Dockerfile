# ─── Сборка ───────────────────────────────────────────────────────────────
FROM golang:1.27-alpine AS builder

WORKDIR /src

# Сначала манифесты — слой с зависимостями переиспользуется, пока go.mod/go.sum
# не менялись. go mod download, а не tidy: сборка образа не должна молча
# подтягивать другие версии, чем те, на которых сервис проверяли.
COPY go.mod go.sum ./
RUN go mod download

COPY cmd ./cmd
COPY internal ./internal
# migrations.go встраивает эту папку в бинарник миграций (go:embed), так что в
# рантайм-образ она не копируется и разъехаться со схемой не может.
COPY migrations.go ./
COPY migrations ./migrations

# backfill-online и backfill-progress — разовые досчёты по истории: аудитория
# и кривая удержания. Собираются в тот же образ, а не в свой: они считают тем же
# кодом, что воркер, и образ, отставший от него хоть на коммит, посчитал бы
# историю по другим правилам, чем считается сегодняшний день.
RUN CGO_ENABLED=0 GOOS=linux go build -trimpath -ldflags="-s -w" -o /out/analytics-worker ./cmd/worker && \
    CGO_ENABLED=0 GOOS=linux go build -trimpath -ldflags="-s -w" -o /out/analytics-migrate ./cmd/migrate && \
    CGO_ENABLED=0 GOOS=linux go build -trimpath -ldflags="-s -w" -o /out/backfill-online ./cmd/backfill-online && \
    CGO_ENABLED=0 GOOS=linux go build -trimpath -ldflags="-s -w" -o /out/backfill-progress ./cmd/backfill-progress

# ─── Рантайм ──────────────────────────────────────────────────────────────
FROM alpine:3.21

# ca-certificates — на случай TLS до Redis/Postgres (managed-инстансы требуют).
RUN apk add --no-cache ca-certificates

# Непривилегированный пользователь: воркеру нужны только два сетевых сокета.
RUN addgroup -S app && adduser -S -G app app

COPY --from=builder /out/analytics-worker  /usr/local/bin/analytics-worker
COPY --from=builder /out/analytics-migrate /usr/local/bin/analytics-migrate
COPY --from=builder /out/backfill-online   /usr/local/bin/backfill-online
COPY --from=builder /out/backfill-progress /usr/local/bin/backfill-progress

USER app

# Git sha сборки — release для GlitchTip (NEC-589), тот же, что тег образа.
# Последним слоем рантайма: меняется на каждой сборке.
ARG SENTRY_RELEASE=
ENV SENTRY_RELEASE=${SENTRY_RELEASE}

# Один образ, две команды: воркер по умолчанию, миграции — через command в
# compose. Держать для них отдельный образ значило бы собирать один и тот же код
# дважды и следить, чтобы версии не разошлись.
ENTRYPOINT ["/usr/local/bin/analytics-worker"]
