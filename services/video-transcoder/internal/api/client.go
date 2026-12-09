// Package api — обратный канал в api-server: /internal/video-posts/*.
//
// Воркер не ходит в Postgres (как и catalog-importer) — только HTTP с
// заголовком X-Admin-Token. Задачу он получает из Redis Stream, а сюда шлёт
// только отчёт: start -> heartbeat* -> complete | fail.
package api

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"time"

	"github.com/buildshop/video-transcoder/internal/observe"
)

// ErrNotFound — api-server ответил 404: записи больше нет (автор удалил видео,
// пока оно стояло в очереди). Повторять бессмысленно, задачу надо заакать.
var ErrNotFound = fmt.Errorf("видео-пост не найден")

// ErrStaleJob — 409 на start: запись уже не в 'queued'/'processing'. Штатный
// исход дубля задачи (реап реквеуил при живом сообщении в стриме, либо
// XAUTOCLAIM вернул то, что не успели заакнуть после complete). Работать не
// над чем — сообщение надо снять, но это не сбой.
var ErrStaleJob = fmt.Errorf("задача уже не в работе")

type Client struct {
	baseURL string
	token   string
	http    *http.Client
}

func New(baseURL, token string) *Client {
	return &Client{
		baseURL: baseURL,
		token:   token,
		// Отрезок на каждый отчёт и заголовки трассы задачи — api-server
		// встраивает start/complete/fail в ту же трассу (NEC-589).
		http: &http.Client{Timeout: 30 * time.Second, Transport: observe.HTTPTransport(http.DefaultTransport)},
	}
}

func (c *Client) Start(ctx context.Context, videoPostID int) error {
	return c.post(ctx, fmt.Sprintf("/internal/video-posts/%d/start", videoPostID), nil)
}

// Heartbeat продлевает аренду. progressPercent nil — если распарсить прогресс
// не удалось: продлить аренду важнее, чем сообщить проценты.
func (c *Client) Heartbeat(ctx context.Context, videoPostID int, progressPercent *int) error {
	body := map[string]any{}
	if progressPercent != nil {
		body["progress_percent"] = *progressPercent
	}
	return c.post(ctx, fmt.Sprintf("/internal/video-posts/%d/heartbeat", videoPostID), body)
}

// CompleteRequest — результат транскода, который уезжает в api-server.
//
// Width/Height — размеры выходного рендишна (transcode.OutputDimensions), а не
// исходника: из них приложение резервирует место под плитку до загрузки постера
// и старта плеера. Нули api-server трактует как «воркер их не прислал» и не
// трогает уже сохранённые значения, поэтому старый воркер выкат не ломает.
type CompleteRequest struct {
	DurationSeconds int
	PosterURL       string
	HLSMasterURL    string
	Width           int
	Height          int
}

func (c *Client) Complete(ctx context.Context, videoPostID int, req CompleteRequest) error {
	body := map[string]any{
		"duration_seconds": req.DurationSeconds,
		"poster_url":       req.PosterURL,
		"hls_master_url":   req.HLSMasterURL,
	}
	// Только осмысленные значения: api-server валидирует width/height как > 0,
	// и нули (ffprobe не дал размеров) уронили бы весь complete на 422 —
	// ролик остался бы в processing из-за необязательного поля.
	if req.Width > 0 && req.Height > 0 {
		body["width"] = req.Width
		body["height"] = req.Height
	}
	return c.post(ctx, fmt.Sprintf("/internal/video-posts/%d/complete", videoPostID), body)
}

func (c *Client) Fail(ctx context.Context, videoPostID int, message string) error {
	// error_message уезжает в БД и показывается автору в его списке видео —
	// сюда нельзя класть сырой stderr ffmpeg (см. transcode.FriendlyError).
	return c.post(ctx, fmt.Sprintf("/internal/video-posts/%d/fail", videoPostID), map[string]any{
		"error_message": message,
	})
}

// post — один запрос с ретраями на сетевые сбои и 5xx.
//
// Ретраи здесь важнее, чем в обычном клиенте: потерянный complete означает,
// что реально готовое видео останется в processing и его через два таймаута
// heartbeat заберут на повторный транскод — то есть мы заплатим за него
// CPU второй раз просто из-за одного дрогнувшего соединения.
func (c *Client) post(ctx context.Context, path string, body map[string]any) error {
	const attempts = 4

	var payload []byte
	if body != nil {
		var err error
		if payload, err = json.Marshal(body); err != nil {
			return fmt.Errorf("не удалось сериализовать тело запроса: %w", err)
		}
	} else {
		payload = []byte("{}")
	}

	var lastErr error
	for attempt := 1; attempt <= attempts; attempt++ {
		if attempt > 1 {
			delay := time.Duration(1<<uint(attempt-2)) * time.Second // 1s, 2s, 4s
			select {
			case <-ctx.Done():
				return ctx.Err()
			case <-time.After(delay):
			}
		}

		req, err := http.NewRequestWithContext(ctx, http.MethodPost, c.baseURL+path, bytes.NewReader(payload))
		if err != nil {
			return err
		}
		req.Header.Set("Content-Type", "application/json")
		req.Header.Set("X-Admin-Token", c.token)

		resp, err := c.http.Do(req)
		if err != nil {
			lastErr = err
			continue
		}
		respBody, _ := io.ReadAll(io.LimitReader(resp.Body, 4096))
		resp.Body.Close()

		switch {
		case resp.StatusCode >= 200 && resp.StatusCode < 300:
			return nil
		case resp.StatusCode == http.StatusNotFound:
			return ErrNotFound
		case resp.StatusCode == http.StatusConflict:
			return ErrStaleJob
		case resp.StatusCode >= 500:
			lastErr = fmt.Errorf("%s: %d %s", path, resp.StatusCode, string(respBody))
			continue
		default:
			// 4xx кроме 404 — наша ошибка (кривой токен, невалидное тело).
			// Повтор её не исправит.
			return fmt.Errorf("%s: %d %s", path, resp.StatusCode, string(respBody))
		}
	}
	return fmt.Errorf("%s: не удалось после %d попыток: %w", path, attempts, lastErr)
}
