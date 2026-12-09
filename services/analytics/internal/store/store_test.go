package store

import (
	"encoding/json"
	"strings"
	"testing"

	"github.com/buildshop/analytics/internal/aggday"
	"github.com/buildshop/analytics/internal/events"
	"github.com/buildshop/analytics/internal/progress"
)

func attrs(raw string) map[string]any {
	var m map[string]any
	dec := json.NewDecoder(strings.NewReader(raw))
	dec.UseNumber()
	_ = dec.Decode(&m)
	return m
}

func videoEvent(id string, entityID int64) events.Event {
	ev := events.Event{EntityType: "video_post", EntityID: entityID, Action: "video_view", Counted: true}
	if id != "" {
		if err := ev.EventID.Scan(id); err != nil {
			panic(err)
		}
	}
	return ev
}

// Ретрай пачки, в которой одна и та же сессия приехала дважды: в events её
// второй экземпляр не попадёт и так (ON CONFLICT), но дневной агрегат считался
// бы по нему повторно — RETURNING отдаёт event_id один раз, а проверка на
// членство в множестве пропускает оба экземпляра.
func TestDedupeByEventIDCollapsesDuplicatesInBatch(t *testing.T) {
	const dup = "33333333-3333-3333-3333-333333333333"
	out := dedupeByEventID([]events.Event{
		videoEvent(dup, 1),
		videoEvent("44444444-4444-4444-4444-444444444444", 2),
		videoEvent(dup, 1),
	})

	if len(out) != 2 {
		t.Fatalf("ожидалось два события, получено %d", len(out))
	}
	if out[0].EntityID != 1 || out[1].EntityID != 2 {
		t.Fatalf("схлопнут не тот экземпляр: %d, %d", out[0].EntityID, out[1].EntityID)
	}
}

// События без event_id не схлопываются: два просмотра одного товара — это
// действительно два просмотра, объявить их одним нечем.
func TestDedupeByEventIDKeepsEventsWithoutKey(t *testing.T) {
	out := dedupeByEventID([]events.Event{
		videoEvent("", 1), videoEvent("", 1), videoEvent("", 1),
	})
	if len(out) != 3 {
		t.Fatalf("ожидалось три события, получено %d", len(out))
	}
}

// Свёрнутый показ: строка события это (объект, пачка), а не одно появление на
// экране. Зритель, пролиставший ленту туда-обратно, приезжает одной строкой с
// count=3, и агрегат обязан вырасти на три, а не на единицу.
func TestImpressionCountUsesRolledUpCounter(t *testing.T) {
	got := impressionCount(events.Event{
		Action:     "impression",
		Attributes: attrs(`{"count": 3, "visible_ms": 4400}`),
	})
	if got != 3 {
		t.Fatalf("count = %d, ожидалось 3", got)
	}
}

// Отсутствующий, нулевой или отрицательный count — это одно появление, а не
// ноль: строка существует, значит объект на экране был. Ноль означал бы, что
// событию неоткуда было взяться.
func TestImpressionCountFallsBackToOne(t *testing.T) {
	for _, raw := range []string{``, `{}`, `{"count": 0}`, `{"count": -5}`, `{"count": "3"}`} {
		if got := impressionCount(events.Event{
			Action: "impression", Attributes: attrs(raw),
		}); got != 1 {
			t.Fatalf("attributes=%q: count = %d, ожидалась 1", raw, got)
		}
	}
}

// Воронка считает свёрнутые появления, а не строки: иначе её знаменатель
// разошёлся бы с view_daily.card_impressions, посчитанным по sum(count).
func TestActionCountFollowsImpressionRollup(t *testing.T) {
	got := actionCount(events.Event{
		Action:     "impression",
		Attributes: attrs(`{"count": 4}`),
	})
	if got != 4 {
		t.Fatalf("count = %d, ожидалось 4", got)
	}
}

// Остальные действия — один факт на событие, включая незачтённые: воронка
// считает, сколько раз что произошло, а не вердикты антинакрутки. Иначе
// «показ → досмотр» считался бы по разным правилам на разных этажах.
func TestActionCountIsOnePerEventRegardlessOfVerdict(t *testing.T) {
	for _, e := range []events.Event{
		{Action: "view"},
		{Action: "contacts_click"},
		{Action: "video_view", Counted: false},
		{Action: "article_read", Counted: false},
	} {
		if got := actionCount(e); got != 1 {
			t.Fatalf("action=%s: count = %d, ожидалась 1", e.Action, got)
		}
	}
}

// Качество в разрезе по source считается ТОЛЬКО по засчитанным — как и
// одноимённые числа в view_daily. Иначе сумма по всем source не сошлась бы с
// view_daily, и сверить два числа было бы нечем.
func TestQualityForVideoAndArticle(t *testing.T) {
	video := qualityFor(events.Event{
		Action: "video_view", Counted: true, Engagement: 0.5,
		Attributes: attrs(`{"watched_ms": 24500}`),
	})
	if video.counted != 1 || video.watchTime != 24500 || video.engagement != 0.5 {
		t.Fatalf("видео: %+v", video)
	}

	// У статьи в ту же колонку идёт active_ms: величина одна — время с
	// объектом, — а что именно там лежит, говорит action.
	article := qualityFor(events.Event{
		Action: "article_read", Counted: true, Engagement: 0.82,
		Attributes: attrs(`{"active_ms": 96000}`),
	})
	if article.counted != 1 || article.watchTime != 96000 || article.engagement != 0.82 {
		t.Fatalf("статья: %+v", article)
	}
}

// У действий без качества нули по времени и вовлечённости, но counted растёт:
// вердикта антинакрутки у них не бывает, они засчитаны по определению.
func TestQualityForPlainActions(t *testing.T) {
	q := qualityFor(events.Event{Action: "contacts_click", Counted: true})
	if q.counted != 1 || q.watchTime != 0 || q.engagement != 0 {
		t.Fatalf("%+v", q)
	}

	// Показ вносит свёрнутое число появлений — как и в count, иначе доля
	// отказов (count - counted) была бы отрицательной.
	imp := qualityFor(events.Event{
		Action: "impression", Counted: true, Attributes: attrs(`{"count": 4}`),
	})
	if imp.counted != 4 {
		t.Fatalf("показ: counted = %d, ожидалось 4", imp.counted)
	}
}

// Незачтённое даёт нули везде, но в count всё равно попадает — из разности
// count - counted и получается доля отказов по каждому источнику.
func TestQualityForNotCountedIsZero(t *testing.T) {
	q := qualityFor(events.Event{
		Action: "video_view", Counted: false, Engagement: 1,
		Attributes: attrs(`{"watched_ms": 24500}`),
	})
	if q != (quality{}) {
		t.Fatalf("ожидались нули, получено %+v", q)
	}
}

// Сессия чтения: глубина приезжает готовой в Engagement (её считает api-server
// по карте длины статьи), время чтения — из attributes.
func TestReadCountersForCountedSession(t *testing.T) {
	c := readCountersFor(events.Event{
		EntityType: "article",
		Action:     "article_read",
		Counted:    true,
		Engagement: 0.93,
		Attributes: attrs(`{"active_ms": 96000, "completed": true}`),
	})

	if c.reads != 1 || c.completions != 1 {
		t.Fatalf("сессия и дочитывание: %+v", c)
	}
	if c.readTime != 96000 {
		t.Fatalf("read_time = %d", c.readTime)
	}
	if c.depth != 0.93 {
		t.Fatalf("depth = %v, ожидалось 0.93", c.depth)
	}
}

// Не прошедшая проверку правдоподобия (скролл до конца за десять секунд)
// остаётся в сырье ради кривой удержания, но среднюю глубину не занижает.
func TestReadCountersForNotCountedIsAllZeroes(t *testing.T) {
	c := readCountersFor(events.Event{
		EntityType: "article",
		Action:     "article_read",
		Counted:    false,
		Engagement: 1,
		Attributes: attrs(`{"active_ms": 8000, "completed": true}`),
	})

	if c != (readCounters{}) {
		t.Fatalf("ожидались нули, получено %+v", c)
	}
}

func TestCountersForCountedSession(t *testing.T) {
	c := countersFor(events.Event{
		Action:     "video_view",
		Counted:    true,
		Weight:     0.2,
		Engagement: 0.5,
		Attributes: attrs(`{"watched_ms": 24500, "completed": true}`),
	})

	if c.views != 1 {
		t.Fatalf("views = %d, ожидалась 1", c.views)
	}
	// В ленту идёт произведение доверия к зрителю и доли досмотра.
	if c.weighted != 0.1 {
		t.Fatalf("weighted = %v, ожидалось 0.1", c.weighted)
	}
	if c.watchTime != 24500 {
		t.Fatalf("watch_time = %d", c.watchTime)
	}
	if c.completions != 1 {
		t.Fatalf("completions = %d", c.completions)
	}
}

// Не-зачтённая сессия остаётся в сырье, но витрину и ленту не двигает: в
// дневном агрегате ей достаётся только impressions, а он считается count(*) в
// SQL и через counters не проходит.
func TestCountersForNotCountedIsAllZeroes(t *testing.T) {
	c := countersFor(events.Event{
		Action:     "video_view",
		Counted:    false,
		Weight:     1,
		Engagement: 1,
		Attributes: attrs(`{"watched_ms": 24500, "completed": true}`),
	})

	if c != (counters{}) {
		t.Fatalf("ожидались нули, получено %+v", c)
	}
}

// Сессия без attributes — штатный случай для не-видео событий и для продюсера,
// который их не шлёт: агрегат не должен падать и не должен ничего выдумывать.
func TestCountersForMissingAttributes(t *testing.T) {
	c := countersFor(events.Event{Action: "video_view", Counted: true, Weight: 1, Engagement: 1})

	if c.views != 1 || c.weighted != 1 {
		t.Fatalf("витрина и ранжирование: %+v", c)
	}
	if c.watchTime != 0 || c.completions != 0 {
		t.Fatalf("watch time и досмотры должны быть нулевыми: %+v", c)
	}
}

// Все дневные агрегаты обязаны резать сутки по одному и тому же местному
// поясу. Разъехавшись, они дали бы воронку, у которой верхний этаж считает
// один день, а нижний — другой; сравнивать такие числа между собой нельзя.
//
// Сторож на строку SQL, а не на результат запроса: расхождение появляется
// именно при правке текста запроса, и ловить его надо там же.
func TestEveryDailyAggregateCutsDaysInLocalTimeZone(t *testing.T) {
	queries := map[string]string{
		"view_daily (просмотры)":   upsertDailySQL,
		"view_daily (видео)":       upsertVideoDailySQL,
		"view_daily (показы)":      upsertImpressionDailySQL,
		"view_daily (дочитывания)": upsertArticleReadDailySQL,
		"action_daily":             upsertActionDailySQL,
		"breakdown_daily":          upsertBreakdownDailySQL,
	}
	for name, sql := range queries {
		if strings.Contains(sql, "occurred_at::date") {
			t.Errorf("%s: день считается в поясе сессии (UTC), а не в %s", name, aggday.TZ)
		}
		if !strings.Contains(sql, aggday.Expr("t")) {
			t.Errorf("%s: нет выражения дня в поясе %s", name, aggday.TZ)
		}
	}
}

// Звук выключен и звука не прислали обязаны давать ОДИН И ТОТ ЖЕ ноль.
//
// Поле необязательное, и подразумеваемая единица («раз не сказали, значит со
// звуком») превратила бы старые сборки в источник завышенной вовлечённости —
// то есть в сигнал, ради которого поле и собирается, только перевёрнутый.
func TestSoundOnCountsOnlyExplicitTrue(t *testing.T) {
	if boolCount(true) != 1 {
		t.Fatal("явный sound_on должен считаться")
	}
	if boolCount(false) != 0 {
		t.Fatal("выключенный звук не должен считаться")
	}
}

// ------------------------------------------------------------------ //
// Кривая удержания (миграции 017 и 027)
// ------------------------------------------------------------------ //
//
// Сами корзины и их пороги проверяются в internal/progress. Здесь — только
// проводка: какой величиной меряется прогресс у видео и у статьи и кто в
// кривую не попадает вовсе. Ожидания записаны через progress.Buckets намеренно:
// продублировав здесь числа порогов, мы получили бы тест, который переживёт их
// расхождение с рабочим кодом.

// Видео меряется ПОЗИЦИЕЙ НА ТАЙМЛАЙНЕ, а не watched_ms: перемотка и
// перезапуски раздувают второе, но «докуда дошёл зритель» описывает первое.
func TestCountersForBuildRetentionFromTimelinePosition(t *testing.T) {
	e := events.Event{
		Action: "video_view", Counted: true, Weight: 1, Engagement: 1,
		// watched_ms вдвое больше длительности (два прохода), а дошли только
		// до середины: в корзины должна попасть половина, а не два ролика.
		Attributes: attrs(`{"watched_ms": 20000, "max_position_ms": 5000, "duration_ms": 10000}`),
	}
	if got, want := countersFor(e).reached, progress.Buckets(0.5); got != want {
		t.Fatalf("корзины %v, ожидалось %v", got, want)
	}
}

// У статьи прогресс — это уже посчитанная сервером доля ТЕКСТА, лежащая в
// Engagement. Колонки те же, что у видео: величина одна, а строки не
// пересекаются, потому что entity_type разный.
func TestReadCountersForBuildRetentionFromDepth(t *testing.T) {
	e := events.Event{
		Action: "article_read", Counted: true, Engagement: 0.55,
		Attributes: attrs(`{"active_ms": 60000}`),
	}
	if got, want := readCountersFor(e).reached, progress.Buckets(0.55); got != want {
		t.Fatalf("корзины %v, ожидалось %v", got, want)
	}
}

// Не прошедшая антинакрутку сессия остаётся в сырье, но кривую не двигает —
// иначе удержание превысило бы 100% на роликах, которым досталась накрутка.
func TestNotCountedSessionsStayOutOfRetention(t *testing.T) {
	e := events.Event{
		Action:     "video_view",
		Attributes: attrs(`{"max_position_ms": 10000, "duration_ms": 10000}`),
	}
	if countersFor(e).reached != ([progress.Count]int64{}) {
		t.Fatalf("незачтённая сессия попала в кривую удержания")
	}
}

// Обе пачки кладут корзины в том же порядке, в каком их перечисляет
// progress.Columns. Порядок проверяется по числу плейсхолдеров: разъехавшись,
// он сложил бы четверть с половиной, и молча — типы у всех корзин одинаковые.
func TestUpsertsCarryEveryBucketColumn(t *testing.T) {
	for name, sql := range map[string]string{
		"видео":  upsertVideoDailySQL,
		"статья": upsertArticleReadDailySQL,
	} {
		for _, column := range progress.Columns {
			if !strings.Contains(sql, column) {
				t.Errorf("%s: корзина %s не пишется", name, column)
			}
		}
	}
}

// ------------------------------------------------------------------ //
// Длительность сессии приложения (миграция 015)
// ------------------------------------------------------------------ //

func TestQualityForSessionEndCarriesDuration(t *testing.T) {
	e := events.Event{
		Action: "session_end", Counted: true,
		Attributes: attrs(`{"duration_ms": 143000}`),
	}
	if got := qualityFor(e); got.watchTime != 143000 || got.counted != 1 {
		t.Fatalf("длительность сессии не доехала до watch_time_ms: %+v", got)
	}
}

// ------------------------------------------------------------------ //
// Значение измерения «город» (миграция 018)
// ------------------------------------------------------------------ //

// Форму города приходится требовать здесь: справочник городов лежит в mydb,
// которой у воркера нет, а значение уезжает в ключ вечной таблицы.
func TestCityValueAcceptsOnlyPlainPositiveIntegers(t *testing.T) {
	for _, ok := range []string{"1", "77", "123456789"} {
		if cityValue(ok) != ok {
			t.Errorf("город %q отвергнут", ok)
		}
	}
	// Ведущий ноль — два написания одного города, то есть две строки агрегата
	// вместо одной. Пустое значение просто не даёт строки.
	for _, bad := range []string{"", "0", "07", "-3", "12.0", "москва", "1234567890"} {
		if cityValue(bad) != "" {
			t.Errorf("город %q принят", bad)
		}
	}
}
