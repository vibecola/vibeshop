// Package partitions — обслуживание месячных партиций таблицы events.
//
// Делает ровно две вещи и обе про «папки», а не про строки: заводит куски на
// несколько месяцев вперёд и удаляет те, что старше срока хранения. Ничего не
// считает — дневные агрегаты пишутся на приёме событий и живут вечно.
//
// Почему это воркер, а не что-то другое:
//
//   - не cmd/migrate: он one-shot и работает только на деплое. Не деплоились
//     полтора месяца — партиции кончились, вставка пошла в DEFAULT. Плюс
//     удаление старого требует регулярности по определению;
//   - не ленивое создание перед вставкой: DDL в горячем пути на каждую пачку,
//     гонки между воркерами и лишний round-trip там, где его быть не должно;
//   - не pg_cron/pg_partman: первому нужен shared_preload_libraries и рестарт
//     Postgres, второму — расширение в образе БД. Лишняя зависимость в
//     инфраструктуре ради одной таблицы, о которой придётся помнить при
//     каждом переезде.
//
// Воркер уже единственный писатель в эту таблицу и уже долгоживущий процесс с
// готовым пулом.
package partitions

import (
	"context"
	"fmt"
	"log/slog"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
)

// Name — имя партиции за месяц: events_2026_08.
func Name(month time.Time) string {
	return "events_" + month.Format("2006_01")
}

// monthStart — первое число месяца в UTC.
//
// UTC, а не локальная зона: границы партиций сравниваются с occurred_at, а он
// хранится в timestamptz. Считая границы в зоне процесса, мы получили бы на
// машине с другим TZ куски, сдвинутые на несколько часов, и строки последнего
// часа месяца поехали бы в соседний.
func monthStart(t time.Time) time.Time {
	t = t.UTC()
	return time.Date(t.Year(), t.Month(), 1, 0, 0, 0, 0, time.UTC)
}

// MonthsAhead — месяцы, которые должны существовать: текущий плюс ahead вперёд.
func MonthsAhead(now time.Time, ahead int) []time.Time {
	months := make([]time.Time, 0, ahead+1)
	start := monthStart(now)
	for i := 0; i <= ahead; i++ {
		months = append(months, start.AddDate(0, i, 0))
	}
	return months
}

// EnsureAhead создаёт недостающие партиции на ahead месяцев вперёд.
//
// Запас в несколько месяцев, а не один: проход может не отработать — воркер
// лежал, БД была недоступна, контейнер не поднялся. Запас превращает «вставка
// сломалась ночью» в «есть несколько месяцев на починку».
//
// CREATE TABLE IF NOT EXISTS: партицию мог создать другой воркер (реплики
// читают одну и ту же БД), и гонка здесь штатная, а не ошибка.
func EnsureAhead(ctx context.Context, pool *pgxpool.Pool, now time.Time, ahead int) ([]string, error) {
	if ahead < 1 {
		return nil, fmt.Errorf("запас должен быть не меньше месяца, получено %d", ahead)
	}
	var created []string
	for _, month := range MonthsAhead(now, ahead) {
		name := Name(month)
		sql := fmt.Sprintf(
			`CREATE TABLE IF NOT EXISTS %s PARTITION OF events FOR VALUES FROM ('%s') TO ('%s')`,
			name,
			month.Format("2006-01-02"),
			month.AddDate(0, 1, 0).Format("2006-01-02"),
		)
		if _, err := pool.Exec(ctx, sql); err != nil {
			return created, fmt.Errorf("создание партиции %s: %w", name, err)
		}
		created = append(created, name)
	}
	return created, nil
}

// existingSQL — имена месячных партиций events. DEFAULT сюда не попадает: у неё
// нет границ, и удалять её нельзя — это страховка от падения вставки.
const existingSQL = `
SELECT c.relname
FROM pg_class c
JOIN pg_inherits i ON i.inhrelid = c.oid
JOIN pg_class p ON p.oid = i.inhparent
WHERE p.relname = 'events'
  AND c.relname ~ '^events_[0-9]{4}_[0-9]{2}$'
ORDER BY c.relname`

// Obsolete — партиции, целиком лежащие раньше границы хранения.
//
// Отбор по имени, а не по границам из каталога: имя строится нами и содержит
// месяц, а разбор pg_get_expr(relpartbound) означал бы парсинг человекочитаемой
// строки, которая от версии к версии может меняться.
func Obsolete(existing []string, now time.Time, retentionMonths int) []string {
	cutoff := monthStart(now).AddDate(0, -retentionMonths, 0)
	var old []string
	for _, name := range existing {
		month, err := time.Parse("2006_01", name[len("events_"):])
		if err != nil {
			continue
		}
		if month.Before(cutoff) {
			old = append(old, name)
		}
	}
	return old
}

// DropOld удаляет партиции старше срока хранения.
//
// DROP, а не DELETE: смысл партиционирования ровно в этом — снос куска это
// операция с каталогом, а не перелопачивание миллионов строк с раздуванием WAL
// и вакуумом следом.
//
// Одной командой, без предварительного DETACH CONCURRENTLY. Задумано было с
// ним — он не берёт ACCESS EXCLUSIVE на родителя и потому не останавливает
// приём, — но на живой БД выяснилось, что отцеплять параллельно нельзя, пока у
// таблицы есть DEFAULT-партиция (SQLSTATE 55000). Выбор из двух:
//
//   - убрать DEFAULT ради параллельного отцепления. Тогда сломавшееся
//     обслуживание роняет ВСТАВКУ — то есть теряются события, а не место;
//   - оставить DEFAULT и брать короткую блокировку раз в сутки.
//
// Второе очевидно дешевле: DROP партиции не сканирует данные, это правка
// каталога, и приём событий встаёт на миллисекунды. А раз параллельность всё
// равно недоступна, отдельный DETACH перед DROP не даёт ничего, кроме
// возможности умереть между двумя командами и оставить отцепленный кусок,
// который следующий проход уже не найдёт.
func DropOld(ctx context.Context, pool *pgxpool.Pool, now time.Time, retentionMonths int) ([]string, error) {
	if retentionMonths < 1 {
		return nil, fmt.Errorf("срок хранения должен быть не меньше месяца, получено %d", retentionMonths)
	}
	rows, err := pool.Query(ctx, existingSQL)
	if err != nil {
		return nil, fmt.Errorf("список партиций: %w", err)
	}
	var existing []string
	for rows.Next() {
		var name string
		if err := rows.Scan(&name); err != nil {
			rows.Close()
			return nil, err
		}
		existing = append(existing, name)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}

	var dropped []string
	for _, name := range Obsolete(existing, now, retentionMonths) {
		// DROP партиции отцепляет её сам — отдельная команда не нужна.
		if _, err := pool.Exec(ctx, fmt.Sprintf("DROP TABLE %s", name)); err != nil {
			return dropped, fmt.Errorf("удаление %s: %w", name, err)
		}
		dropped = append(dropped, name)
	}
	return dropped, nil
}

// CheckDefault — сколько строк осело в DEFAULT-партиции.
//
// Ненулевое значение означает, что обслуживание сломано: события пишутся в
// кусок без границ, который потом нельзя ни отцепить по сроку, ни разложить
// автоматически. Хуже того, пока DEFAULT непуста, перекрывающую её партицию
// нельзя присоединить вовсе — то есть авария чинится только вручную, и узнать
// о ней надо раньше, чем накопится много.
func CheckDefault(ctx context.Context, pool *pgxpool.Pool) (int64, error) {
	var n int64
	if err := pool.QueryRow(ctx, "SELECT count(*) FROM events_default").Scan(&n); err != nil {
		return 0, fmt.Errorf("проверка DEFAULT-партиции: %w", err)
	}
	return n, nil
}

// Maintain — один проход обслуживания: создать вперёд, удалить старое,
// проверить DEFAULT.
//
// Порядок важен: сначала создание. Если проход упадёт на удалении, вставке уже
// есть куда писать — а обратный порядок оставил бы её без партиции.
func Maintain(ctx context.Context, pool *pgxpool.Pool, ahead, retentionMonths int, log *slog.Logger) {
	now := time.Now().UTC()

	if _, err := EnsureAhead(ctx, pool, now, ahead); err != nil {
		if ctx.Err() == nil {
			log.Error("не удалось создать партиции", "error", err)
		}
		return
	}

	dropped, err := DropOld(ctx, pool, now, retentionMonths)
	if err != nil && ctx.Err() == nil {
		log.Error("не удалось удалить старые партиции", "error", err)
	}
	if len(dropped) > 0 {
		log.Info("удалены партиции старше срока хранения",
			"partitions", dropped, "retention_months", retentionMonths)
	}

	if n, err := CheckDefault(ctx, pool); err != nil {
		if ctx.Err() == nil {
			log.Error("не удалось проверить DEFAULT-партицию", "error", err)
		}
	} else if n > 0 {
		// WARNING, а не Info: строки в DEFAULT — это авария обслуживания,
		// которую придётся разбирать руками.
		log.Warn("в DEFAULT-партиции есть строки: обслуживание партиций сломано",
			"rows", n)
	}
}

// Loop гоняет обслуживание по интервалу; первый проход — сразу при старте.
func Loop(ctx context.Context, pool *pgxpool.Pool, interval time.Duration, ahead, retentionMonths int, log *slog.Logger) {
	Maintain(ctx, pool, ahead, retentionMonths, log)

	ticker := time.NewTicker(interval)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			Maintain(ctx, pool, ahead, retentionMonths, log)
		}
	}
}
