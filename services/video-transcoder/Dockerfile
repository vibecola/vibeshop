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

RUN CGO_ENABLED=0 GOOS=linux go build -trimpath -ldflags="-s -w" -o /out/video-transcoder ./cmd/worker

# ─── Рантайм ──────────────────────────────────────────────────────────────
FROM alpine:3.21

RUN apk add --no-cache ffmpeg ca-certificates

# Постер кодируется в webp. Если в сборке ffmpeg не окажется libwebp, узнать
# об этом надо здесь, а не на первом же видео в проде.
RUN ffmpeg -hide_banner -encoders 2>/dev/null | grep -q libwebp || \
    (echo "ffmpeg собран без libwebp — постеры кодировать нечем" && exit 1)

# Непривилегированный пользователь: воркер распаковывает чужие видеофайлы
# сторонним бинарником, root ему для этого не нужен.
RUN addgroup -S app && adduser -S -G app app && \
    mkdir -p /var/tmp/video-transcoder && chown -R app:app /var/tmp/video-transcoder

COPY --from=builder /out/video-transcoder /usr/local/bin/video-transcoder

USER app

# Git sha сборки — release для GlitchTip (NEC-589), тот же, что тег образа.
ARG SENTRY_RELEASE=
ENV SENTRY_RELEASE=${SENTRY_RELEASE}
ENV WORK_DIR=/var/tmp/video-transcoder

ENTRYPOINT ["/usr/local/bin/video-transcoder"]
