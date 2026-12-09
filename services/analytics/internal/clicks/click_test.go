package clicks

import (
	"strings"
	"testing"
	"time"
)

func TestFromFieldsFull(t *testing.T) {
	c, err := FromFields(map[string]string{
		"click_uid":    "3f2b",
		"company_id":   "42",
		"company_name": "ooo_romashka",
		"platform":     "android",
		"user_agent":   "Mozilla/5.0 (Linux; Android 14)",
		"clicked_ts":   "1755000000000",
		"received_ts":  "1755000000500",
	})
	if err != nil {
		t.Fatalf("ошибка разбора: %v", err)
	}
	if c.CompanyID == nil || *c.CompanyID != 42 {
		t.Fatalf("company_id = %v", c.CompanyID)
	}
	if !c.HasCompany() {
		t.Fatal("HasCompany = false при разобранном company_id")
	}
	if c.ClickedAt != time.UnixMilli(1755000000000).UTC() {
		t.Fatalf("clicked_at = %v", c.ClickedAt)
	}
	if c.ReceivedAt.Sub(c.ClickedAt) != 500*time.Millisecond {
		t.Fatalf("задержка доставки = %v", c.ReceivedAt.Sub(c.ClickedAt))
	}
}

// Переход без компании — штатное состояние, а не битая запись: по ссылке
// удалённой компании продолжают ходить, и потерять сам факт перехода нельзя.
func TestFromFieldsWithoutCompany(t *testing.T) {
	for _, raw := range []string{"", "0", "-1", "abc", "{company_id}"} {
		c, err := FromFields(map[string]string{"company_id": raw, "platform": "ios"})
		if err != nil {
			t.Fatalf("company_id=%q: ошибка разбора: %v", raw, err)
		}
		if c.HasCompany() {
			t.Fatalf("company_id=%q: компания разобрана как %v", raw, *c.CompanyID)
		}
		if c.Platform != "ios" {
			t.Fatalf("company_id=%q: platform = %q", raw, c.Platform)
		}
	}
}

// Пустой clicked_ts означает время получения, а не эпоху Unix: переход
// состоялся, неизвестна только задержка — и она схлопывается в ноль.
func TestFromFieldsClickedAtFallsBackToReceived(t *testing.T) {
	c, _ := FromFields(map[string]string{"received_ts": "1755000000000"})
	if c.ClickedAt != c.ReceivedAt {
		t.Fatalf("clicked_at = %v, received_at = %v", c.ClickedAt, c.ReceivedAt)
	}
}

// UA режется по своему потолку, а не по общему: он единственное, по чему бота
// потом можно отличить от человека.
func TestFromFieldsClipsUserAgent(t *testing.T) {
	c, _ := FromFields(map[string]string{"user_agent": strings.Repeat("x", maxUserAgentLen+50)})
	if len(c.UserAgent) != maxUserAgentLen {
		t.Fatalf("длина user_agent = %d", len(c.UserAgent))
	}
}
