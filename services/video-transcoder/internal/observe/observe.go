// Package observe — Sentry/GlitchTip для транскодера (NEC-589).
//
// Задача приходит из Redis Stream, и до этого пакета трасса на очереди
// обрывалась: «автор загрузил ролик» (api-server) и «транскодер жевал его пять
// минут» жили отдельно. Теперь api-server кладёт заголовки трассы в сообщение
// (sentry_trace/sentry_baggage), а Job() продолжает её транзакцией на задачу.
// Отчёты воркера в api-server (start, complete, fail — heartbeat api-server
// сам не пишет) идут с теми же заголовками и встают в ту же трассу.
//
// Ошибки: всё, что воркер пишет в slog уровнем Error, уходит ещё и событием —
// одно сообщение не чаще раза в минуту (чтение стрима при лежащем Redis
// ретраится каждые пять секунд).
//
// Копия services/analytics/internal/observe по устройству: модули Go разные,
// общего пакета у них нет. Правка обработчика slog там — правка здесь.
//
// Пустой SENTRY_DSN — выключено, все функции прозрачны.
package observe

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"os"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/getsentry/sentry-go"
	sentryhttpclient "github.com/getsentry/sentry-go/httpclient"
)

// TaskOp — op транзакции на одну задачу транскода.
const TaskOp = "queue.task.transcode"

const errorThrottle = time.Minute

// throttleMaxKeys — после скольких ключей таблица ограничения чистится от
// устаревших.
const throttleMaxKeys = 256

var enabled bool

// Init включает Sentry по окружению: SENTRY_DSN, SENTRY_RELEASE (вшит в образ)
// и env сервиса. apiServerURL — единственный адресат заголовков трассы: S3 и
// ffmpeg их не знают, а чужому хосту наш номер трассы ни к чему.
func Init(service, env, apiServerURL string) (flush func(), err error) {
	dsn := strings.TrimSpace(os.Getenv("SENTRY_DSN"))
	if dsn == "" {
		return func() {}, nil
	}
	err = sentry.Init(sentry.ClientOptions{
		Dsn:                     dsn,
		Release:                 strings.TrimSpace(os.Getenv("SENTRY_RELEASE")),
		Environment:             environment(env),
		ServerName:              service,
		EnableTracing:           true,
		TracesSampler:           sentry.TracesSampler(sampler),
		TracePropagationTargets: []string{apiServerURL},
		// Служебные токены — из заголовков запроса в событии и транзакции.
		BeforeSend:            scrubEvent,
		BeforeSendTransaction: scrubEvent,
		SendDefaultPII:        false,
		AttachStacktrace:      true,
	})
	if err != nil {
		return func() {}, err
	}
	enabled = true
	sentry.ConfigureScope(func(scope *sentry.Scope) { scope.SetTag("service", service) })
	return func() { sentry.Flush(2 * time.Second) }, nil
}

func environment(env string) string {
	switch v := strings.ToLower(strings.TrimSpace(env)); v {
	case "prod", "production", "":
		return "production"
	default:
		return v
	}
}

// Задач транскода немного, и каждая — минуты CPU: пишем все.
func sampler(ctx sentry.SamplingContext) float64 {
	if ctx.Span.Op == TaskOp {
		return 1
	}
	return 0
}

// Job открывает транзакцию на задачу, продолжая трассу постановщика, и
// возвращает контекст для всего, что задача делает, плюс завершение.
func Job(ctx context.Context, trace, baggage string, videoPostID int) (context.Context, func()) {
	if !enabled {
		return ctx, func() {}
	}
	hub := sentry.CurrentHub().Clone()
	hub.Scope().SetTag("video_post_id", strconv.Itoa(videoPostID))
	ctx = sentry.SetHubOnContext(ctx, hub)
	tx := sentry.StartTransaction(ctx, "transcode",
		sentry.ContinueTrace(hub, trace, baggage),
		sentry.WithOpName(TaskOp),
		sentry.WithTransactionSource(sentry.SourceTask),
	)
	// Ошибка, записанная через log.ErrorContext(ctx, …) внутри задачи, берёт
	// этот хаб из контекста и встаёт в трассу транзакции, а не в случайную.
	hub.Scope().SetSpan(tx)
	return tx.Context(), tx.Finish
}

// HTTPTransport — транспорт для клиента api-server: отрезок на каждый запрос и
// заголовки трассы в него. Создавать после Init: адресатов заголовков
// транспорт берёт из настроек клиента в момент создания.
func HTTPTransport(base http.RoundTripper) http.RoundTripper {
	if !enabled {
		return base
	}
	return sentryhttpclient.NewSentryRoundTripper(base)
}

// SlogHandler пропускает записи в next, а уровень Error и выше отправляет ещё
// и событием — не чаще раза в errorThrottle на одно сообщение.
func SlogHandler(next slog.Handler) slog.Handler {
	return &slogHandler{next: next, seen: &throttle{last: map[string]time.Time{}}}
}

type throttle struct {
	mu   sync.Mutex
	last map[string]time.Time
}

func (t *throttle) allow(key string, now time.Time) bool {
	t.mu.Lock()
	defer t.mu.Unlock()
	if prev, ok := t.last[key]; ok && now.Sub(prev) < errorThrottle {
		return false
	}
	// Старые ключи выбрасываются, как только таблица подросла: иначе она жила
	// бы столько же, сколько процесс воркера.
	if len(t.last) >= throttleMaxKeys {
		for k, at := range t.last {
			if now.Sub(at) >= errorThrottle {
				delete(t.last, k)
			}
		}
	}
	t.last[key] = now
	return true
}

type slogHandler struct {
	next  slog.Handler
	attrs []slog.Attr
	seen  *throttle
}

func (h *slogHandler) Enabled(ctx context.Context, level slog.Level) bool {
	return h.next.Enabled(ctx, level)
}

func (h *slogHandler) Handle(ctx context.Context, r slog.Record) error {
	if enabled && r.Level >= slog.LevelError && h.seen.allow(throttleKey(r), r.Time) {
		capture(ctx, r, h.attrs)
	}
	return h.next.Handle(ctx, r)
}

func (h *slogHandler) WithAttrs(attrs []slog.Attr) slog.Handler {
	merged := append(append([]slog.Attr{}, h.attrs...), attrs...)
	return &slogHandler{next: h.next.WithAttrs(attrs), attrs: merged, seen: h.seen}
}

func (h *slogHandler) WithGroup(name string) slog.Handler {
	return &slogHandler{next: h.next.WithGroup(name), attrs: h.attrs, seen: h.seen}
}

func capture(ctx context.Context, r slog.Record, base []slog.Attr) {
	hub := sentry.GetHubFromContext(ctx)
	if hub == nil {
		hub = sentry.CurrentHub()
	}
	hub.WithScope(func(scope *sentry.Scope) {
		scope.SetLevel(sentry.LevelError)
		var cause error
		add := func(a slog.Attr) {
			if a.Key == "error" {
				if err, ok := a.Value.Any().(error); ok {
					cause = err
				}
			}
			scope.SetExtra(a.Key, a.Value.String())
		}
		for _, a := range base {
			add(a)
		}
		r.Attrs(func(a slog.Attr) bool {
			add(a)
			return true
		})
		scope.SetFingerprint([]string{r.Message})
		if cause != nil {
			scope.SetExtra("message", r.Message)
			hub.CaptureException(cause)
			return
		}
		hub.CaptureMessage(r.Message)
	})
}

// machineTokenHeaders — заголовки межсервисной авторизации. Без SendDefaultPII
// sentry-go вырезает только свой список (Authorization, Cookie, Token…), а
// X-Admin-Token в нём нет: транзакция внутреннего API уносила бы токен в
// request.headers. Тот же список, что у api-server (app/utils/sentry_scrubber.py).
var machineTokenHeaders = []string{"X-Admin-Token", "X-Service-Token", "X-Test-Token"}

func scrubEvent(event *sentry.Event, _ *sentry.EventHint) *sentry.Event {
	if event == nil || event.Request == nil {
		return event
	}
	for name := range event.Request.Headers {
		for _, secret := range machineTokenHeaders {
			if strings.EqualFold(name, secret) {
				event.Request.Headers[name] = "[Filtered]"
			}
		}
	}
	return event
}

// throttleKey — сообщение плюс ТИП корневой ошибки, а не её текст.
//
// По одному сообщению за минуту проходила бы только первая из разных причин
// «задача не удалась». Но и текст ошибки ключом быть не может: в нём путь с id
// видео и тело ответа, и простой api-server на выкате дал бы по событию на
// каждую задачу в очереди — ровно та лавина, от которой ограничение и стоит.
// Тип корня (ffmpeg, сеть, таймаут, наш sentinel) различает поломки и не
// различает задачи.
func throttleKey(r slog.Record) string {
	key := r.Message
	r.Attrs(func(a slog.Attr) bool {
		if a.Key != "error" {
			return true
		}
		if err, ok := a.Value.Any().(error); ok {
			root := err
			for next := errors.Unwrap(root); next != nil; next = errors.Unwrap(root) {
				root = next
			}
			key += "|" + fmt.Sprintf("%T", root)
			if isSentinel(root) {
				key += "|" + root.Error()
			}
		}
		return false
	})
	return key
}

// isSentinel — ошибка-значение без подробностей (io.EOF, наш ErrNotFound):
// её текст постоянен, и разные sentinel одного типа (*errors.errorString)
// различаются только им. Текст с цифрами или путями — уже подробности
// конкретной задачи, и ключом он не становится.
func isSentinel(err error) bool {
	_, wraps := err.(interface{ Unwrap() error })
	return !wraps && len(err.Error()) <= 64 && !strings.ContainsAny(err.Error(), "/0123456789")
}

// Exit досылает накопленные события и завершает процесс. os.Exit не выполняет
// defer, и ошибка, записанная прямо перед выходом (Redis недоступен при
// старте), терялась в очереди транспорта — ровно та, из-за которой контейнер
// и падает по кругу.
func Exit(code int) {
	if enabled {
		sentry.Flush(2 * time.Second)
	}
	os.Exit(code)
}
