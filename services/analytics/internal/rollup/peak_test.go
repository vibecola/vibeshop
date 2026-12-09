package rollup

import (
	"testing"
	"time"
)

func at(s string) time.Time {
	v, err := time.Parse(time.RFC3339, s)
	if err != nil {
		panic(err)
	}
	return v.UTC()
}

// Устройство считается онлайн ещё window после своего события: событие в 10:00
// при окне 15 минут держит его онлайн до 10:14 включительно.
func TestPeakPerHourHoldsDeviceForWindow(t *testing.T) {
	rows := []DeviceMinute{
		{Device: "a", Minute: at("2026-08-28T10:00:00Z")},
		{Device: "b", Minute: at("2026-08-28T10:10:00Z")},
	}
	p := PeakPerHour(rows, 15*time.Minute)[at("2026-08-28T10:00:00Z")]
	if p.Value != 2 {
		t.Fatalf("пик часа: получено %d, ожидалось 2", p.Value)
	}
	if !p.At.Equal(at("2026-08-28T10:10:00Z")) {
		t.Errorf("минута пика: получено %s, ожидалось 10:10", p.At)
	}
}

// Одно устройство не считается дважды, сколько бы событий оно ни прислало.
func TestPeakPerHourCountsDeviceOnce(t *testing.T) {
	rows := []DeviceMinute{
		{Device: "a", Minute: at("2026-08-28T10:00:00Z")},
		{Device: "a", Minute: at("2026-08-28T10:01:00Z")},
		{Device: "a", Minute: at("2026-08-28T10:02:00Z")},
	}
	if p := PeakPerHour(rows, 15*time.Minute)[at("2026-08-28T10:00:00Z")]; p.Value != 1 {
		t.Fatalf("пик часа: получено %d, ожидалось 1", p.Value)
	}
}

// Событие из прошлого часа держит устройство онлайн в начале следующего —
// иначе пик первых минут каждого часа занижался бы на ровном месте.
func TestPeakPerHourCarriesAcrossHourBoundary(t *testing.T) {
	rows := []DeviceMinute{{Device: "a", Minute: at("2026-08-28T09:58:00Z")}}
	if p := PeakPerHour(rows, 15*time.Minute)[at("2026-08-28T10:00:00Z")]; p.Value != 1 {
		t.Fatalf("пик следующего часа: получено %d, ожидалось 1", p.Value)
	}
}

// Устройство перестаёт считаться онлайн ровно через window: событие в 09:58
// при окне 15 минут держит его до 10:12, а в 10:13 его уже нет.
func TestPeakPerHourReleasesDeviceAfterWindow(t *testing.T) {
	rows := []DeviceMinute{{Device: "a", Minute: at("2026-08-28T09:58:00Z")}}
	peaks := PeakPerHour(rows, 15*time.Minute)
	if p := peaks[at("2026-08-28T11:00:00Z")]; p.Value != 0 {
		t.Fatalf("через час устройство не должно быть онлайн, получено %d", p.Value)
	}
}

// При равенстве побеждает более ранняя минута: «пик случился в 10:05 и
// держался» читается вернее, чем последняя минута плато.
func TestPeakPerHourPrefersEarliestMinuteOnTie(t *testing.T) {
	rows := []DeviceMinute{
		{Device: "a", Minute: at("2026-08-28T10:05:00Z")},
		{Device: "a", Minute: at("2026-08-28T10:06:00Z")},
	}
	p := PeakPerHour(rows, 2*time.Minute)[at("2026-08-28T10:00:00Z")]
	if !p.At.Equal(at("2026-08-28T10:05:00Z")) {
		t.Fatalf("минута пика при равенстве: получено %s, ожидалось 10:05", p.At)
	}
}

func TestPeakPerHourEmpty(t *testing.T) {
	if got := PeakPerHour(nil, 15*time.Minute); len(got) != 0 {
		t.Fatalf("пустой вход должен давать пустую карту, получено %d", len(got))
	}
}
