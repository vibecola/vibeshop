// Команда backfill-progress — разовый досчёт кривой удержания по истории.
//
// Корзины с шагом 10% завела миграция 027, а сырьё лежит
// EVENTS_RETENTION_MONTHS месяцев: у кривой уже есть история, её нужно только
// разложить. Без досчёта экран за первый месяц показал бы не «данных нет», а
// прямую по полу — на графике это неотличимо от «все уходят на первой секунде».
//
// Считает тем же кодом, что и воркер (store.BackfillProgress → progress.Of):
// вторая реализация того же правила разошлась бы с первой на первой правке, и
// разошлась бы молча.
//
// Идёт СУТКАМИ, а не одним запросом: в памяти висит один день сырья, а не год,
// и прерванный прогон переделывать целиком не надо — досчёт перезаписывает
// корзины, а не доливает их, поэтому повторный запуск по тем же дням даёт тот
// же результат.
//
// По текущим суткам параллельно с воркером гнать не стоит: событие, приехавшее
// между выборкой и записью, потеряет свой вклад. Лечится повторным прогоном по
// этому дню.
//
//	backfill-progress                      — от самого старого события до сейчас
//	backfill-progress --from 2026-01-01    — с указанной даты (МСК)
//	backfill-progress --from … --to …      — закрытый период, --to включительно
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
	"github.com/buildshop/analytics/internal/store"
)

// dateLayout — только дата: границы суток команда режет сама, по Москве, и
// принимать от вызывающего время значило бы предлагать посчитать половину дня.
const dateLayout = "2006-01-02"

func main() {
	fromFlag := flag.String("from", "", "с какой даты считать (ГГГГ-ММ-ДД, МСК); пусто — от самого старого события")
	toFlag := flag.String("to", "", "по какую дату включительно (ГГГГ-ММ-ДД, МСК); пусто — по сегодня")
	flag.Parse()

	log := slog.New(slog.NewJSONHandler(os.Stdout, nil)).With("service", "backfill-progress")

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

	log.Info("досчёт начат", "from", *from, "to", to)

	started := time.Now()
	var days, rows, sessions int64
	for day := *from; day.Before(to); day = day.AddDate(0, 0, 1) {
		next := day.AddDate(0, 0, 1)
		if next.After(to) {
			next = to
		}
		updated, counted, err := store.BackfillProgress(ctx, st.Pool(), day, next)
		if err != nil {
			// Не продолжаем: следующий день причину сбоя (снятая партиция,
			// нехватка памяти) не устранит, а частичный результат прочитается
			// как готовая кривая.
			log.Error("досчёт прерван", "day", day, "error", err)
			os.Exit(1)
		}
		days++
		rows += updated
		sessions += counted
		// Каждые сутки, а не в конце: проход по году идёт часами, и молчащая
		// команда неотличима от зависшей.
		//
		// Границы, а не «дата»: сутки режутся по Москве, а образ собран без
		// tzdata, и Format в UTC подписал бы день 28-го числа двадцать седьмым.
		log.Info("сутки посчитаны",
			"from", day.Format(time.RFC3339), "to", next.Format(time.RFC3339),
			"rows", updated, "sessions", counted)
	}

	log.Info("досчёт завершён",
		"days", days, "rows", rows, "sessions", sessions,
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
