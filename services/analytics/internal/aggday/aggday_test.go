package aggday

import "testing"

func TestExprWithAlias(t *testing.T) {
	got := Expr("t")
	want := "(t.occurred_at AT TIME ZONE 'Europe/Moscow')::date"
	if got != want {
		t.Fatalf("Expr(t) = %q, ожидалось %q", got, want)
	}
}

func TestExprWithoutAlias(t *testing.T) {
	got := Expr("")
	want := "(occurred_at AT TIME ZONE 'Europe/Moscow')::date"
	if got != want {
		t.Fatalf("Expr() = %q, ожидалось %q", got, want)
	}
}

// Пояс не UTC — иначе миграция 013 не имела бы смысла, а кабинет компании
// показывал бы сутки, начинающиеся в 03:00 по местному времени.
func TestTimeZoneIsLocalNotUTC(t *testing.T) {
	if TZ == "UTC" || TZ == "" {
		t.Fatalf("пояс агрегатов не должен быть UTC, получено %q", TZ)
	}
}

// Нижняя граница окна должна быть МЕСТНОЙ полночью: current_date - N дала бы
// 03:00 по местному, и самый старый день окна пересчитался бы неполным.
func TestMidnightDaysAgoIsLocalMidnight(t *testing.T) {
	got := MidnightDaysAgo("$1")
	want := "(((now() AT TIME ZONE 'Europe/Moscow')::date - $1::int)::timestamp" +
		" AT TIME ZONE 'Europe/Moscow')"
	if got != want {
		t.Fatalf("MidnightDaysAgo = %q, ожидалось %q", got, want)
	}
}
