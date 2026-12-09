package observe

import (
	"context"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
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

func setup(t *testing.T, apiServerURL string) *collect {
	t.Helper()
	c := &collect{}
	if err := sentry.Init(sentry.ClientOptions{
		Dsn:                     "http://k@localhost/1",
		Transport:               c,
		EnableTracing:           true,
		TracesSampler:           sentry.TracesSampler(sampler),
		TracePropagationTargets: []string{apiServerURL},
	}); err != nil {
		t.Fatal(err)
	}
	enabled = true
	t.Cleanup(func() { enabled = false; _ = sentry.Init(sentry.ClientOptions{}) })
	return c
}

const traceID = "0123456789abcdef0123456789abcdef"

func TestJobContinuesTheEnqueuersTraceIntoItsReports(t *testing.T) {
	var got []string
	var mu sync.Mutex
	api := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		got = append(got, r.Header.Get("sentry-trace"))
		mu.Unlock()
	}))
	defer api.Close()
	other := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("sentry-trace") != "" {
			t.Error("заголовок трассы ушёл не в api-server")
		}
	}))
	defer other.Close()

	c := setup(t, api.URL)
	client := &http.Client{Transport: HTTPTransport(http.DefaultTransport)}

	// Постановщик задачу не писал (флаг -0) — транскод пишется всё равно.
	ctx, finish := Job(context.Background(), traceID+"-0123456789abcdef-0", "", 42)
	for _, url := range []string{api.URL + "/internal/video-posts/42/start", other.URL + "/x"} {
		req, _ := http.NewRequestWithContext(ctx, http.MethodPost, url, nil)
		resp, err := client.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		_ = resp.Body.Close()
	}
	finish()

	if len(got) != 1 || !strings.HasPrefix(got[0], traceID+"-") {
		t.Fatalf("api-server получил %q, ждали трассу %s", got, traceID)
	}
	tx := c.byType("transaction")
	if len(tx) != 1 {
		t.Fatalf("транзакций %d, ждали 1", len(tx))
	}
	if id := tx[0].Contexts["trace"]["trace_id"]; id.(sentry.TraceID).String() != traceID {
		t.Fatalf("trace_id транзакции %v", id)
	}
	if tx[0].Tags["video_post_id"] != "42" {
		t.Fatalf("теги: %+v", tx[0].Tags)
	}
}

func TestJobWithoutTraceStartsItsOwn(t *testing.T) {
	c := setup(t, "http://api-server:8000")
	_, finish := Job(context.Background(), "", "", 7)
	finish()
	if n := len(c.byType("transaction")); n != 1 {
		t.Fatalf("транзакций %d, ждали 1", n)
	}
}

func TestErrorLogBecomesOneEventPerMinute(t *testing.T) {
	c := setup(t, "http://api-server:8000")
	log := slog.New(SlogHandler(slog.NewJSONHandler(io.Discard, nil)))
	for range 3 {
		log.Error("чтение стрима не удалось", "error", io.ErrUnexpectedEOF)
	}
	if n := len(c.byType("")); n != 1 {
		t.Fatalf("событий %d, ждали 1", n)
	}
}

func TestDisabledJobIsANoop(t *testing.T) {
	enabled = false
	ctx := context.Background()
	got, finish := Job(ctx, traceID+"-0123456789abcdef-1", "", 1)
	finish()
	if got != ctx {
		t.Fatal("выключенный Sentry подменил контекст")
	}
}

func TestErrorInsideAJobJoinsItsTraceAndTags(t *testing.T) {
	c := setup(t, "http://api-server:8000")
	log := slog.New(SlogHandler(slog.NewJSONHandler(io.Discard, nil)))

	ctx, finish := Job(context.Background(), "", "", 42)
	log.ErrorContext(ctx, "транскодирование не удалось", "error", io.ErrUnexpectedEOF)
	finish()

	events, tx := c.byType(""), c.byType("transaction")
	if len(events) != 1 || len(tx) != 1 {
		t.Fatalf("событий %d, транзакций %d", len(events), len(tx))
	}
	if events[0].Contexts["trace"]["trace_id"] != tx[0].Contexts["trace"]["trace_id"] {
		t.Fatal("ошибка задачи не в трассе её транзакции")
	}
	if events[0].Tags["video_post_id"] != "42" {
		t.Fatalf("теги ошибки: %+v", events[0].Tags)
	}
}

func TestDifferentCausesOfOneMessageAreNotThrottledTogether(t *testing.T) {
	c := setup(t, "http://api-server:8000")
	log := slog.New(SlogHandler(slog.NewJSONHandler(io.Discard, nil)))
	log.Error("транскодирование не удалось", "error", io.ErrUnexpectedEOF)
	log.Error("транскодирование не удалось", "error", io.ErrShortWrite)
	log.Error("транскодирование не удалось", "error", io.ErrShortWrite)
	if n := len(c.byType("")); n != 2 {
		t.Fatalf("событий %d, ждали 2 — по одному на причину", n)
	}
}

func TestMachineTokensAreScrubbedFromRequestHeaders(t *testing.T) {
	ev := &sentry.Event{Request: &sentry.Request{Headers: map[string]string{
		"X-Admin-Token": "secret", "x-service-token": "s2", "Accept": "application/json",
	}}}
	scrubEvent(ev, nil)
	if ev.Request.Headers["X-Admin-Token"] != "[Filtered]" || ev.Request.Headers["x-service-token"] != "[Filtered]" {
		t.Fatalf("токен не вырезан: %+v", ev.Request.Headers)
	}
	if ev.Request.Headers["Accept"] != "application/json" {
		t.Fatal("вырезано лишнее")
	}
}

func TestOutageOverManyJobsIsOneEventNotOnePerJob(t *testing.T) {
	c := setup(t, "http://api-server:8000")
	log := slog.New(SlogHandler(slog.NewJSONHandler(io.Discard, nil)))
	for id := 1; id <= 5; id++ {
		err := fmt.Errorf("/internal/video-posts/%d/start: 503 Service Unavailable", id)
		log.Error("не удалось отметить начало транскодирования", "error", err)
	}
	if n := len(c.byType("")); n != 1 {
		t.Fatalf("событий %d, ждали 1 — задачи разные, поломка одна", n)
	}
}

func TestThrottleTableForgetsStaleKeys(t *testing.T) {
	th := &throttle{last: map[string]time.Time{}}
	old := time.Now().Add(-2 * errorThrottle)
	for i := 0; i < throttleMaxKeys; i++ {
		th.last[fmt.Sprint(i)] = old
	}
	th.allow("новый", time.Now())
	if len(th.last) != 1 {
		t.Fatalf("в таблице %d ключей, ждали 1", len(th.last))
	}
}
