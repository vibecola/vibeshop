package events

import (
	"encoding/json"
	"fmt"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgtype"
)

const (
	deviceID = "11111111-1111-1111-1111-111111111111"
	eventID  = "22222222-2222-2222-2222-222222222222"
)

func mustParse(t *testing.T, entityType string, fields map[string]string) Event {
	t.Helper()
	ev, err := FromFields(entityType, fields)
	if err != nil {
		t.Fatalf("FromFields(%q, %v) вернул ошибку: %v", entityType, fields, err)
	}
	return ev
}

func uuidString(t *testing.T, u pgtype.UUID) string {
	t.Helper()
	if !u.Valid {
		t.Fatal("UUID не заполнен")
	}
	return fmt.Sprintf("%x-%x-%x-%x-%x",
		u.Bytes[0:4], u.Bytes[4:6], u.Bytes[6:8], u.Bytes[8:10], u.Bytes[10:16])
}

func TestFromFieldsAuthenticated(t *testing.T) {
	ev := mustParse(t, "product", map[string]string{
		"entity_id": "42",
		"device_id": deviceID,
		"user_id":   "7",
		"ts":        "1700000000000",
	})

	if ev.EntityType != "product" || ev.EntityID != 42 {
		t.Fatalf("сущность разобрана неверно: %s/%d", ev.EntityType, ev.EntityID)
	}
	if got := uuidString(t, ev.DeviceID); got != deviceID {
		t.Fatalf("device_id = %q, ожидался %q", got, deviceID)
	}
	if ev.UserID == nil || *ev.UserID != 7 {
		t.Fatalf("user_id = %v, ожидался 7", ev.UserID)
	}
	if want := time.UnixMilli(1700000000000).UTC(); !ev.OccurredAt.Equal(want) {
		t.Fatalf("occurred_at = %v, ожидалось %v", ev.OccurredAt, want)
	}
}

func TestFromFieldsAnonymousHasDeviceNoUser(t *testing.T) {
	ev := mustParse(t, "company", map[string]string{
		"entity_id": "5",
		"device_id": deviceID,
		"user_id":   "",
	})
	if !ev.DeviceID.Valid {
		t.Fatal("device_id должен быть заполнен")
	}
	if ev.UserID != nil {
		t.Fatalf("user_id должен быть NULL, получено %v", *ev.UserID)
	}
}

func TestSourceParsed(t *testing.T) {
	ev := mustParse(t, "product", map[string]string{
		"entity_id": "42", "ts": "1700000000000", "source": "catalog",
	})
	if ev.Source == nil || *ev.Source != "catalog" {
		t.Fatalf("source = %v, ожидался catalog", ev.Source)
	}
}

func TestSourceAbsentIsNull(t *testing.T) {
	if ev := mustParse(t, "product", map[string]string{"entity_id": "42"}); ev.Source != nil {
		t.Fatalf("source должен быть NULL, получено %q", *ev.Source)
	}
}

func TestAttributesParsedFromJSON(t *testing.T) {
	ev := mustParse(t, "company", map[string]string{
		"entity_id":  "22",
		"action":     "contacts_click",
		"attributes": `{"contact_method":"email","contact_action":"copy"}`,
	})
	if ev.Attributes["contact_method"] != "email" || ev.Attributes["contact_action"] != "copy" {
		t.Fatalf("attributes разобраны неверно: %v", ev.Attributes)
	}
	// В JSONB уезжает исходная строка, а не пересобранная из map.
	if ev.AttributesRaw == nil || *ev.AttributesRaw != `{"contact_method":"email","contact_action":"copy"}` {
		t.Fatalf("attributes_raw = %v", ev.AttributesRaw)
	}
}

func TestAttributesBadJSONFallsBackToNull(t *testing.T) {
	// Битый JSON не валит событие — теряем только контекст.
	ev := mustParse(t, "company", map[string]string{
		"entity_id": "22", "action": "contacts_click", "attributes": "{not json",
	})
	if ev.Attributes != nil || ev.AttributesRaw != nil {
		t.Fatalf("битый JSON должен дать NULL, получено %v", ev.Attributes)
	}
}

func TestAttributesNonObjectIsNull(t *testing.T) {
	for _, raw := range []string{"[1, 2, 3]", `"строка"`, "42", "{}"} {
		ev := mustParse(t, "product", map[string]string{"entity_id": "42", "attributes": raw})
		if ev.Attributes != nil || ev.AttributesRaw != nil {
			t.Fatalf("attributes=%q должно дать NULL, получено %v", raw, ev.Attributes)
		}
	}
}

func TestFavoriteAndCartActionsFromPayload(t *testing.T) {
	ev := mustParse(t, "", map[string]string{
		"entity_type": "product", "entity_id": "101",
		"action": "favorite_added", "source": "catalog",
	})
	if ev.EntityType != "product" || ev.Action != "favorite_added" {
		t.Fatalf("payload-стрим разобран неверно: %s/%s", ev.EntityType, ev.Action)
	}

	ev = mustParse(t, "", map[string]string{
		"entity_type": "product", "entity_id": "101", "action": "add_to_cart",
	})
	if ev.Action != "add_to_cart" {
		t.Fatalf("action = %q", ev.Action)
	}
}

func TestContactsClickEntityTypeFromPayload(t *testing.T) {
	ev := mustParse(t, "", map[string]string{
		"entity_type": "company", "entity_id": "5",
		"action": "contacts_click", "device_id": deviceID,
	})
	if ev.EntityType != "company" || ev.Action != "contacts_click" {
		t.Fatalf("разобрано неверно: %s/%s", ev.EntityType, ev.Action)
	}
}

// Статья (миграция 006) — обычный просмотр: entity_type из имени стрима,
// action по умолчанию `view`, отдельного action у неё нет.
func TestArticleViewParsed(t *testing.T) {
	ev := mustParse(t, "article", map[string]string{
		"entity_id": "77",
		"device_id": deviceID,
		"user_id":   "7",
		"ts":        "1700000000000",
		"source":    "feed",
	})

	if ev.EntityType != "article" || ev.EntityID != 77 {
		t.Fatalf("сущность разобрана неверно: %s/%d", ev.EntityType, ev.EntityID)
	}
	if ev.Action != "view" {
		t.Fatalf("action = %q, ожидался view", ev.Action)
	}
	if ev.Source == nil || *ev.Source != "feed" {
		t.Fatalf("source = %v", ev.Source)
	}
}

func TestBrokenRecordsRejected(t *testing.T) {
	cases := []struct {
		name       string
		entityType string
		fields     map[string]string
	}{
		{"нет entity_id", "product", map[string]string{"device_id": deviceID}},
		{"entity_id не число", "product", map[string]string{"entity_id": "not-a-number"}},
		{"device_id не UUID", "product", map[string]string{"entity_id": "42", "device_id": "not-a-uuid"}},
		{"user_id не число", "product", map[string]string{"entity_id": "42", "user_id": "seven"}},
		{"event_id не UUID", "product", map[string]string{"entity_id": "42", "event_id": "nope"}},
		{"неизвестный action", "product", map[string]string{"entity_id": "42", "action": "hack"}},
		{"неизвестный entity_type", "", map[string]string{"entity_type": "alien", "entity_id": "42"}},
		{"video_view у неизвестной сущности", "banner", map[string]string{"entity_id": "1", "action": "video_view"}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if _, err := FromFields(tc.entityType, tc.fields); err == nil {
				t.Fatal("ожидалась ошибка разбора")
			}
		})
	}
}

func TestBadTSFallsBackToNow(t *testing.T) {
	before := time.Now().UTC()
	ev := mustParse(t, "product", map[string]string{"entity_id": "42", "ts": "garbage"})
	if ev.OccurredAt.Before(before) {
		t.Fatalf("occurred_at = %v, ожидалось не раньше %v", ev.OccurredAt, before)
	}
}

func TestActionDefaultsToView(t *testing.T) {
	if ev := mustParse(t, "product", map[string]string{"entity_id": "42"}); ev.Action != "view" {
		t.Fatalf("action = %q, ожидался view", ev.Action)
	}
}

// --------------------------------------------------------------------------- //
// Видео-просмотры (миграция 004)
// --------------------------------------------------------------------------- //

func TestVideoViewParsedWithVerdict(t *testing.T) {
	ev := mustParse(t, "video_post", map[string]string{
		"entity_id":  "124",
		"action":     "video_view",
		"event_id":   eventID,
		"counted":    "1",
		"weight":     "0.2",
		"ts":         "1700000000000",
		"attributes": `{"watched_ms": 24500, "completed": true}`,
	})
	if ev.EntityType != "video_post" || ev.Action != "video_view" {
		t.Fatalf("разобрано неверно: %s/%s", ev.EntityType, ev.Action)
	}
	if got := uuidString(t, ev.EventID); got != eventID {
		t.Fatalf("event_id = %q", got)
	}
	if !ev.Counted || ev.Weight != 0.2 {
		t.Fatalf("вердикт разобран неверно: counted=%v weight=%v", ev.Counted, ev.Weight)
	}
	if got := AttrInt(ev.Attributes, "watched_ms"); got != 24500 {
		t.Fatalf("watched_ms = %d", got)
	}
	if !AttrBool(ev.Attributes, "completed") {
		t.Fatal("completed должно быть true")
	}
}

func TestVideoViewNotCounted(t *testing.T) {
	ev := mustParse(t, "video_post", map[string]string{
		"entity_id": "124", "action": "video_view", "counted": "0",
	})
	if ev.Counted {
		t.Fatal("counted должно быть false")
	}
}

// Продюсер, не знающий про антинакрутку (старые сборки, не-видео события),
// зачитывается как раньше.
func TestMissingVerdictDefaultsToCounted(t *testing.T) {
	ev := mustParse(t, "product", map[string]string{"entity_id": "42"})
	if !ev.Counted || ev.Weight != 1 || ev.Engagement != 1 {
		t.Fatalf("дефолты вердикта: counted=%v weight=%v engagement=%v",
			ev.Counted, ev.Weight, ev.Engagement)
	}
	if ev.EventID.Valid {
		t.Fatal("event_id должен быть NULL")
	}
}

// Вес умножается на вклад в ранжирование — битое значение не должно
// превращаться в множитель 1000.
func TestWeightAndEngagementClamped(t *testing.T) {
	cases := []struct {
		raw  string
		want float64
	}{
		{"1000", 1}, {"-5", 0}, {"мусор", 1}, {"", 1}, {"0.4", 0.4}, {"9", 1}, {"-1", 0},
	}
	for _, tc := range cases {
		ev := mustParse(t, "video_post", map[string]string{
			"entity_id": "1", "action": "video_view",
			"weight": tc.raw, "engagement": tc.raw,
		})
		if ev.Weight != tc.want || ev.Engagement != tc.want {
			t.Fatalf("%q → weight=%v engagement=%v, ожидалось %v",
				tc.raw, ev.Weight, ev.Engagement, tc.want)
		}
	}
}

// Два независимых множителя: доверие к зрителю и качество просмотра. Слитые в
// одно число, они не дают отличить накрутку от скучного ролика.
func TestEngagementParsedSeparatelyFromWeight(t *testing.T) {
	ev := mustParse(t, "video_post", map[string]string{
		"entity_id": "1", "action": "video_view",
		"weight": "1.0", "engagement": "0.4",
	})
	if ev.Weight != 1.0 || ev.Engagement != 0.4 {
		t.Fatalf("weight=%v engagement=%v", ev.Weight, ev.Engagement)
	}
}

// AttrInt отбрасывает дробное: watched_ms дробным не бывает, и «3000.5» —
// признак того, что поле прислал не тот продюсер, за которого себя выдаёт.
// Тот же контракт был у Python-версии, где JSON давал int и float разными типами.
func TestAttrIntRejectsNonIntegers(t *testing.T) {
	cases := map[string]int64{
		`{"watched_ms": 3000}`:   3000,
		`{"watched_ms": 3000.0}`: 0,
		`{"watched_ms": "3000"}`: 0,
		`{"watched_ms": true}`:   0,
		`{"watched_ms": null}`:   0,
		`{"other": 1}`:           0,
		`{"watched_ms": -5}`:     -5,
		`{"watched_ms": 1e3}`:    0,
	}
	for raw, want := range cases {
		var attrs map[string]any
		dec := json.NewDecoder(strings.NewReader(raw))
		dec.UseNumber()
		if err := dec.Decode(&attrs); err != nil {
			t.Fatalf("подготовка %q: %v", raw, err)
		}
		if got := AttrInt(attrs, "watched_ms"); got != want {
			t.Fatalf("%s → %d, ожидалось %d", raw, got, want)
		}
	}
	if got := AttrInt(nil, "watched_ms"); got != 0 {
		t.Fatalf("nil attributes → %d", got)
	}
}

func TestAttrBool(t *testing.T) {
	attrs := map[string]any{
		"yes": true, "no": false,
		"one": json.Number("1"), "zero": json.Number("0"),
		"text": "x", "empty": "",
	}
	for key, want := range map[string]bool{
		"yes": true, "no": false, "one": true, "zero": false,
		"text": true, "empty": false, "absent": false,
	} {
		if got := AttrBool(attrs, key); got != want {
			t.Fatalf("AttrBool(%q) = %v, ожидалось %v", key, got, want)
		}
	}
	if AttrBool(nil, "yes") {
		t.Fatal("nil attributes → false")
	}
}

// Строка из attributes уезжает в первичный ключ breakdown_daily, поэтому её
// длина ограничена и здесь, а не только у продюсера: полагаться в этом на
// другую сторону нельзя — таблица вечная.
func TestAttrStrClipsAndTrims(t *testing.T) {
	long := strings.Repeat("x", 100)
	got := AttrStr(map[string]any{"platform": "  android  ", "raw": long}, "platform")
	if got != "android" {
		t.Fatalf("platform = %q", got)
	}
	if len(AttrStr(map[string]any{"raw": long}, "raw")) != maxAttrLen {
		t.Fatalf("длинное значение не обрезано до %d", maxAttrLen)
	}
}

// city_id продюсер кладёт числом — требовать от него строку значило бы просить
// писать в JSONB число текстом ради удобства читающей функции.
func TestAttrStrAcceptsNumbersForCity(t *testing.T) {
	attrs, _ := parseAttributes(`{"city_id": 77}`)
	if got := AttrStr(attrs, "city_id"); got != "77" {
		t.Fatalf("city_id = %q, ожидалось \"77\"", got)
	}
}

// Отсутствующее, пустое и структурное значение измерения не дают — строка в
// агрегате появляться не должна.
func TestAttrStrIgnoresEmptyAndStructured(t *testing.T) {
	attrs, _ := parseAttributes(`{"a": "", "b": {"x": 1}, "c": null}`)
	for _, key := range []string{"a", "b", "c", "missing"} {
		if got := AttrStr(attrs, key); got != "" {
			t.Fatalf("%s = %q, ожидалась пустая строка", key, got)
		}
	}
}

// События уровня приложения (миграция 015): без них поток analytics:app
// отбрасывался бы целиком, причём молча — на битой записи воркер её ack-ает.
func TestAppLifecycleEventsAreAllowed(t *testing.T) {
	for _, entityType := range []string{"app", "screen"} {
		if !AllowedEntityTypes[entityType] {
			t.Errorf("entity_type %q не разрешён", entityType)
		}
	}
	for _, action := range []string{"app_open", "session_end", "screen_view"} {
		if !AllowedActions[action] {
			t.Errorf("action %q не разрешён", action)
		}
	}
}
