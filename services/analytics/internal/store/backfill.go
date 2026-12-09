package store

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/buildshop/analytics/internal/aggday"
	"github.com/buildshop/analytics/internal/events"
	"github.com/buildshop/analytics/internal/progress"
)

// Досчёт кривой удержания по истории.
//
// Периодический проход воркера считает корзины на лету, из пачки: он затем и
// заведён. Но корзины с шагом 10% появились миграцией 027, а сырьё лежит
// EVENTS_RETENTION_MONTHS месяцев — то есть у кривой уже есть история, её
// нужно только разложить. Экран, начинающийся с нуля в день выката, показал бы
// не «данных нет», а прямую линию по полу: на графике это неотличимо от «все
// уходят на первой секунде».
//
// Считает ТЕМ ЖЕ кодом, что воркер (progress.Of и progress.Buckets): вторая
// реализация того же правила разошлась бы с первой на первой правке, и
// разошлась бы молча — сверить кривую за прошлый месяц не с чем.
//
// Пишет SET, а не «+=»: это пересборка, а не долив. Отсюда два следствия.
// Команду можно гонять повторно — результат тот же. И её нельзя гонять по
// текущим суткам параллельно с воркером: событие, приехавшее между SELECT и
// UPDATE, потеряет свой вклад. Лечится повторным прогоном по тому же дню.

// BackfillProgress — пересобрать корзины кривой за полуинтервал [from, to).
//
// Возвращает, сколько строк view_daily обновлено и сколько сессий в них учтено.
// Строки, которой нет, команда не создаёт: корзины без знаменателя (views у
// видео, reads у статьи) не значат ничего, а знаменатель пишет воркер.
func BackfillProgress(ctx context.Context, pool *pgxpool.Pool, from, to time.Time) (updated, sessions int64, err error) {
	buckets, sessions, err := collectProgress(ctx, pool, from, to)
	if err != nil {
		return 0, 0, err
	}
	if len(buckets) == 0 {
		return 0, 0, nil
	}
	updated, err = writeProgress(ctx, pool, buckets)
	return updated, sessions, err
}

// bucketKey — строка view_daily, которую пересобираем.
type bucketKey struct {
	entityType string
	entityID   int64
	day        time.Time
}

// selectProgressEventsSQL — сессии, у которых есть «докуда дошли».
//
// Три фильтра повторяют воркер, и каждый обязателен:
//
//   - action: корзины заполняют только просмотр ролика и чтение статьи. У
//     товара «докуда дошли» не существует;
//   - counted: числитель кривой обязан считаться по тому же набору, что её
//     знаменатель, иначе на роликах с накруткой удержание вышло бы за 100%;
//   - is_load_test: нагрузочный тест лежит в сырье наравне с остальным, но ни в
//     один дневной агрегат не идёт. Выражение то же, что в live.go: продюсер
//     кладёт флаг то булевым, то строкой.
//
// День считает БД тем же выражением, что и воркер (aggday): пояс с летним
// временем правильно знает только она.
var selectProgressEventsSQL = fmt.Sprintf(`
SELECT entity_type, entity_id, %s, action, engagement, attributes
FROM events
WHERE occurred_at >= $1 AND occurred_at < $2
  AND action IN ('video_view', 'article_read')
  AND counted
  AND coalesce(attributes->>'is_load_test', '') NOT IN ('true', '1')`, aggday.Expr(""))

// collectProgress — свернуть сырьё периода в корзины по (объект, день).
//
// Копится в памяти, а не считается в SQL, ровно ради одного: правило «докуда
// дошла сессия» живёт в internal/progress и должно быть одно на воркер и на
// досчёт. Объём приемлем, потому что вызывающий идёт сутками: в памяти висит
// один день, а не год.
func collectProgress(
	ctx context.Context, pool *pgxpool.Pool, from, to time.Time,
) (map[bucketKey][progress.Count]int64, int64, error) {
	rows, err := pool.Query(ctx, selectProgressEventsSQL, from, to)
	if err != nil {
		return nil, 0, fmt.Errorf("выборка сырья: %w", err)
	}
	defer rows.Close()

	out := make(map[bucketKey][progress.Count]int64)
	var sessions int64

	for rows.Next() {
		var (
			key        bucketKey
			action     string
			engagement *float64
			raw        []byte
		)
		if err := rows.Scan(&key.entityType, &key.entityID, &key.day,
			&action, &engagement, &raw); err != nil {
			return nil, 0, fmt.Errorf("чтение сырья: %w", err)
		}

		attrs, err := decodeAttributes(raw)
		if err != nil {
			return nil, 0, fmt.Errorf("атрибуты события: %w", err)
		}
		e := events.Event{Action: action, Attributes: attrs}
		if engagement != nil {
			e.Engagement = *engagement
		}

		total := out[key]
		for i, v := range progress.Buckets(progress.Of(e)) {
			total[i] += v
		}
		out[key] = total
		sessions++
	}
	if err := rows.Err(); err != nil {
		return nil, 0, fmt.Errorf("обход сырья: %w", err)
	}
	return out, sessions, nil
}

// decodeAttributes — attributes так, как их видит воркер.
//
// UseNumber обязателен: events.AttrInt читает только json.Number, а обычный
// разбор кладёт числа как float64 — max_position_ms молча стал бы нулём, и
// кривая по всему периоду легла бы в пол.
func decodeAttributes(raw []byte) (map[string]any, error) {
	if len(raw) == 0 {
		return nil, nil
	}
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.UseNumber()
	var attrs map[string]any
	if err := decoder.Decode(&attrs); err != nil {
		return nil, err
	}
	return attrs, nil
}

var updateProgressSQL = buildUpdateProgressSQL()

func buildUpdateProgressSQL() string {
	placeholders, _ := progress.Placeholders(4, "            ")
	return fmt.Sprintf(`
UPDATE view_daily d
SET %[1]s
FROM unnest($1::text[], $2::bigint[], $3::date[],
            %[3]s)
     AS t(entity_type, entity_id, day,
          %[2]s)
WHERE d.entity_type = t.entity_type
  AND d.entity_id = t.entity_id
  AND d.day = t.day`,
		progress.List("    ", "%[1]s = t.%[1]s"),
		progress.List("          ", "%s"),
		placeholders)
}

// writeProgress — одна пачка UPDATE на весь день.
func writeProgress(
	ctx context.Context, pool *pgxpool.Pool, buckets map[bucketKey][progress.Count]int64,
) (int64, error) {
	n := len(buckets)
	entityTypes := make([]string, 0, n)
	entityIDs := make([]int64, 0, n)
	days := make([]time.Time, 0, n)
	columns := newBucketColumns(n)

	i := 0
	for key, total := range buckets {
		entityTypes = append(entityTypes, key.entityType)
		entityIDs = append(entityIDs, key.entityID)
		days = append(days, key.day)
		for b, v := range total {
			columns[b][i] = v
		}
		i++
	}

	args := []any{entityTypes, entityIDs, days}
	args = appendBuckets(args, columns)

	tag, err := pool.Exec(ctx, updateProgressSQL, args...)
	if err != nil {
		return 0, fmt.Errorf("запись корзин: %w", err)
	}
	return tag.RowsAffected(), nil
}
