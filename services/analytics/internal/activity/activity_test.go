package activity

import (
	"strings"
	"testing"
	"time"
)

func TestFromFieldsFull(t *testing.T) {
	p, err := FromFields(map[string]string{
		"device_id":   "11111111-1111-1111-1111-111111111111",
		"ts":          "1755000045123",
		"account_id":  "42",
		"platform":    "android",
		"city_id":     "7",
		"app_version": "2.7.0",
	})
	if err != nil {
		t.Fatalf("ошибка разбора: %v", err)
	}
	if p.AccountID == nil || *p.AccountID != 42 {
		t.Fatalf("account_id = %v", p.AccountID)
	}
	// 1755000045123 мс — это 2025-08-12T12:00:45.123Z; минута обрезается.
	want := time.UnixMilli(1755000045123).UTC().Truncate(time.Minute)
	if !p.Minute.Equal(want) {
		t.Fatalf("minute = %v, ожидалось %v", p.Minute, want)
	}
	if p.Minute.Second() != 0 || p.Minute.Nanosecond() != 0 {
		t.Fatalf("минута должна быть ровной, получено %v", p.Minute)
	}
	if p.Platform != "android" || p.CityID != "7" || p.AppVersion != "2.7.0" {
		t.Fatalf("свойства клиента разобраны неверно: %+v", p)
	}
	if p.IsTest {
		t.Fatal("без X-Load-Test пинг не нагрузочный")
	}
}

func TestFromFieldsRequiresDevice(t *testing.T) {
	for _, raw := range []string{"", "   "} {
		if _, err := FromFields(map[string]string{"device_id": raw, "ts": "1755000045123"}); err == nil {
			t.Fatalf("device_id=%q: пинг без устройства должен отвергаться", raw)
		}
	}
}

func TestFromFieldsAccountGarbageMeansAnonymous(t *testing.T) {
	for _, raw := range []string{"", "0", "-5", "abc"} {
		p, err := FromFields(map[string]string{"device_id": "dev-12345678", "account_id": raw})
		if err != nil {
			t.Fatalf("account_id=%q: ошибка разбора: %v", raw, err)
		}
		if p.AccountID != nil {
			t.Fatalf("account_id=%q: разобран как %d", raw, *p.AccountID)
		}
	}
}

func TestFromFieldsLoadTestTagIsTruthy(t *testing.T) {
	p, _ := FromFields(map[string]string{"device_id": "dev-12345678", "is_load_test": "k6-run-3"})
	if !p.IsTest {
		t.Fatal("непустой тег нагрузочного прогона должен давать is_test")
	}
}

func TestFromFieldsMissingTimestampIsNow(t *testing.T) {
	before := time.Now().UTC().Truncate(time.Minute)
	p, _ := FromFields(map[string]string{"device_id": "dev-12345678"})
	if p.Minute.Before(before) {
		t.Fatalf("без ts минута должна быть текущей, получено %v", p.Minute)
	}
}

func TestFromFieldsClipsLongValues(t *testing.T) {
	p, _ := FromFields(map[string]string{
		"device_id":   strings.Repeat("d", maxDeviceIDLen+10),
		"app_version": strings.Repeat("v", maxMetaLen+10),
	})
	if len(p.DeviceID) != maxDeviceIDLen || len(p.AppVersion) != maxMetaLen {
		t.Fatalf("обрезка не сработала: device=%d version=%d", len(p.DeviceID), len(p.AppVersion))
	}
}
