// Package observe — Sentry/GlitchTip для сервиса аналитики (NEC-589).
//
// Три вещи и ничего сверх:
//
//   - HTTP: внутренний API отчётов продолжает трассу api-server по входящему
//     sentry-trace. Кабинет компании «грузится 3 секунды» раскладывается тогда
//     на api-server и на этот сервис в одной трассе, а не в двух несвязанных.
//   - Ошибки: всё, что воркер пишет в slog уровнем Error, уходит ещё и событием.
//     Раньше такие ошибки жили только в `docker logs` — например, батч,
//     который бесконечно ретраится на нарушении CHECK после невыкаченной
//     миграции, не был виден никому, пока не спросят про пустой отчёт.
//   - Панику в обработчике HTTP ловит sentryhttp и пробрасывает дальше.
//
// Трассы потока событий НЕ пишутся, и это решение, а не пропуск: воркер читает
// пачками по сотне событий из десятков разных запросов, и «продолжить трассу
// запроса» в такой пачке нечего — у неё нет одного родителя. Время обработки
// пачки видно по метрикам, а не по трассам.
//
// Пустой SENTRY_DSN — выключено: Init ничего не делает, обёртки прозрачны.
package observe

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"os"
	"strings"
	"sync"
	"time"

	"github.com/getsentry/sentry-go"
	sentryhttp "github.com/getsentry/sentry-go/http"
)

// Доля трассировки своих запросов. Отчёты зовёт только api-server, их немного;
// его «да» дописывается всегда (см. sampler).
const baseTracesRate = 0.1

// Одна и та же ошибка не чаще раза в эту паузу. Воркер ретраит упавший батч
// каждые несколько секунд, и без предела один сломанный стрим выжег бы квоту
// проекта за час — при том что GlitchTip всё равно сложил бы их в одну группу.
const errorThrottle = time.Minute

// throttleMaxKeys — после скольких ключей таблица ограничения чистится от
// устаревших.
const throttleMaxKeys = 256

var enabled bool

// Init включает Sentry по окружению: SENTRY_DSN, SENTRY_RELEASE (вшит в образ
// при сборке) и env сервиса. Возвращает функцию досылки очереди перед выходом.
func Init(service, env string) (flush func(), err error) {
	dsn := strings.TrimSpace(os.Getenv("SENTRY_DSN"))
	if dsn == "" {
		return func() {}, nil
	}
	err = sentry.Init(sentry.ClientOptions{
		Dsn:           dsn,
		Release:       strings.TrimSpace(os.Getenv("SENTRY_RELEASE")),
		Environment:   environment(env),
		ServerName:    service,
		EnableTracing: true,
		TracesSampler: sentry.TracesSampler(sampler),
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

// environment — те же имена, что у api-server и сайта: «production» для прода,
// иначе как есть. У аналитики ENV=prod, и без перевода события лежали бы в
// отдельном окружении GlitchTip, мимо фильтра остальных сервисов.
func environment(env string) string {
	switch strings.ToLower(strings.TrimSpace(env)) {
	case "prod", "production":
		return "production"
	case "":
		return "production"
	default:
		return strings.ToLower(strings.TrimSpace(env))
	}
}

func sampler(ctx sentry.SamplingContext) float64 {
	if strings.HasSuffix(ctx.Span.Name, "/health") {
		return 0
	}
	// Вызывающий уже пишет трассу: дописываем, иначе в дереве кабинета на месте
	// аналитики будет пустота.
	if ctx.Span.Sampled == sentry.SampledTrue {
		return 1
	}
	return baseTracesRate
}

// HTTP оборачивает обработчик: транзакция на запрос с продолжением входящей
// трассы и отлов паник. При выключенном Sentry отдаёт обработчик как есть.
func HTTP(h http.Handler) http.Handler {
	if !enabled {
		return h
	}
	return sentryhttp.New(sentryhttp.Options{Repanic: true}).Handle(h)
}

// SlogHandler пропускает записи в next без изменений, а записи уровня Error и
// выше дополнительно отправляет событием — не чаще раза в errorThrottle на
// одно сообщение.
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

// capture — событие с текстом записи заголовком (по нему GlitchTip и группирует)
// и атрибутами в extra. Ошибка из атрибута "error" становится исключением —
// тогда у события есть тип и стек.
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
