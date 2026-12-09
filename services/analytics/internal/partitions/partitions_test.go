package partitions

import (
	"testing"
	"time"
)

func mustTime(t *testing.T, value string) time.Time {
	t.Helper()
	parsed, err := time.Parse(time.RFC3339, value)
	if err != nil {
		t.Fatal(err)
	}
	return parsed
}

func TestName(t *testing.T) {
	got := Name(mustTime(t, "2026-08-01T00:00:00Z"))
	if got != "events_2026_08" {
		t.Fatalf("имя партиции = %q", got)
	}
}

// Границы считаются в UTC, а не в зоне процесса: occurred_at это timestamptz, и
// на машине с другим TZ куски съехали бы на несколько часов — строки последнего
// часа месяца попадали бы в соседнюю партицию.
func TestMonthStartIsUTC(t *testing.T) {
	// Полночь 1 сентября по Москве — это ещё 31 августа по UTC.
	msk := time.FixedZone("MSK", 3*3600)
	got := monthStart(time.Date(2026, 9, 1, 0, 0, 0, 0, msk))
	if got.Month() != time.August || got.Year() != 2026 {
		t.Fatalf("месяц = %v, ожидался август 2026", got)
	}
}

// Запас включает текущий месяц: без него вставка «сегодня» упиралась бы в
// отсутствующий кусок сразу после первого прохода.
func TestMonthsAheadIncludesCurrent(t *testing.T) {
	months := MonthsAhead(mustTime(t, "2026-08-07T12:00:00Z"), 3)

	var names []string
	for _, m := range months {
		names = append(names, Name(m))
	}
	want := []string{"events_2026_08", "events_2026_09", "events_2026_10", "events_2026_11"}
	if len(names) != len(want) {
		t.Fatalf("получено %v, ожидалось %v", names, want)
	}
	for i := range want {
		if names[i] != want[i] {
			t.Fatalf("получено %v, ожидалось %v", names, want)
		}
	}
}

// Переход через год руками не считается — этим занимается AddDate.
func TestMonthsAheadCrossesYear(t *testing.T) {
	months := MonthsAhead(mustTime(t, "2026-11-15T00:00:00Z"), 3)
	if got := Name(months[3]); got != "events_2027_02" {
		t.Fatalf("последний месяц = %q, ожидался events_2027_02", got)
	}
}

// Удаляются только те куски, что ЦЕЛИКОМ старше границы: месяц, в который
// граница попадает, содержит ещё живые дни.
func TestObsoleteKeepsBoundaryMonth(t *testing.T) {
	existing := []string{
		"events_2025_07", // старше 12 месяцев — под удаление
		"events_2025_08", // ровно граница — оставить
		"events_2025_09",
		"events_2026_08",
		"events_default", // не месячная — в выборку не попадает по формату имени
	}
	old := Obsolete(existing, mustTime(t, "2026-08-07T00:00:00Z"), 12)

	if len(old) != 1 || old[0] != "events_2025_07" {
		t.Fatalf("под удаление отобрано %v, ожидалось [events_2025_07]", old)
	}
}

// Имя, не похожее на месячную партицию, игнорируется молча: в списке потомков
// может оказаться что угодно, и падать из-за этого обслуживание не должно.
func TestObsoleteIgnoresUnparsableNames(t *testing.T) {
	old := Obsolete([]string{"events_old_backup", "events_20xx_13"},
		mustTime(t, "2026-08-07T00:00:00Z"), 12)
	if len(old) != 0 {
		t.Fatalf("отобрано %v, ожидался пустой список", old)
	}
}
