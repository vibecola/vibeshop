FROM golang:1.27-alpine AS builder

WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY *.go ./
COPY gen ./gen
COPY migrations ./migrations
RUN CGO_ENABLED=0 go build -trimpath -o /out/notifications .

FROM alpine:3.21
RUN addgroup -S app && adduser -S -G app app
COPY --from=builder /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
COPY --from=builder /out/notifications /usr/local/bin/notifications
USER app
ENTRYPOINT ["/usr/local/bin/notifications"]
