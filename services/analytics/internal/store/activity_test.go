package store

import (
	"testing"
	"time"

	"github.com/buildshop/analytics/internal/activity"
)

func TestDedupeByDeviceMinuteKeepsOnePerKey(t *testing.T) {
	m := time.Date(2026, 9, 30, 10, 0, 0, 0, time.UTC)
	acc := int64(42)
	items := []activity.Ping{
		{DeviceID: "a", Minute: m},
		{DeviceID: "a", Minute: m, AccountID: &acc},
		{DeviceID: "a", Minute: m.Add(time.Minute)},
		{DeviceID: "b", Minute: m},
	}
	out := dedupeByDeviceMinute(items)
	if len(out) != 3 {
		t.Fatalf("ожидалось 3 пинга, получено %d", len(out))
	}
	// Повтор той же минуты с аккаунтом не теряет аккаунт.
	if out[0].AccountID == nil || *out[0].AccountID != 42 {
		t.Fatalf("аккаунт повтора должен сохраниться, получено %v", out[0].AccountID)
	}
}

func TestInsertActivityIgnoresReplays(t *testing.T) {
	if !contains(insertActivitySQL, "ON CONFLICT (device_id, minute) DO NOTHING") {
		t.Fatal("перечитанный pending несёт те же минуты — повтор обязан гаситься ключом")
	}
}

func contains(s, sub string) bool {
	return len(s) >= len(sub) && (func() bool {
		for i := 0; i+len(sub) <= len(s); i++ {
			if s[i:i+len(sub)] == sub {
				return true
			}
		}
		return false
	})()
}
