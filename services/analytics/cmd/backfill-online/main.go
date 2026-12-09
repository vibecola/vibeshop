// Команда backfill-online — разовый досчёт аудиторного агрегата по истории.
//
// Периодический проход воркера считает только последние часы: он затем и
// заведён, чтобы держать сегодняшний день свежим. Но сырьё лежит
// EVENTS_RETENTION_MONTHS месяцев, и экран «сколько людей в приложении» не
// обязан начинаться с нуля в день выката — история за этот срок уже есть, её
// нужно только разложить.
//
// Считает тем же кодом, что и воркер (rollup.OnlineRange): вторая реализация
// того же агрегата разошлась бы с первой на первой правке, и разошлась бы
// молча — сверить график за прошлый месяц не с чем.
//
// Идёт СУТКАМИ, а не одним запросом: пик одновременных считается в памяти по
// поминутной сетке, и «весь год разом» означал бы держать её целиком.
//
//	backfill-online                      — от самого старого события до сейчас
//	backfill-online --from 2026-01-01    — с указанной даты (МСК)
//	backfill-online --from … --to …      — закрытый период, --to включительно
//	backfill-online --window 10m         — другое окно онлайна
package main

import (
	"context"
	"flag"
	"fmt"
	"log/slog"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/buildshop/analytics/internal/config"
	"github.com/buildshop/analytics/internal/rollup"
	"github.com/buildshop/analytics/internal/store"
)

// dateLayout — только дата: границы суток команда режет сама, по Москве, и
// принимать от вызывающего время значило бы предлагать посчитать половину дня.
const dateLayout = "2006-01-02"

func main() {
	fromFlag := flag.String("from", "", "с какой даты считать (ГГГГ-ММ-ДД, МСК); пусто — от самого старого события")
	toFlag := flag.String("to", "", "по какую дату включительно (ГГГГ-ММ-ДД, МСК); пусто — по сегодня")
	window := flag.Duration("window", rollup.DefaultOnlineWindow, "окно онлайна")
	flag.Parse()

	log := slog.New(slog.NewJSONHandler(os.Stdout, nil)).With("service", "backfill-online")

	cfg, err := config.Load()
	if err != nil {
		log.Error("некорректная конфигурация", "error", err)
		os.Exit(1)
	}

	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()

	st, err := store.New(ctx, cfg.DSN(), cfg.DBPoolMinSize, cfg.DBPoolMaxSize)
	if err != nil {
		log.Error("не удалось подключиться к PostgreSQL", "error", err)
		os.Exit(1)
	}
	defer st.Close()

	from, to, err := period(ctx, st, *fromFlag, *toFlag)
	if err != nil {
		log.Error("не удалось определить период", "error", err)
		os.Exit(1)
	}
	if from == nil {
		log.Info("считать нечего: в events нет ни одного события")
		return
	}

	log.Info("досчёт начат", "from", *from, "to", to, "window_minutes", int(*window/time.Minute))

	started := time.Now()
	var days, hours int64
	for day := *from; day.Before(to); day = day.AddDate(0, 0, 1) {
		next := day.AddDate(0, 0, 1)
		if next.After(to) {
			next = to
		}
		n, err := rollup.OnlineRange(ctx, st.Pool(), day, next, *window)
		if err != nil {
			// Не продолжаем: следующий день ляжет поверх, а причину сбоя
			// (нехватка памяти, снятая партиция) она не устранит.
			log.Error("досчёт прерван", "day", day, "error", err)
			os.Exit(1)
		}
		days++
		hours += n
		// Каждые сутки, а не в конце: проход по году идёт часами, и молчащая
		// команда неотличима от зависшей.
		//
		// Границы, а не «дата»: сутки режутся по Москве, а образ собран без
		// tzdata, и Format в UTC подписал бы день 28-го числа двадцать седьмым.
		// Показать честный интервал дешевле, чем тащить в контейнер зоны ради
		// подписи в логе.
		log.Info("сутки посчитаны",
			"from", day.Format(time.RFC3339), "to", next.Format(time.RFC3339), "hours", n)
	}

	log.Info("досчёт завершён",
		"days", days, "hours", hours,
		"duration_ms", time.Since(started).Milliseconds())
}

// period — границы досчёта в местном поясе.
//
// Обе границы считает БД: пояс с его правилами знает она (см. пакет aggday), а
// «сегодня» у контейнера и у базы — разные дни, если часы разошлись через
// полночь.
func period(ctx context.Context, st *store.Store, fromFlag, toFlag string) (*time.Time, time.Time, error) {
	var (
		from time.Time
		to   time.Time
	)

	if fromFlag == "" {
		var oldest *time.Time
		if err := st.Pool().QueryRow(ctx, `SELECT min(occurred_at) FROM events`).Scan(&oldest); err != nil {
			return nil, to, fmt.Errorf("самое старое событие: %w", err)
		}
		if oldest == nil {
			return nil, to, nil
		}
		if err := st.Pool().QueryRow(ctx, midnightSQL, *oldest).Scan(&from); err != nil {
			return nil, to, fmt.Errorf("полночь первого дня: %w", err)
		}
	} else {
		d, err := time.Parse(dateLayout, fromFlag)
		if err != nil {
			return nil, to, fmt.Errorf("--from: ожидается ГГГГ-ММ-ДД, получено %q", fromFlag)
		}
		if err := st.Pool().QueryRow(ctx, midnightOfDateSQL, d.Format(dateLayout)).Scan(&from); err != nil {
			return nil, to, fmt.Errorf("полночь --from: %w", err)
		}
	}

	if toFlag == "" {
		if err := st.Pool().QueryRow(ctx, `SELECT now()`).Scan(&to); err != nil {
			return nil, to, fmt.Errorf("текущее время БД: %w", err)
		}
	} else {
		d, err := time.Parse(dateLayout, toFlag)
		if err != nil {
			return nil, to, fmt.Errorf("--to: ожидается ГГГГ-ММ-ДД, получено %q", toFlag)
		}
		// --to включительно: считаем до полуночи СЛЕДУЮЩИХ суток.
		if err := st.Pool().QueryRow(ctx, midnightOfDateSQL,
			d.AddDate(0, 0, 1).Format(dateLayout)).Scan(&to); err != nil {
			return nil, to, fmt.Errorf("полночь --to: %w", err)
		}
	}

	if !to.After(from) {
		return nil, to, fmt.Errorf("период пуст: from=%s to=%s", from, to)
	}
	return &from, to, nil
}

const (
	midnightSQL       = `SELECT (date_trunc('day', $1::timestamptz AT TIME ZONE 'Europe/Moscow') AT TIME ZONE 'Europe/Moscow')`
	midnightOfDateSQL = `SELECT (($1::date)::timestamp AT TIME ZONE 'Europe/Moscow')`
)
