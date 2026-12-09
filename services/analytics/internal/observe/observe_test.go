package observe

import (
	"context"
	"encoding/hex"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"sync"
	"testing"
	"time"

	"github.com/getsentry/sentry-go"
)

type collect struct {
	mu     sync.Mutex
	events []*sentry.Event
}

func (c *collect) Flush(time.Duration) bool              { return true }
func (c *collect) FlushWithContext(context.Context) bool { return true }
func (c *collect) Configure(sentry.ClientOptions)        {}
func (c *collect) Close()                                {}
func (c *collect) SendEvent(e *sentry.Event) {
	c.mu.Lock()
	c.events = append(c.events, e)
	c.mu.Unlock()
}
func (c *collect) byType(kind string) (out []*sentry.Event) {
	c.mu.Lock()
	defer c.mu.Unlock()
	for _, e := range c.events {
		if e.Type == kind {
			out = append(out, e)
		}
	}
	return out
}

// setup включает Sentry с перехватом событий; Init сюда не зовётся — ему нужен
// DSN из окружения, а тестам нужен свой транспорт.
func setup(t *testing.T) *collect {
	t.Helper()
	c := &collect{}
	if err := sentry.Init(sentry.ClientOptions{
		Dsn:           "http://k@localhost/1",
		Transport:     c,
		EnableTracing: true,
		TracesSampler: sentry.TracesSampler(sampler),
		// Те же хуки, что ставит Init.
		BeforeSend:            scrubEvent,
		BeforeSendTransaction: scrubEvent,
	}); err != nil {
		t.Fatal(err)
	}
	enabled = true
	t.Cleanup(func() { enabled = false; _ = sentry.Init(sentry.ClientOptions{}) })
	return c
}

const traceID = "0123456789abcdef0123456789abcdef"

func TestHTTPContinuesTheCallersTrace(t *testing.T) {
	c := setup(t)
	h := HTTP(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {}))

	req := httptest.NewRequest("POST", "/internal/reports/summary", nil)
	req.Header.Set("sentry-trace", traceID+"-0123456789abcdef-1")
	h.ServeHTTP(httptest.NewRecorder(), req)

	tx := c.byType("transaction")
	if len(tx) != 1 {
		t.Fatalf("транзакций %d, ждали 1", len(tx))
	}
	if got := tx[0].Contexts["trace"]["trace_id"]; got != sentry.TraceID(mustTrace(t)) {
		t.Fatalf("trace_id %v, ждали %s", got, traceID)
	}
}

func TestHealthIsNeverTraced(t *testing.T) {
	c := setup(t)
	h := HTTP(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {}))
	req := httptest.NewRequest("GET", "/internal/health", nil)
	req.Header.Set("sentry-trace", traceID+"-0123456789abcdef-1")
	h.ServeHTTP(httptest.NewRecorder(), req)
	if n := len(c.byType("transaction")); n != 0 {
		t.Fatalf("health записан %d раз", n)
	}
}

func TestErrorLogBecomesOneEventPerMinute(t *testing.T) {
	c := setup(t)
	log := slog.New(SlogHandler(slog.NewJSONHandler(io.Discard, nil))).With("stream", "analytics:views")

	boom := errors.New(`ERROR: new row violates check constraint "events_action_check"`)
	for range 5 {
		log.Error("батч не записан", "error", boom)
	}
	log.Warn("предупреждение событием не становится")

	events := c.byType("")
	if len(events) != 1 {
		t.Fatalf("событий %d, ждали 1 (повторы в пределах минуты — нет)", len(events))
	}
	e := events[0]
	if len(e.Exception) != 1 || e.Exception[0].Value != boom.Error() {
		t.Fatalf("исключение не из атрибута error: %+v", e.Exception)
	}
	if e.Extra["stream"] != "analytics:views" || e.Extra["message"] != "батч не записан" {
		t.Fatalf("атрибуты не доехали: %+v", e.Extra)
	}
}

func TestEnvironmentNames(t *testing.T) {
	for in, want := range map[string]string{"prod": "production", " Production ": "production", "": "production", "dev": "dev"} {
		if got := environment(in); got != want {
			t.Errorf("environment(%q) = %q, ждали %q", in, got, want)
		}
	}
}

func mustTrace(t *testing.T) [16]byte {
	t.Helper()
	raw, err := hex.DecodeString(traceID)
	if err != nil {
		t.Fatal(err)
	}
	return [16]byte(raw)
}

func TestAdminTokenNeverLeavesInTheTransaction(t *testing.T) {
	c := setup(t)
	h := HTTP(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {}))
	req := httptest.NewRequest("POST", "/internal/reports/summary", nil)
	req.Header.Set("sentry-trace", traceID+"-0123456789abcdef-1")
	req.Header.Set("X-Admin-Token", "боевой-токен")
	h.ServeHTTP(httptest.NewRecorder(), req)

	tx := c.byType("transaction")
	if len(tx) != 1 || tx[0].Request == nil {
		t.Fatalf("транзакция без запроса: %+v", tx)
	}
	for name, value := range tx[0].Request.Headers {
		if value == "боевой-токен" {
			t.Fatalf("токен уехал в заголовке %s", name)
		}
	}
}

func TestDifferentCausesOfOneMessageAreNotThrottledTogether(t *testing.T) {
	c := setup(t)
	log := slog.New(SlogHandler(slog.NewJSONHandler(io.Discard, nil)))
	log.Error("батч не записан", "error", errors.New("check constraint"))
	log.Error("батч не записан", "error", errors.New("connection reset"))
	if n := len(c.byType("")); n != 2 {
		t.Fatalf("событий %d, ждали 2", n)
	}
}
