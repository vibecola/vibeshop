// Package events — модель события аналитики, прочитанного из Redis Stream.
//
// Правила разбора здесь дословно повторяют прежнюю Python-версию
// (analytics/events.py): в проде уже лежит история, записанная по этим
// правилам, и расхождение в дефолтах молча испортило бы счётчики, а не упало бы.
package events

import (
	"encoding/json"
	"fmt"
	"strconv"
	"strings"
	"time"

	"github.com/jackc/pgx/v5/pgtype"
)

// AllowedEntityTypes / AllowedActions — CHECK-констрейнты таблицы events,
// продублированные на стороне воркера. Дубль сознательный: без него битая
// запись валила бы транзакцию целой пачки, а с ним отбрасывается одна.
var AllowedEntityTypes = map[string]bool{
	"company":    true,
	"product":    true,
	"specialist": true,
	"project":    true,
	"video_post": true,
	// article (миграция 006) — с обычным action `view`: открытие статьи это
	// открытие, как у товара. Отдельный action, как `video_view` у видео,
	// понадобится только для дочитывания — там это будет другая величина.
	"article": true,
	// order (миграция 012) — только с action `order_created`. Заказ отдельная
	// сущность: у него свой id и своя сумма, а раскладывать его по товарам на
	// приёме значило бы решать за будущие отчёты, какая позиция главная.
	"order": true,
	// app / screen (миграция 015) — события уровня приложения, у которых нет
	// сущности: запуск, конец сессии, открытие экрана. Сущность синтетическая:
	// у 'app' entity_id всегда 0 (объект ровно один), у 'screen' — id из
	// закрытого словаря продюсера. Ради этого их и завели через events, а не
	// отдельной таблицей: unique_daily начинает считать DAU и уникальных на
	// экран тем же проходом, без единой новой строки в rollup.
	"app":    true,
	"screen": true,
}

var AllowedActions = map[string]bool{
	"view":       true,
	"video_view": true,
	// impression (миграция 007) — «карточка появилась на экране». Отдельно от
	// view: показ это знаменатель, открытие — числитель, и смысл ровно в их
	// отношении. Специфика (count, visible_ms) едет в attributes.
	"impression": true,
	// article_read (миграция 008) — дочитывание статьи. Отдельно от view: тот
	// считает открытия, этот — сколько текста прочитано. Доля прочитанного
	// лежит в Engagement, как доля досмотра у видео.
	"article_read":     true,
	"contacts_click":   true,
	"favorite_added":   true,
	"favorite_removed": true,
	"add_to_cart":      true,
	"remove_from_cart": true,
	// share (миграция 014) — поделились сущностью. Одно действие на все
	// entity_type: канал (мессенджер/копирование ссылки/системный шэринг) едет
	// в Attributes, как contact_method у contacts_click, а не отдельным action.
	"share": true,
	// Оформление заказа (миграция 012). Два события, потому что мерить надо
	// разрыв между ними: сколько начатых оформлений не стало заказами. Успех и
	// так лежит в orders.orders — аналитике он нужен только ради source.
	"checkout_started": true,
	"order_created":    true,
	// Жизненный цикл приложения (миграция 015). app_open — числитель DAU/MAU,
	// session_end несёт длительность в attributes.duration_ms (отдельным
	// событием, потому что в момент запуска она ещё не известна, а агрегат
	// умеет только доливаться), screen_view — открытие экрана. Отдельно от
	// 'view': тот означает «открыта карточка сущности» и живёт в
	// view_daily.views, где смешивать его с экранами нельзя.
	"app_open":    true,
	"session_end": true,
	"screen_view": true,
}

// Event — событие взаимодействия с сущностью.
//
// Покрывает все типы: просмотр (view), досмотр видео (video_view), показ
// карточки на экране (impression), клик по контактам, избранное, корзина.
//
// Идентичность зрителя: DeviceID (id установки приложения, шлётся всегда) и
// UserID (только для авторизованных).
//
// Контекст: Source — сквозная точка входа, отдельной колонкой, по ней строятся
// воронки; Attributes — специфика конкретного action, JSONB. В Attributes
// только невыводимые факты события: атрибуты сущности, которые смотрятся по
// EntityID (цена, название, категория), там не хранятся никогда.
//
// Антинакрутка (заполняется только для video_view): Counted — вердикт
// продюсера, Weight — доверие к зрителю, Engagement — доля досмотра. Считаются
// в api-server, здесь только сохраняются: у воркера нет ни сессии зрителя, ни
// его состояния в Redis.
type Event struct {
	EntityType string
	EntityID   int64
	OccurredAt time.Time
	Action     string
	DeviceID   pgtype.UUID
	UserID     *int64
	Source     *string

	// Attributes — разобранный JSON-объект: нужен для дневного агрегата видео
	// (watched_ms, completed). Числа разбираются как json.Number, чтобы
	// отличить целое от дробного — см. AttrInt.
	Attributes map[string]any
	// AttributesRaw — исходная строка, ровно её и пишем в JSONB. Пересобирать
	// JSON из map незачем: PostgreSQL всё равно нормализует значение сам.
	AttributesRaw *string

	EventID    pgtype.UUID
	Counted    bool
	Weight     float64
	Engagement float64

	// IsTest — событие нагрузочного теста (k6, заголовок X-Load-Test →
	// api-server/app/utils/client_meta.py → attributes.is_load_test).
	// Читается из Attributes, а не отдельного поля стрима: тот же путь, что у
	// platform/city_id, и продюсеру не нужен новый контракт ради одного бита.
	// Сырьё сохраняется всегда (см. persistEvents) — воркер лишь не пускает
	// такие события в дневные агрегаты, чтобы нагрузочный прогон не портил
	// прод-дашборды, но throughput приёма можно проверить по events напрямую.
	IsTest bool
}

// FromFields разбирает поля записи стрима.
//
// entityType приходит из имени стрима; для payload-стримов
// (contacts_click/favorite/cart) он пустой и читается из полей записи.
//
// Возвращает ошибку на битой записи — вызывающий её ack-ает, чтобы мусор не
// блокировал группу.
func FromFields(entityType string, fields map[string]string) (Event, error) {
	if entityType == "" {
		entityType = strings.TrimSpace(fields["entity_type"])
	}
	if !AllowedEntityTypes[entityType] {
		return Event{}, fmt.Errorf("entity_type неизвестен или отсутствует: %q", entityType)
	}

	rawEntityID := strings.TrimSpace(fields["entity_id"])
	if rawEntityID == "" {
		return Event{}, fmt.Errorf("entity_id отсутствует")
	}
	entityID, err := strconv.ParseInt(rawEntityID, 10, 64)
	if err != nil {
		return Event{}, fmt.Errorf("entity_id не число: %q", rawEntityID)
	}

	deviceID, err := parseUUID(fields["device_id"])
	if err != nil {
		return Event{}, fmt.Errorf("device_id не UUID: %w", err)
	}
	eventID, err := parseUUID(fields["event_id"])
	if err != nil {
		return Event{}, fmt.Errorf("event_id не UUID: %w", err)
	}

	var userID *int64
	if raw := strings.TrimSpace(fields["user_id"]); raw != "" {
		v, convErr := strconv.ParseInt(raw, 10, 64)
		if convErr != nil {
			return Event{}, fmt.Errorf("user_id не число: %q", raw)
		}
		userID = &v
	}

	action := strings.TrimSpace(fields["action"])
	if action == "" {
		action = "view"
	}
	if !AllowedActions[action] {
		return Event{}, fmt.Errorf("action неизвестен: %q", action)
	}

	var source *string
	if raw := strings.TrimSpace(fields["source"]); raw != "" {
		source = &raw
	}

	attrs, attrsRaw := parseAttributes(fields["attributes"])

	return Event{
		IsTest:        AttrBool(attrs, "is_load_test"),
		EntityType:    entityType,
		EntityID:      entityID,
		OccurredAt:    parseTS(fields["ts"]),
		Action:        action,
		DeviceID:      deviceID,
		UserID:        userID,
		Source:        source,
		Attributes:    attrs,
		AttributesRaw: attrsRaw,
		EventID:       eventID,
		Counted:       parseCounted(fields["counted"]),
		Weight:        parseWeight(fields["weight"]),
		Engagement:    parseWeight(fields["engagement"]),
	}, nil
}

// parseUUID: пусто → NULL; иначе значение обязано быть UUID, иначе запись битая.
func parseUUID(raw string) (pgtype.UUID, error) {
	var u pgtype.UUID
	raw = strings.TrimSpace(raw)
	if raw == "" {
		return u, nil
	}
	if err := u.Scan(raw); err != nil {
		return pgtype.UUID{}, err
	}
	return u, nil
}

// parseCounted: counted — "0"/"1" строкой. Отсутствует → true.
//
// Отсутствие поля означает продюсера, который про антинакрутку не знает (старые
// сборки, события не-видео), — такие события зачитываются как раньше. Явное "0"
// от нового продюсера — вердикт «не считать».
func parseCounted(raw string) bool {
	return strings.TrimSpace(raw) != "0"
}

// parseWeight: weight/engagement — float строкой, зажимается в [0, 1]. Мусор → 1.
//
// Кламп, а не доверие: вес прямо умножается на вклад в ранжирующий счётчик, и
// битое (или подделанное на транспорте) значение не должно превращаться в
// множитель 1000.
func parseWeight(raw string) float64 {
	v, err := strconv.ParseFloat(strings.TrimSpace(raw), 64)
	if err != nil {
		return 1
	}
	return min(1, max(0, v))
}

// parseTS: ts — Unix-время в миллисекундах. Пусто/мусор → now().
func parseTS(raw string) time.Time {
	if ms, err := strconv.ParseInt(strings.TrimSpace(raw), 10, 64); err == nil {
		return time.UnixMilli(ms).UTC()
	}
	return time.Now().UTC()
}

// parseAttributes: JSON-объект строкой. Пусто/не-объект/пустой объект/мусор → NULL.
//
// Битый JSON не валит событие: контекст необязателен, теряем только его.
//
// UseNumber, а не разбор в float64: у Python числа из JSON бывают int и float, и
// от этого зависит дневной агрегат (watched_ms дробным не бывает — см. AttrInt).
// Разобрав всё во float64, мы потеряли бы саму возможность отличить 3000 от 3000.0.
func parseAttributes(raw string) (map[string]any, *string) {
	raw = strings.TrimSpace(raw)
	if raw == "" {
		return nil, nil
	}
	dec := json.NewDecoder(strings.NewReader(raw))
	dec.UseNumber()
	var parsed any
	if err := dec.Decode(&parsed); err != nil {
		return nil, nil
	}
	obj, ok := parsed.(map[string]any)
	if !ok || len(obj) == 0 {
		return nil, nil
	}
	return obj, &raw
}

// AttrInt — целое из attributes; отсутствует/не целое → 0.
//
// attributes приходит из стрима и по контракту может быть каким угодно: агрегат
// не должен падать из-за одного кривого события. Дробное значение отбрасывается,
// а не округляется: watched_ms дробным не бывает, и «3000.5» — признак того, что
// поле прислал не тот продюсер, за которого себя выдаёт.
func AttrInt(attrs map[string]any, key string) int64 {
	if attrs == nil {
		return 0
	}
	num, ok := attrs[key].(json.Number)
	if !ok {
		return 0
	}
	v, err := strconv.ParseInt(num.String(), 10, 64)
	if err != nil {
		return 0
	}
	return v
}

// AttrStr — строка из attributes; отсутствует, пустая или другого типа → "".
//
// Число к строке НЕ приводится намеренно, с одним исключением ниже. Значения
// этой функции уходят в первичный ключ breakdown_daily, и «12» из числа и «12»
// из строки должны были бы попасть в одну строку агрегата — но продюсер, у
// которого поле уехало не тем типом, скорее всего сломан и в остальном тоже.
//
// Исключение — json.Number: city_id продюсер кладёт целым числом, и требовать
// от него строку значило бы просить писать в JSONB число как текст ради
// удобства этой функции.
//
// Обрезка по maxAttrLen — защита в глубину. Длину значения ограничивает
// продюсер (app/utils/client_meta.py, 32 символа), но здесь оно попадает в
// вечную таблицу, и полагаться в этом на другую сторону не стоит.
func AttrStr(attrs map[string]any, key string) string {
	if attrs == nil {
		return ""
	}
	var s string
	switch v := attrs[key].(type) {
	case string:
		s = strings.TrimSpace(v)
	case json.Number:
		s = v.String()
	default:
		return ""
	}
	if len(s) > maxAttrLen {
		s = s[:maxAttrLen]
	}
	return s
}

// maxAttrLen — потолок длины значения, уезжающего в ключ агрегата.
const maxAttrLen = 32

// AttrBool — истинность значения по правилам Python bool(): false у отсутствия,
// null, false, нуля и пустой строки.
func AttrBool(attrs map[string]any, key string) bool {
	if attrs == nil {
		return false
	}
	switch v := attrs[key].(type) {
	case bool:
		return v
	case json.Number:
		f, err := strconv.ParseFloat(v.String(), 64)
		return err == nil && f != 0
	case string:
		return v != ""
	default:
		return false
	}
}
