// Команда analytics-worker — консьюмер Redis Streams аналитики.
//
// Наружу портов нет: HTTP-API отчётов (internal/api) слушает только внутреннюю
// сеть Docker и закрыт X-Admin-Token. Вход событий — стримы, выход — БД
// analytics. Останов по SIGTERM: текущая пачка досчитывается, недописанное
// остаётся в pending и подбирается при следующем старте.
//
//	analytics-worker         — бесконечный цикл
//	analytics-worker --once  — одна порция и выход (отладка)
package main

import (
	"context"
	"flag"
	"log/slog"
	"os"
	"os/signal"
	"strings"
	"syscall"

	"github.com/buildshop/analytics/internal/api"
	"github.com/buildshop/analytics/internal/config"
	"github.com/buildshop/analytics/internal/observe"
	"github.com/buildshop/analytics/internal/partitions"
	"github.com/buildshop/analytics/internal/queue"
	"github.com/buildshop/analytics/internal/rollup"
	"github.com/buildshop/analytics/internal/store"
	"github.com/buildshop/analytics/internal/worker"
)

func main() {
	once := flag.Bool("once", false, "обработать одну порцию и выйти (для отладки/тестов)")
	flag.Parse()

	cfg, err := config.Load()
	log := newLogger(cfg)
	if err != nil {
		log.Error("некорректная конфигурация", "error", err)
		os.Exit(1)
	}
	log = log.With("service", "analytics", "consumer", cfg.Consumer)

	// После конфига: окружение события берётся из ENV сервиса. Отказ Sentry
	// не повод не стартовать — отчёты и приём событий важнее отчётов об ошибках.
	flush, err := observe.Init("analytics", cfg.Env)
	if err != nil {
		log.Warn("Sentry не включён", "error", err)
	}
	defer flush()

	// Отмена по сигналу заводится ДО подключений: Redis или Postgres могут быть
	// недоступны минутами, и Ctrl+C в этот момент должен работать.
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()

	st, err := store.New(ctx, cfg.DSN(), cfg.DBPoolMinSize, cfg.DBPoolMaxSize)
	if err != nil {
		log.Error("не удалось подключиться к PostgreSQL", "error", err)
		observe.Exit(1)
	}
	defer st.Close()

	consumer, err := queue.New(cfg.RedisURL, cfg.Streams, cfg.Group, cfg.Consumer, cfg.StreamMaxLen)
	if err != nil {
		log.Error("не удалось создать Redis-клиент", "error", err)
		observe.Exit(1)
	}
	defer func() { _ = consumer.Close() }()

	if err := consumer.Ping(ctx); err != nil {
		log.Error("Redis недоступен", "error", err)
		observe.Exit(1)
	}
	if err := consumer.EnsureGroups(ctx); err != nil {
		log.Error("не удалось подготовить consumer-группы", "error", err)
		observe.Exit(1)
	}

	log.Info("воркер запущен",
		"group", cfg.Group, "streams", cfg.Streams,
		"batch_size", cfg.BatchSize, "env", cfg.Env)

	if *once {
		// Один проход по стримам, затем по одному проходу обслуживания: в
		// отладке нужно увидеть результат целиком, включая уникальных.
		worker.New(cfg, consumer, st, log).Run(ctx, true)
		if rows, err := rollup.Uniques(ctx, st.Pool(), cfg.UniqueRollupLookback); err != nil {
			log.Error("пересчёт уникальных не удался", "error", err)
		} else {
			log.Info("уникальные пересчитаны", "rows", rows)
		}
		if hours, err := rollup.Online(ctx, st.Pool(), onlineOptions(cfg)); err != nil {
			log.Error("пересчёт онлайна не удался", "error", err)
		} else {
			log.Info("онлайн пересчитан", "hours", hours)
		}
		partitions.Maintain(ctx, st.Pool(), cfg.PartitionAhead, cfg.EventsRetention, log)
		log.Info("воркер остановлен")
		return
	}

	// Внутренний API отчётов — в том же процессе: пул, конфиг и логгер у него
	// общие с воркером, а работы столько, что отдельный контейнер стоил бы
	// дороже, чем весит. Падение сервера роняет процесс целиком: молча
	// потерянный API означал бы кабинет компании, отвечающий 502 без следов в
	// логах воркера, — рестарт контейнера честнее.
	go func() {
		if err := api.Serve(ctx, cfg.HTTPAddr, st.Pool(), cfg.AdminToken, log); err != nil {
			log.Error("внутренний API остановлен с ошибкой", "error", err)
			stop()
		}
	}()

	// Все обслуживания — своими горутинами: они ходят в ту же БД, но к приёму
	// событий отношения не имеют и не должны задерживать чтение стримов.
	go rollup.Loop(ctx, st.Pool(), cfg.UniqueRollupEvery, cfg.UniqueRollupLookback, log)
	go rollup.OnlineLoop(ctx, st.Pool(), cfg.OnlineRollupEvery, onlineOptions(cfg), log)
	go partitions.Loop(ctx, st.Pool(), cfg.PartitionEvery,
		cfg.PartitionAhead, cfg.EventsRetention, log)

	worker.New(cfg, consumer, st, log).Run(ctx, false)
	log.Info("воркер остановлен")
}

// onlineOptions — параметры аудиторного прохода из конфига. Одно место на оба
// вызова (`--once` и цикл): разъехавшееся окно означало бы, что отладочный
// прогон считает не то же, что прод.
func onlineOptions(cfg *config.Config) rollup.OnlineOptions {
	return rollup.OnlineOptions{
		LookbackHours: cfg.OnlineRollupLookback,
		Window:        cfg.OnlineWindow,
	}
}

// newLogger терпит cfg == nil: логгер нужен, чтобы сообщить об ошибке загрузки
// конфига, то есть раньше, чем конфиг существует.
func newLogger(cfg *config.Config) *slog.Logger {
	level := slog.LevelInfo
	if cfg != nil {
		if err := level.UnmarshalText([]byte(strings.ToUpper(cfg.LogLevel))); err != nil {
			level = slog.LevelInfo
		}
	}
	// Записи уровня Error уходят ещё и в GlitchTip (internal/observe); до
	// observe.Init обёртка прозрачна.
	return slog.New(observe.SlogHandler(slog.NewJSONHandler(os.Stdout, &slog.HandlerOptions{Level: level})))
}
