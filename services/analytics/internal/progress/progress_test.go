package progress

import (
	"encoding/json"
	"strconv"
	"strings"
	"testing"

	"github.com/buildshop/analytics/internal/events"
)

// attrs — атрибуты события так, как их видит воркер: числа приезжают
// json.Number, и AttrInt читает только их. Литеральная map[string]any с
// float64 внутри прошла бы мимо и дала бы тихий ноль.
func attrs(t *testing.T, raw string) map[string]any {
	t.Helper()
	decoder := json.NewDecoder(strings.NewReader(raw))
	decoder.UseNumber()
	var m map[string]any
	if err := decoder.Decode(&m); err != nil {
		t.Fatalf("разбор атрибутов: %v", err)
	}
	return m
}

// Порогов и колонок обязано быть поровну и в одном порядке: колонка получает
// значение по индексу порога, и разъехавшись, кривая начала бы записывать
// «дошёл до 30%» в колонку сорока, не сломав ни одного типа.
func TestThresholdsMatchColumns(t *testing.T) {
	if len(Thresholds) != len(Columns) {
		t.Fatalf("порогов %d, колонок %d", len(Thresholds), len(Columns))
	}
	for i := 1; i < len(Thresholds); i++ {
		if Thresholds[i] <= Thresholds[i-1] {
			t.Fatalf("порог %d (%v) не больше предыдущего (%v)",
				i, Thresholds[i], Thresholds[i-1])
		}
	}
	// Имя колонки — это её порог в процентах. Единственное исключение —
	// последняя: она срабатывает на 0.99, а называется reached_100, потому что
	// означает «до конца», а не «до девяноста девяти процентов».
	for i, column := range Columns {
		want := "reached_" + strconv.Itoa(int(Thresholds[i]*100+0.5))
		if i == len(Columns)-1 {
			want = "reached_100"
		}
		if column != want {
			t.Errorf("порогу %v соответствует колонка %q, ожидалась %q",
				Thresholds[i], column, want)
		}
	}
}

// Корзины накопительные: дошедший до 80% засчитан во все корзины до неё, иначе
// колонки нельзя было бы читать по одной — каждую пришлось бы складывать с
// соседними, и любая ошибка чтения давала бы тихо заниженное удержание.
func TestBucketsAreCumulative(t *testing.T) {
	got := Buckets(0.8)
	for i, threshold := range Thresholds {
		want := int64(0)
		if threshold <= 0.8 {
			want = 1
		}
		if got[i] != want {
			t.Fatalf("0.8: корзина %s = %d, ожидалось %d", Columns[i], got[i], want)
		}
	}
}

// Последняя корзина срабатывает чуть раньше единицы: плеер почти никогда не
// досылает позицию последнего кадра, и строгое сравнение сделало бы колонку
// всегда нулевой.
func TestLastBucketAllowsEpsilon(t *testing.T) {
	last := Count - 1
	if Buckets(0.995)[last] != 1 {
		t.Fatal("0.995 не засчитан как досмотр до конца")
	}
	if Buckets(0.95)[last] != 0 {
		t.Fatal("0.95 засчитан как досмотр до конца — эпсилон слишком широкий")
	}
}

// Ноль и мусор не участвуют в кривой вовсе, а не падают в первую корзину.
func TestBucketsIgnoreZeroAndGarbage(t *testing.T) {
	for _, value := range []float64{0, -1} {
		if Buckets(value) != ([Count]int64{}) {
			t.Fatalf("прогресс %v дал непустые корзины", value)
		}
	}
	// duration_ms=0 — битое событие: api-server кладёт длительность из БД.
	// Такая сессия просто не участвует в кривой, а не роняет пачку.
	if Ratio(5000, 0) != 0 {
		t.Fatal("нулевой знаменатель не должен давать долю")
	}
}

// Видео меряется позицией на таймлайне, статья — долей текста из Engagement.
// Одна функция на оба случая существует ради досчёта по истории: он обязан
// повторить воркер точь-в-точь, иначе кривая за прошлый месяц разойдётся с
// кривой за этот и сверить их будет не с чем.
func TestOfPicksTheRightValuePerAction(t *testing.T) {
	video := events.Event{
		Action:     "video_view",
		Engagement: 1,
		// watched_ms вдвое больше длительности: два прохода, а дошли до
		// середины. Перемотка и перезапуски кривую двигать не должны.
		Attributes: attrs(t, `{"watched_ms": 20000, "max_position_ms": 5000, "duration_ms": 10000}`),
	}
	if got := Of(video); got != 0.5 {
		t.Fatalf("видео: прогресс %v, ожидалось 0.5", got)
	}

	article := events.Event{Action: "article_read", Engagement: 0.55}
	if got := Of(article); got != 0.55 {
		t.Fatalf("статья: прогресс %v, ожидалось 0.55", got)
	}

	// Остальные действия кривой не имеют: у товара нет «докуда дошли».
	if got := Of(events.Event{Action: "view", Engagement: 1}); got != 0 {
		t.Fatalf("обычный просмотр дал прогресс %v", got)
	}
}

// Списки для SQL строятся из одного набора колонок. Тест держит форму: шаблон с
// повтором имени и нумерация плейсхолдеров — то, что при правке руками ломается
// первым.
func TestListAndPlaceholders(t *testing.T) {
	list := List("  ", "sum(%[1]s) AS %[1]s")
	for _, column := range Columns {
		if !strings.Contains(list, "sum("+column+") AS "+column) {
			t.Errorf("в списке нет колонки %s", column)
		}
	}
	if got := strings.Count(list, ","); got != Count-1 {
		t.Errorf("запятых %d, ожидалось %d", got, Count-1)
	}

	placeholders, next := Placeholders(8, "  ")
	if !strings.HasPrefix(placeholders, "$8::bigint[]") {
		t.Errorf("нумерация начинается не с восьми: %q", placeholders)
	}
	if want := 8 + Count; next != want {
		t.Errorf("следующий свободный номер %d, ожидался %d", next, want)
	}
}
