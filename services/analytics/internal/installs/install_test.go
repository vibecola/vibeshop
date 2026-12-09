package installs

import (
	"strings"
	"testing"
	"time"
)

func TestFromFieldsParsesPostback(t *testing.T) {
	got, err := FromFields(map[string]string{
		"company_id":   "42",
		"company_name": "ООО Ромашка",
		"device_id":    "9876543210987654321",
		"click_id":     "abc-123",
		"install_ts":   "1750000000",
		"received_ts":  "1750000005000",
		"os":           "android",
		"model":        "Pixel 8",
		"match_type":   "referrer",
	})
	if err != nil {
		t.Fatalf("неожиданная ошибка: %v", err)
	}
	if got.CompanyID == nil || *got.CompanyID != 42 {
		t.Fatalf("company_id разобран неверно: %v", got.CompanyID)
	}
	if got.DeviceID != "9876543210987654321" || got.ClickID != "abc-123" {
		t.Fatalf("идентификаторы разобраны неверно: %+v", got)
	}
	if got.MatchType != "referrer" {
		t.Fatalf("match_type разобран неверно: %v", got.MatchType)
	}
	if !got.InstalledAt.Equal(time.Unix(1750000000, 0).UTC()) {
		t.Fatalf("installed_at: %v", got.InstalledAt)
	}
	if !got.ReceivedAt.Equal(time.UnixMilli(1750000005000).UTC()) {
		t.Fatalf("received_at: %v", got.ReceivedAt)
	}
}

// Без device_id строка не отвечает даже на вопрос «кто установил».
func TestFromFieldsRequiresDeviceID(t *testing.T) {
	if _, err := FromFields(map[string]string{"company_id": "1"}); err == nil {
		t.Fatal("ожидалась ошибка на отсутствующем device_id")
	}
}

// Неразрешившийся макрос company_id не теряет установку: факт дороже источника.
func TestFromFieldsKeepsInstallWithoutCompany(t *testing.T) {
	for _, raw := range []string{"", "{company_id}", "0", "-5"} {
		got, err := FromFields(map[string]string{"company_id": raw, "device_id": "d1"})
		if err != nil {
			t.Fatalf("company_id=%q: неожиданная ошибка %v", raw, err)
		}
		if got.HasCompany() {
			t.Fatalf("company_id=%q: компания не должна была разобраться", raw)
		}
		if got.DeviceID != "d1" {
			t.Fatalf("company_id=%q: установка потеряна", raw)
		}
	}
}

// Отсутствующий install_ts означает время получения, а не нулевую дату 1970-го:
// иначе постбэк с неразрешившимся макросом уехал бы в начало времён и выпал из
// любого отчёта по периоду.
func TestFromFieldsFallsBackToReceivedTime(t *testing.T) {
	got, err := FromFields(map[string]string{
		"device_id":   "d1",
		"install_ts":  "{install_timestamp}",
		"received_ts": "1750000005000",
	})
	if err != nil {
		t.Fatalf("неожиданная ошибка: %v", err)
	}
	if !got.InstalledAt.Equal(got.ReceivedAt) {
		t.Fatalf("ожидался фолбэк на время получения: %v vs %v", got.InstalledAt, got.ReceivedAt)
	}
}

// Длина полей ограничена и здесь, хотя её ограничивает и продюсер: строки едут
// в таблицу, которая живёт вечно.
func TestFromFieldsClipsLongValues(t *testing.T) {
	got, err := FromFields(map[string]string{
		"device_id": strings.Repeat("x", maxDeviceIDLen+50),
		"model":     strings.Repeat("y", maxModelLen+50),
	})
	if err != nil {
		t.Fatalf("неожиданная ошибка: %v", err)
	}
	if len(got.DeviceID) != maxDeviceIDLen || len(got.DeviceModel) != maxModelLen {
		t.Fatalf("значения не обрезаны: %d/%d", len(got.DeviceID), len(got.DeviceModel))
	}
}
