// Package store — запись событий в PostgreSQL: сырьё + дневной агрегат.
//
// Три таблицы, у каждой своё назначение и свой ключ:
//   - events       — сырые события всех типов (источник истины);
//   - view_daily   — витрина и ранжирование: просмотры, показы, watch time,
//     глубина чтения. Ключ (entity, день), разреза по source нет;
//   - action_daily — воронка: сколько раз что произошло и откуда. Ключ
//     (entity, день, action, source), никаких весов и вердиктов.
//
// Уникальные зрители воркером не агрегируются — считаются запросом из events
// (COUNT(DISTINCT device_id)); это и есть главный потребитель сырья после того,
// как воронка переехала в action_daily. Redis для аналитики не используется, он
// только транспорт стримов.
//
// Пачка одного стрима пишется в одной транзакции: либо все события, либо ни
// одного — тогда они не ack-аются и будут перечитаны как pending.
package store

import (
	"context"
	"fmt"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgtype"
	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/buildshop/analytics/internal/aggday"
	"github.com/buildshop/analytics/internal/events"
	"github.com/buildshop/analytics/internal/progress"
)

type Store struct {
	pool *pgxpool.Pool
}

// New поднимает пул к БД analytics.
func New(ctx context.Context, dsn string, minConns, maxConns int32) (*Store, error) {
	cfg, err := pgxpool.ParseConfig(dsn)
	if err != nil {
		return nil, fmt.Errorf("некорректный DSN: %w", err)
	}
	cfg.MinConns = minConns
	cfg.MaxConns = maxConns
	cfg.MaxConnIdleTime = 5 * time.Minute

	pool, err := pgxpool.NewWithConfig(ctx, cfg)
	if err != nil {
		return nil, fmt.Errorf("не удалось создать пул: %w", err)
	}
	if err := pool.Ping(ctx); err != nil {
		pool.Close()
		return nil, fmt.Errorf("БД недоступна: %w", err)
	}
	return &Store{pool: pool}, nil
}

func (s *Store) Close() { s.pool.Close() }

// Pool — тот же пул для периодических пересчётов (internal/rollup). Отдельного
// подключения им не нужно: работают они редко и коротко, а второй пул означал
// бы вдвое больше соединений к БД ради одного запроса в несколько часов.
func (s *Store) Pool() *pgxpool.Pool { return s.pool }

func (s *Store) Ping(ctx context.Context) error { return s.pool.Ping(ctx) }

// HandleBatch пишет пачку событий одного стрима в одной транзакции.
func (s *Store) HandleBatch(ctx context.Context, evs []events.Event) error {
	if len(evs) == 0 {
		return nil
	}

	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return fmt.Errorf("не удалось начать транзакцию: %w", err)
	}
	defer func() { _ = tx.Rollback(ctx) }()

	stored, err := persistEvents(ctx, tx, evs)
	if err != nil {
		return fmt.Errorf("запись сырья: %w", err)
	}

	// Нагрузочный тест (attributes.is_load_test, см. events.Event.IsTest)
	// попадает в сырьё наравне с обычными событиями — этим и проверяют, что
	// приём выдержал поток, — но ни в один дневной агрегат не идёт: те читает
	// прод-дашборд, и k6 не должен двигать его числа.
	aggregatable := stored[:0:0]
	for _, e := range stored {
		if !e.IsTest {
			aggregatable = append(aggregatable, e)
		}
	}

	var views, videoViews, impressions, articleReads []events.Event
	for _, e := range aggregatable {
		switch e.Action {
		case "view":
			views = append(views, e)
		case "video_view":
			// Без фильтра по Counted: показ (impressions) — это факт начала
			// воспроизведения, а не решение антинакрутки. Остальные счётчики
			// внутри смотрят на Counted сами.
			videoViews = append(videoViews, e)
		case "impression":
			impressions = append(impressions, e)
		case "article_read":
			// Как и у видео, без фильтра по Counted: не прошедшая проверку
			// правдоподобия сессия остаётся в сырье ради кривой удержания по
			// блокам. Счётчики внутри смотрят на Counted сами.
			articleReads = append(articleReads, e)
		}
		// favorite_*/cart_*/contacts_click/share — только сырьё, без агрегата.
	}

	if len(views) > 0 {
		if err := upsertDaily(ctx, tx, views); err != nil {
			return fmt.Errorf("дневной агрегат просмотров: %w", err)
		}
	}
	if len(videoViews) > 0 {
		if err := upsertVideoDaily(ctx, tx, videoViews); err != nil {
			return fmt.Errorf("дневной агрегат видео: %w", err)
		}
	}
	if len(impressions) > 0 {
		if err := upsertImpressionDaily(ctx, tx, impressions); err != nil {
			return fmt.Errorf("дневной агрегат показов: %w", err)
		}
	}
	if len(articleReads) > 0 {
		if err := upsertArticleReadDaily(ctx, tx, articleReads); err != nil {
			return fmt.Errorf("дневной агрегат дочитываний: %w", err)
		}
	}
	// Воронка — по ВСЕМ действиям без разбора, включая те, у которых своего
	// агрегата нет (contacts_click, favorite_*, cart_*). Раньше их считали
	// COUNT'ом по сырью, из-за чего воронка требовала долгого хранения events.
	if err := upsertActionDaily(ctx, tx, aggregatable); err != nil {
		return fmt.Errorf("дневной агрегат действий: %w", err)
	}
	// Разрезы (город, платформа, способ связи, канал шеринга) — тоже по всем
	// событиям: у какого их нет, тот просто не даёт строк.
	if err := upsertBreakdownDaily(ctx, tx, aggregatable); err != nil {
		return fmt.Errorf("дневной агрегат разрезов: %w", err)
	}

	if err := tx.Commit(ctx); err != nil {
		return fmt.Errorf("commit: %w", err)
	}
	return nil
}

const insertEventsSQL = `
INSERT INTO events
    (entity_type, entity_id, device_id, user_id, occurred_at,
     action, source, attributes, event_id, counted, weight, engagement, is_test)
SELECT * FROM unnest(
    $1::text[], $2::bigint[], $3::uuid[], $4::bigint[],
    $5::timestamptz[], $6::text[], $7::text[], $8::jsonb[],
    $9::uuid[], $10::boolean[], $11::real[], $12::real[], $13::boolean[]
)
ON CONFLICT (event_id, occurred_at) WHERE event_id IS NOT NULL DO NOTHING
RETURNING event_id`

// persistEvents пишет сырьё и возвращает события, которые реально вставились.
//
// Дубли (повторно присланная клиентом пачка — тот же event_id) молча
// отбрасываются, и агрегат считается ТОЛЬКО по вставленным строкам:
// ON CONFLICT DO NOTHING без этого фильтра не спасал бы, счётчик всё равно рос
// бы на каждом ретрае.
//
// Цель конфликта — пара (event_id, occurred_at), а не один event_id: с
// миграции 011 таблица партиционирована по occurred_at, а уникальность на
// партиционированной таблице обязана включать ключ партиционирования. На
// ретраи это не влияет (occurred_at берётся из времени, которое клиент держит
// в памяти и не меняет), но «тот же id с другим временем» больше не
// отсекается — внутри одной пачки это по-прежнему ловит dedupeByEventID.
//
// Один INSERT через unnest, а не построчно: пачка из сотни событий — это один
// раунд-трип вместо ста, а RETURNING нужен целиком, чтобы понять, что из
// присланного оказалось дублем.
func persistEvents(ctx context.Context, tx pgx.Tx, evs []events.Event) ([]events.Event, error) {
	evs = dedupeByEventID(evs)

	n := len(evs)
	entityTypes := make([]string, n)
	entityIDs := make([]int64, n)
	deviceIDs := make([]pgtype.UUID, n)
	userIDs := make([]*int64, n)
	occurredAt := make([]time.Time, n)
	actions := make([]string, n)
	sources := make([]*string, n)
	attributes := make([]*string, n)
	eventIDs := make([]pgtype.UUID, n)
	counted := make([]bool, n)
	weights := make([]float32, n)
	engagements := make([]float32, n)
	isTest := make([]bool, n)

	for i, e := range evs {
		entityTypes[i] = e.EntityType
		entityIDs[i] = e.EntityID
		deviceIDs[i] = e.DeviceID
		userIDs[i] = e.UserID
		occurredAt[i] = e.OccurredAt
		actions[i] = e.Action
		sources[i] = e.Source
		attributes[i] = e.AttributesRaw
		eventIDs[i] = e.EventID
		counted[i] = e.Counted
		weights[i] = float32(e.Weight)
		engagements[i] = float32(e.Engagement)
		isTest[i] = e.IsTest
	}

	rows, err := tx.Query(ctx, insertEventsSQL,
		entityTypes, entityIDs, deviceIDs, userIDs, occurredAt, actions,
		sources, attributes, eventIDs, counted, weights, engagements, isTest,
	)
	if err != nil {
		return nil, err
	}

	inserted := make(map[[16]byte]bool, n)
	for rows.Next() {
		var id pgtype.UUID
		if err := rows.Scan(&id); err != nil {
			rows.Close()
			return nil, err
		}
		if id.Valid {
			inserted[id.Bytes] = true
		}
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}

	// События без event_id (весь поток product/company view) дедупликация не
	// касается — они вставляются всегда, и сопоставлять их с RETURNING не с чем.
	stored := make([]events.Event, 0, n)
	for _, e := range evs {
		if !e.EventID.Valid || inserted[e.EventID.Bytes] {
			stored = append(stored, e)
		}
	}
	return stored, nil
}

// dedupeByEventID оставляет по одному событию на event_id внутри пачки.
//
// Нужно потому, что от дубля в ОДНОМ statement'е ON CONFLICT DO NOTHING спасает
// только таблицу: вторая строка не вставляется, RETURNING отдаёт event_id один
// раз, но проверка «мой id есть среди вставленных» — проверка на членство в
// множестве, и её проходят оба экземпляра. В сырье дубль не попадал, а дневной
// агрегат считался по нему второй раз: витринный счётчик, impressions и
// weighted_views росли на ретрае ровно так, как event_id и должен был запретить.
//
// События без event_id (весь поток product/company view) не схлопываются: у них
// нет ключа, по которому два просмотра одного товара можно было бы объявить
// одним, и они действительно два.
func dedupeByEventID(evs []events.Event) []events.Event {
	seen := make(map[[16]byte]bool, len(evs))
	out := evs[:0:0]
	for _, e := range evs {
		if e.EventID.Valid {
			if seen[e.EventID.Bytes] {
				continue
			}
			seen[e.EventID.Bytes] = true
		}
		out = append(out, e)
	}
	return out
}

// dayExpr — «день события» для всех дневных агрегатов ниже. Считается на
// стороне PostgreSQL, а не в Go: пояс с летним временем правильно знает только
// БД. Пояс — не UTC (миграция 013); почему именно так, см. internal/aggday.
var dayExpr = aggday.Expr("t")

var upsertDailySQL = fmt.Sprintf(`
INSERT INTO view_daily (entity_type, entity_id, day, views)
SELECT t.entity_type, t.entity_id, %[1]s, count(*)
FROM unnest($1::text[], $2::bigint[], $3::timestamptz[])
     AS t(entity_type, entity_id, occurred_at)
GROUP BY t.entity_type, t.entity_id, %[1]s
ON CONFLICT (entity_type, entity_id, day)
DO UPDATE SET views = view_daily.views + EXCLUDED.views`, dayExpr)

// upsertDaily — дневной агрегат обычных просмотров.
//
// GROUP BY в самом запросе, а не по строке на событие: DO UPDATE не умеет
// дважды задеть одну строку в одном statement'е, а в пачке из сотни просмотров
// одного товара за день это ровно то, что произошло бы. Заодно это один
// раунд-трип вместо ста.
func upsertDaily(ctx context.Context, tx pgx.Tx, evs []events.Event) error {
	n := len(evs)
	entityTypes := make([]string, n)
	entityIDs := make([]int64, n)
	occurredAt := make([]time.Time, n)
	for i, e := range evs {
		entityTypes[i] = e.EntityType
		entityIDs[i] = e.EntityID
		occurredAt[i] = e.OccurredAt
	}
	_, err := tx.Exec(ctx, upsertDailySQL, entityTypes, entityIDs, occurredAt)
	return err
}

// Колонки кривой удержания подставляются из internal/progress, а не
// перечисляются здесь: их двенадцать, те же самые читаются в отчётах и
// пересобираются досчётом, и три списка руками разъехались бы на первой правке
// — причём молча, потому что типы у всех корзин одинаковые.
var upsertVideoDailySQL = buildUpsertVideoDailySQL()

func buildUpsertVideoDailySQL() string {
	placeholders, next := progress.Placeholders(8, "            ")
	return fmt.Sprintf(`
INSERT INTO view_daily
    (entity_type, entity_id, day, impressions, views,
     weighted_views, watch_time_ms, completions,
     %[2]s,
     loops_sum, sound_on_count)
SELECT t.entity_type, t.entity_id, %[1]s,
       count(*), sum(t.views), sum(t.weighted_views),
       sum(t.watch_time_ms), sum(t.completions),
       %[3]s,
       sum(t.loops_sum), sum(t.sound_on_count)
FROM unnest($1::text[], $2::bigint[], $3::timestamptz[], $4::bigint[],
            $5::double precision[], $6::bigint[], $7::bigint[],
            %[6]s,
            $%[7]d::bigint[], $%[8]d::bigint[])
     AS t(entity_type, entity_id, occurred_at, views, weighted_views,
          watch_time_ms, completions,
          %[4]s,
          loops_sum, sound_on_count)
GROUP BY t.entity_type, t.entity_id, %[1]s
ON CONFLICT (entity_type, entity_id, day)
DO UPDATE SET
    impressions    = view_daily.impressions + EXCLUDED.impressions,
    views          = view_daily.views + EXCLUDED.views,
    weighted_views = view_daily.weighted_views + EXCLUDED.weighted_views,
    watch_time_ms  = view_daily.watch_time_ms + EXCLUDED.watch_time_ms,
    completions    = view_daily.completions + EXCLUDED.completions,
    %[5]s,
    loops_sum      = view_daily.loops_sum + EXCLUDED.loops_sum,
    sound_on_count = view_daily.sound_on_count + EXCLUDED.sound_on_count`,
		dayExpr,
		progress.List("     ", "%s"),
		progress.List("       ", "sum(t.%s)"),
		progress.List("          ", "%s"),
		progress.List("    ", "%[1]s = view_daily.%[1]s + EXCLUDED.%[1]s"),
		placeholders, next, next+1)
}

// upsertVideoDaily — дневной агрегат видео-просмотров: показы, витрина, ранжирование.
//
// impressions растёт на КАЖДОЙ сохранённой сессии — это факт начала
// воспроизведения. Удержание считается как views/impressions, и без знаменателя
// его не посчитать; отсюда инвариант impressions >= views.
//
// Остальное — только по Counted: views (витрина в приложении) на 1,
// weighted_views (двигает ленту) на weight × engagement, плюс watch time и
// досмотры. Не-зачтённые остаются в сырье ради watch time автора и разбора
// накрутки, но в эти счётчики не идут.
//
// Произведение, а не один множитель: weight — доверие к зрителю (аккаунт против
// голого устройства), engagement — доля досмотра. Ролик, который открывают и
// бросают на четвёртой секунде, не должен двигать ленту наравне с досмотренным,
// даже если зрители у обоих одинаково настоящие.
func upsertVideoDaily(ctx context.Context, tx pgx.Tx, evs []events.Event) error {
	n := len(evs)
	entityTypes := make([]string, n)
	entityIDs := make([]int64, n)
	occurredAt := make([]time.Time, n)
	views := make([]int64, n)
	weighted := make([]float64, n)
	watchTime := make([]int64, n)
	completions := make([]int64, n)
	reached := newBucketColumns(n)
	loops := make([]int64, n)
	soundOn := make([]int64, n)

	for i, e := range evs {
		entityTypes[i] = e.EntityType
		entityIDs[i] = e.EntityID
		occurredAt[i] = e.OccurredAt
		c := countersFor(e)
		views[i] = c.views
		weighted[i] = c.weighted
		watchTime[i] = c.watchTime
		completions[i] = c.completions
		loops[i] = c.loops
		soundOn[i] = c.soundOn
		for b, v := range c.reached {
			reached[b][i] = v
		}
	}

	args := []any{entityTypes, entityIDs, occurredAt, views, weighted, watchTime, completions}
	args = appendBuckets(args, reached)
	args = append(args, loops, soundOn)

	_, err := tx.Exec(ctx, upsertVideoDailySQL, args...)
	return err
}

// newBucketColumns — по колонке на корзину кривой, каждая длиной в пачку.
// Отдельной функцией, потому что оба upsert'а собирают их одинаково, а число
// корзин задано в internal/progress и меняется там.
func newBucketColumns(n int) [progress.Count][]int64 {
	var out [progress.Count][]int64
	for i := range out {
		out[i] = make([]int64, n)
	}
	return out
}

// appendBuckets — корзины в список аргументов, в порядке progress.Columns.
func appendBuckets(args []any, buckets [progress.Count][]int64) []any {
	for _, column := range buckets {
		args = append(args, column)
	}
	return args
}

var upsertImpressionDailySQL = fmt.Sprintf(`
INSERT INTO view_daily
    (entity_type, entity_id, day, card_impressions, card_visible_ms)
SELECT t.entity_type, t.entity_id, %[1]s,
       sum(t.card_impressions), sum(t.card_visible_ms)
FROM unnest($1::text[], $2::bigint[], $3::timestamptz[], $4::bigint[], $5::bigint[])
     AS t(entity_type, entity_id, occurred_at, card_impressions, card_visible_ms)
GROUP BY t.entity_type, t.entity_id, %[1]s
ON CONFLICT (entity_type, entity_id, day)
DO UPDATE SET
    card_impressions = view_daily.card_impressions + EXCLUDED.card_impressions,
    card_visible_ms  = view_daily.card_visible_ms + EXCLUDED.card_visible_ms`, dayExpr)

// upsertImpressionDaily — дневной агрегат показов карточек.
//
// sum(count), а НЕ count(*) строк: строка события это (объект, пачка), а не
// отдельное появление на экране. Клиент копит показы локально и присылает по
// одной строке на объект со счётчиком внутри — зритель, пролиставший ленту
// туда-обратно, даёт count=3 в одной строке, и агрегат обязан вырасти на три.
//
// В отдельные колонки, а не в impressions из миграции 005: тот принадлежит
// видео и значит «ролик начал играть». Карточка ролика могла провисеть на
// экране, а плеер не стартовать — это разные величины, и слитые в одну они
// перестали бы отвечать на вопрос, почему показанный ролик не смотрят.
//
// Counted здесь не смотрим: у показа антинакрутки нет. Показ — знаменатель
// (CTR = views/card_impressions), и накрутивший его портит собственную метрику.
func upsertImpressionDaily(ctx context.Context, tx pgx.Tx, evs []events.Event) error {
	n := len(evs)
	entityTypes := make([]string, n)
	entityIDs := make([]int64, n)
	occurredAt := make([]time.Time, n)
	counts := make([]int64, n)
	visibleMs := make([]int64, n)

	for i, e := range evs {
		entityTypes[i] = e.EntityType
		entityIDs[i] = e.EntityID
		occurredAt[i] = e.OccurredAt
		counts[i] = impressionCount(e)
		visibleMs[i] = max(0, events.AttrInt(e.Attributes, "visible_ms"))
	}

	_, err := tx.Exec(ctx, upsertImpressionDailySQL,
		entityTypes, entityIDs, occurredAt, counts, visibleMs)
	return err
}

// impressionCount — сколько появлений на экране свёрнуто в это событие.
//
// Отсутствующий или бессмысленный count это 1, а не 0: строка существует —
// значит объект на экране был хотя бы раз. Ноль означал бы «показа не было»,
// и тогда событию неоткуда было бы взяться.
func impressionCount(e events.Event) int64 {
	if c := events.AttrInt(e.Attributes, "count"); c > 0 {
		return c
	}
	return 1
}

var upsertActionDailySQL = fmt.Sprintf(`
INSERT INTO action_daily (entity_type, entity_id, day, action, source,
                          count, counted, watch_time_ms, engagement_sum,
                          position_sum, position_count)
SELECT t.entity_type, t.entity_id, %[1]s, t.action, t.source,
       sum(t.count), sum(t.counted), sum(t.watch_time_ms), sum(t.engagement_sum),
       sum(t.position_sum), sum(t.position_count)
FROM unnest($1::text[], $2::bigint[], $3::timestamptz[], $4::text[], $5::text[],
            $6::bigint[], $7::bigint[], $8::bigint[], $9::double precision[],
            $10::bigint[], $11::bigint[])
     AS t(entity_type, entity_id, occurred_at, action, source,
          count, counted, watch_time_ms, engagement_sum,
          position_sum, position_count)
GROUP BY t.entity_type, t.entity_id, %[1]s, t.action, t.source
ON CONFLICT (entity_type, entity_id, day, action, source)
DO UPDATE SET
    count          = action_daily.count + EXCLUDED.count,
    counted        = action_daily.counted + EXCLUDED.counted,
    watch_time_ms  = action_daily.watch_time_ms + EXCLUDED.watch_time_ms,
    engagement_sum = action_daily.engagement_sum + EXCLUDED.engagement_sum,
    position_sum   = action_daily.position_sum + EXCLUDED.position_sum,
    position_count = action_daily.position_count + EXCLUDED.position_count`, dayExpr)

// upsertActionDaily — воронка: сколько раз что произошло с объектом и откуда.
//
// Пишется по ВСЕМ сохранённым событиям, а не по избранным action'ам: смысл
// таблицы в том, чтобы «показ → открытие → клик по контактам» считался по
// одним правилам на всех этажах. Раньше нижние этажи существовали только в
// сырье, и воронка тем самым диктовала срок хранения events — при том что
// отдельные события ей не нужны, нужны счётчики.
//
// Counted не смотрится намеренно. Здесь считаются ФАКТЫ (сколько раз событие
// произошло), а витринные и взвешенные числа живут в view_daily; смешав
// правила, мы получили бы воронку, у которой верхний этаж считает показы, а
// нижний — вердикты антинакрутки.
func upsertActionDaily(ctx context.Context, tx pgx.Tx, evs []events.Event) error {
	n := len(evs)
	entityTypes := make([]string, n)
	entityIDs := make([]int64, n)
	occurredAt := make([]time.Time, n)
	actions := make([]string, n)
	sources := make([]string, n)
	counts := make([]int64, n)
	counted := make([]int64, n)
	watchTime := make([]int64, n)
	engagement := make([]float64, n)
	positionSum := make([]int64, n)
	positionCount := make([]int64, n)

	for i, e := range evs {
		entityTypes[i] = e.EntityType
		entityIDs[i] = e.EntityID
		occurredAt[i] = e.OccurredAt
		actions[i] = e.Action
		// Пустая строка, а не NULL: source входит в первичный ключ, а NULL не
		// равен сам себе — события без source дали бы строку на каждое.
		if e.Source != nil {
			sources[i] = *e.Source
		}
		counts[i] = actionCount(e)
		q := qualityFor(e)
		counted[i] = q.counted
		watchTime[i] = q.watchTime
		engagement[i] = q.engagement
		if pos := events.AttrInt(e.Attributes, "position"); pos > 0 {
			positionSum[i] = pos
			positionCount[i] = 1
		}
	}

	_, err := tx.Exec(ctx, upsertActionDailySQL,
		entityTypes, entityIDs, occurredAt, actions, sources,
		counts, counted, watchTime, engagement, positionSum, positionCount)
	return err
}

// Позиция в выдаче: см. миграцию 016. Два замечания к коду выше.
//
// Ноль и отрицательное значение означают «позиции нет»: продюсер нумерует с
// единицы именно для того, чтобы отсутствие поля (AttrInt даёт 0) не
// притворилось первым местом. Событие без позиции не портит среднюю — оно не
// попадает и в знаменатель.
//
// position_count растёт на СОБЫТИЕ, а не на факт (в отличие от count). У показа
// одна строка несёт свёрнутые появления объекта, но позицию — ровно одну, и
// умножить её на count значило бы утверждать, что все три появления были на
// одном месте. Следствие, о котором надо помнить на чтении: у impression
// position_count меньше count, и это не потеря данных.

var upsertBreakdownDailySQL = fmt.Sprintf(`
INSERT INTO breakdown_daily (entity_type, entity_id, day, action,
                             dimension, value, count)
SELECT t.entity_type, t.entity_id, %[1]s, t.action, t.dimension, t.value,
       sum(t.count)
FROM unnest($1::text[], $2::bigint[], $3::timestamptz[], $4::text[],
            $5::text[], $6::text[], $7::bigint[])
     AS t(entity_type, entity_id, occurred_at, action, dimension, value, count)
GROUP BY t.entity_type, t.entity_id, %[1]s, t.action, t.dimension, t.value
ON CONFLICT (entity_type, entity_id, day, action, dimension, value)
DO UPDATE SET count = breakdown_daily.count + EXCLUDED.count`, dayExpr)

// breakdownDimensions — ЗАКРЫТЫЙ список измерений и ключей attributes, из
// которых они берутся (миграция 018).
//
// Закрыт здесь, а не только у продюсера: breakdown_daily хранится вечно, и
// новое измерение не должно заводиться в ней молча, одной правкой на той
// стороне. Ключа нет в списке — значение просто не попадает в агрегат, оставаясь
// в сырье.
//
// Версии приложения здесь нет намеренно, хотя она приезжает рядом с платформой:
// её мощность ничем не ограничена, а вопрос «как ведёт себя сборка 1.14» —
// отладочный, то есть решается по сырью, пока оно живо.
//
// contact_action добавлен позже остальных (см. reports.Dimensions): значение
// закрыто в продюсере с самого начала, но измерением не было, и без него
// «раскрыли номер, но не позвонили» — самый частый вопрос к блоку контактов —
// оставался без ответа. Складывать его с contact_method нельзя: одно нажатие
// попадает в оба разреза. Заполняется вперёд, за прошлые дни строк не будет —
// таблица дневная и задним числом не пересчитывается.
// contact — id строки контакта (mydb.company_contacts.id), а не его подпись.
// Подпись пишет владелец профиля свободным текстом, и в ключе вечной таблицы
// она давала бы строку на каждое написание: «Ватсап», «whatsapp», «WhatsApp »
// — три позиции одного контакта, а переименование раздваивало бы историю. По id
// разрез собирается сам, а читающая сторона подставляет подпись, какая есть
// сегодня. Значение приезжает числом — AttrStr принимает json.Number, как у
// city_id.
//
// Само измерение не отменяет contact_method: тот отвечает «звонят или пишут» и
// не рассыпается на десять строк у компании с десятью контактами. Складывать их
// между собой нельзя — одно нажатие попадает в оба.
var breakdownDimensions = [...]struct{ dimension, attr string }{
	{"city", "city_id"},
	{"platform", "platform"},
	{"contact", "contact_id"},
	{"contact_method", "contact_method"},
	{"contact_action", "contact_action"},
	{"share_channel", "share_channel"},
}

// upsertBreakdownDaily — дневные разрезы: город, платформа, способ связи,
// канал шеринга.
//
// Одна строка события даёт СТОЛЬКО строк, сколько у него измерений, — и это
// главное свойство таблицы: измерения складываются, а не перемножаются.
// Событие с городом и платформой даёт две строки, а не одну комбинацию, которая
// при третьем измерении стала бы восьмой частью декартова произведения. Цена —
// пересечений («показы из Москвы на iOS») здесь нет и не будет, за ними надо
// идти в сырьё.
//
// count считает ФАКТЫ, как в action_daily: у показа это свёрнутые появления.
// Иначе сумма по значениям измерения не сходилась бы с воронкой, и сверить два
// числа было бы нечем.
//
// Пустая пачка (ни у одного события нет ни одного измерения) — штатное
// состояние, а не ошибка: старые сборки не шлют ни города, ни платформы.
func upsertBreakdownDaily(ctx context.Context, tx pgx.Tx, evs []events.Event) error {
	var (
		entityTypes []string
		entityIDs   []int64
		occurredAt  []time.Time
		actions     []string
		dimensions  []string
		values      []string
		counts      []int64
	)

	for _, e := range evs {
		facts := actionCount(e)
		for _, d := range breakdownDimensions {
			value := events.AttrStr(e.Attributes, d.attr)
			if d.dimension == "city" {
				value = cityValue(value)
			}
			if value == "" {
				continue
			}
			entityTypes = append(entityTypes, e.EntityType)
			entityIDs = append(entityIDs, e.EntityID)
			occurredAt = append(occurredAt, e.OccurredAt)
			actions = append(actions, e.Action)
			dimensions = append(dimensions, d.dimension)
			values = append(values, value)
			counts = append(counts, facts)
		}
	}

	if len(values) == 0 {
		return nil
	}

	_, err := tx.Exec(ctx, upsertBreakdownDailySQL,
		entityTypes, entityIDs, occurredAt, actions, dimensions, values, counts)
	return err
}

// cityValue — id города как значение измерения: только целое положительное.
//
// Роль закрытого списка для города играет справочник городов в mydb, которого
// здесь нет. Проверить принадлежность ему нечем, но можно потребовать форму:
// произвольная строка в ключе вечной таблицы — ровно та дыра, которую закрывает
// закрытый список источников, и «город» из букв ею бы и стал.
func cityValue(raw string) string {
	if raw == "" || len(raw) > 9 {
		return ""
	}
	for _, r := range raw {
		if r < '0' || r > '9' {
			return ""
		}
	}
	if raw == "0" || strings.HasPrefix(raw, "0") {
		// Ведущий ноль означал бы два написания одного города — две строки в
		// агрегате вместо одной.
		return ""
	}
	return raw
}

// quality — вклад события в «качество» своего источника.
type quality struct {
	counted    int64
	watchTime  int64
	engagement float64
}

// qualityFor — время и вовлечённость события для разреза по source.
//
// Только по Counted, как и одноимённые числа в view_daily: иначе сумма по всем
// source не сошлась бы с view_daily, и оба числа стали бы бесполезны — сверить
// их было бы нечем.
//
// watch_time одной колонкой на видео и статью: величина одна — сколько времени
// человек провёл с объектом, — а что именно там лежит (watched_ms досмотра или
// active_ms чтения), однозначно говорит action. Заводить две колонки, из
// которых у каждой строки заполнена ровно одна, значило бы описывать в схеме то,
// что уже описано в данных.
//
// У действий без качества (view, impression, contacts_click, корзина,
// избранное) остаются нули: ни времени, ни доли у них нет. counted при этом
// растёт — они засчитаны по определению, вердикта антинакрутки у них не бывает.
func qualityFor(e events.Event) quality {
	if !e.Counted {
		return quality{}
	}
	q := quality{counted: actionCount(e)}
	switch e.Action {
	case "video_view":
		q.watchTime = events.AttrInt(e.Attributes, "watched_ms")
		q.engagement = e.Engagement
	case "article_read":
		q.watchTime = events.AttrInt(e.Attributes, "active_ms")
		q.engagement = e.Engagement
	case "session_end":
		// Длительность сессии приложения (миграция 015) — та же величина
		// «сколько времени человек провёл с объектом», только объект здесь сам
		// app. Отдельной колонки не заводим по той же причине, по которой её
		// нет у статьи: что именно лежит в watch_time_ms, однозначно говорит
		// action.
		q.watchTime = events.AttrInt(e.Attributes, "duration_ms")
	}
	return q
}

// actionCount — сколько фактов несёт одно событие.
//
// Единица для всего, кроме показа: у impression строка это свёрнутые появления
// объекта за период накопления, и воронка обязана считать их все — иначе
// знаменатель CTR в action_daily разошёлся бы с view_daily.card_impressions.
func actionCount(e events.Event) int64 {
	if e.Action == "impression" {
		return impressionCount(e)
	}
	return 1
}

var upsertArticleReadDailySQL = buildUpsertArticleReadDailySQL()

func buildUpsertArticleReadDailySQL() string {
	placeholders, _ := progress.Placeholders(8, "            ")
	return fmt.Sprintf(`
INSERT INTO view_daily
    (entity_type, entity_id, day, reads, read_time_ms, read_depth_sum, completions,
     %[2]s)
SELECT t.entity_type, t.entity_id, %[1]s,
       sum(t.reads), sum(t.read_time_ms), sum(t.read_depth_sum), sum(t.completions),
       %[3]s
FROM unnest($1::text[], $2::bigint[], $3::timestamptz[], $4::bigint[],
            $5::bigint[], $6::double precision[], $7::bigint[],
            %[6]s)
     AS t(entity_type, entity_id, occurred_at, reads, read_time_ms,
          read_depth_sum, completions,
          %[4]s)
GROUP BY t.entity_type, t.entity_id, %[1]s
ON CONFLICT (entity_type, entity_id, day)
DO UPDATE SET
    reads          = view_daily.reads + EXCLUDED.reads,
    read_time_ms   = view_daily.read_time_ms + EXCLUDED.read_time_ms,
    read_depth_sum = view_daily.read_depth_sum + EXCLUDED.read_depth_sum,
    completions    = view_daily.completions + EXCLUDED.completions,
    %[5]s`,
		dayExpr,
		progress.List("     ", "%s"),
		progress.List("       ", "sum(t.%s)"),
		progress.List("          ", "%s"),
		progress.List("    ", "%[1]s = view_daily.%[1]s + EXCLUDED.%[1]s"),
		placeholders)
}

// upsertArticleReadDaily — дневной агрегат дочитываний статьи.
//
// Всё считается только по Counted: сессия, не прошедшая проверку скорости в
// api-server (скролл до конца за десять секунд), остаётся в сырье ради кривой
// удержания по блокам, но среднюю глубину и время чтения не двигает — иначе
// одно протаскивание пальцем занижало бы обе метрики для всех.
//
// read_depth_sum — сумма долей прочитанного, средняя глубина считается на
// чтении как read_depth_sum/reads. Хранить сумму, а не среднее: среднее
// нельзя доливать инкрементально, а AVG по сырью на каждом отчёте — та же
// работа, которой избегали для watch_time_ms.
//
// completions переиспользуется от видео: «дошёл до конца» в обоих случаях, а
// строки не пересекаются — entity_type разный.
func upsertArticleReadDaily(ctx context.Context, tx pgx.Tx, evs []events.Event) error {
	n := len(evs)
	entityTypes := make([]string, n)
	entityIDs := make([]int64, n)
	occurredAt := make([]time.Time, n)
	reads := make([]int64, n)
	readTime := make([]int64, n)
	depth := make([]float64, n)
	completions := make([]int64, n)
	reached := newBucketColumns(n)

	for i, e := range evs {
		entityTypes[i] = e.EntityType
		entityIDs[i] = e.EntityID
		occurredAt[i] = e.OccurredAt
		c := readCountersFor(e)
		reads[i] = c.reads
		readTime[i] = c.readTime
		depth[i] = c.depth
		completions[i] = c.completions
		for b, v := range c.reached {
			reached[b][i] = v
		}
	}

	args := []any{entityTypes, entityIDs, occurredAt, reads, readTime, depth, completions}
	args = appendBuckets(args, reached)

	_, err := tx.Exec(ctx, upsertArticleReadDailySQL, args...)
	return err
}

// readCounters — вклад одной сессии чтения в дневной агрегат.
type readCounters struct {
	reads       int64
	readTime    int64
	depth       float64
	completions int64
	reached     [progress.Count]int64
}

// readCountersFor — вклад сессии чтения. Не-зачтённая даёт нули везде: она
// остаётся в сырье (кривая удержания по блокам), но среднюю глубину и время
// чтения не двигает.
func readCountersFor(e events.Event) readCounters {
	if !e.Counted {
		return readCounters{}
	}
	c := readCounters{
		reads:    1,
		readTime: events.AttrInt(e.Attributes, "active_ms"),
		// Доля прочитанного текста, посчитанная api-server по карте длины
		// статьи. Здесь она только суммируется: пересчитать её нечем и не надо
		// — статью могли отредактировать после чтения.
		depth: e.Engagement,
		// Та же кривая, что у видео, и в тех же колонках: величина одна — доля
		// объекта, до которой дошли, — а строки не пересекаются, потому что
		// entity_type разный. Чем эта доля считается у статьи и у видео, знает
		// internal/progress, и знает в одном месте: досчёт по истории обязан
		// повторить воркер точь-в-точь.
		reached: progress.Buckets(progress.Of(e)),
	}
	if events.AttrBool(e.Attributes, "completed") {
		c.completions = 1
	}
	return c
}

// counters — вклад одной сессии в дневной агрегат. impressions здесь нет: он
// растёт на каждой сохранённой строке и считается в SQL как count(*).
type counters struct {
	views       int64
	weighted    float64
	watchTime   int64
	completions int64
	reached     [progress.Count]int64
	loops       int64
	soundOn     int64
}

// countersFor — вклад события. Не-зачтённое даёт нули везде: оно остаётся в
// сырье (watch time автора, разбор накрутки), но витрину и ленту не двигает.
func countersFor(e events.Event) counters {
	if !e.Counted {
		return counters{}
	}
	c := counters{
		views:     1,
		weighted:  e.Weight * e.Engagement,
		watchTime: events.AttrInt(e.Attributes, "watched_ms"),
		// Кривая удержания строится по ПОЗИЦИИ НА ТАЙМЛАЙНЕ, а не по
		// watched_ms: перемотка вперёд и перезапуски раздувают второе, но
		// «докуда дошёл зритель» описывает только первое. Оба поля приезжают в
		// событии с самого начала (см. models/video_views.py) — миграция 017
		// просто перестала терять их при сворачивании в день, а 027 разложила
		// на десятые доли.
		reached: progress.Buckets(progress.Of(e)),
		// Перезапуски и звук — «как смотрят», миграция 021. loops складывается
		// (перезапуск это факт, а не признак), sound_on считает СЕССИИ: доля со
		// звуком осмысленна только от числа просмотров.
		loops:   max(0, events.AttrInt(e.Attributes, "loops")),
		soundOn: boolCount(events.AttrBool(e.Attributes, "sound_on")),
	}
	if events.AttrBool(e.Attributes, "completed") {
		c.completions = 1
	}
	return c
}

// boolCount — флаг события как слагаемое дневного счётчика.
//
// Отдельной функцией, а не тернарником по месту, потому что смысл у нуля тут
// двойной: sound_on поле необязательное, и «звука не было» неотличимо от «поле
// не прислали». Оговорка живёт в миграции 021 — здесь важно, что обе ситуации
// обязаны давать один и тот же ноль, а не подразумеваемую единицу.
func boolCount(v bool) int64 {
	if v {
		return 1
	}
	return 0
}
