// Package clicks — модель перехода по партнёрской ссылке компании, прочитанной
// из Redis Stream `analytics:app_click`.
//
// Рядом с installs, а не внутри него: установка приезжает от AppMetrica и
// говорит о результате, переход фиксируем мы сами на редиректе `/r/{ref}` и он
// говорит о попытке. Общего у них ровно столько же, сколько у любых двух
// очередей, — транспорт и партнёрская ссылка в основании.
package clicks

import (
	"strconv"
	"strings"
	"time"
)

// Потолки длины. Ограничивает их и api-server, но здесь значения попадают в
// таблицу без срока хранения, и полагаться в этом на другую сторону не стоит.
//
// user_agent длиннее прочих намеренно: заголовок бывает длинным у настоящих
// браузеров (мобильные WebView дописывают версию приложения), а обрезанный по
// общему потолку UA перестаёт отличать бота от человека — то единственное, ради
// чего он и хранится.
const (
	maxUIDLen       = 64
	maxNameLen      = 255
	maxPlatformLen  = 16
	maxUserAgentLen = 512
)

// Click — переход по партнёрской ссылке.
//
// CompanyID указателем: токен ссылки может не разрешиться (компанию удалили,
// ссылку исказили), и переход всё равно записывается — он состоялся. В отчёте
// такие строки собираются в ту же корзину «Без компании», что и установки.
//
// ClickUID — ключ дедупликации перечитанного pending, а не идентификатор
// человека: он выдаётся на обработку запроса и живёт ровно до записи.
//
// Platform — что решил роут `/r/` по User-Agent (ios | android | desktop).
// Хранится отдельно от UserAgent, потому что по нему агрегируют, а по UA —
// разбирают.
type Click struct {
	ClickUID    string
	CompanyID   *int64
	CompanyName string
	Platform    string
	UserAgent   string
	ClickedAt   time.Time
	ReceivedAt  time.Time
}

// FromFields разбирает запись стрима.
//
// Обязательных полей нет вовсе, и в этом отличие от installs.FromFields: у
// установки без device_id не остаётся смысла, а переход и без платформы, и без
// компании отвечает на свой единственный вопрос — «по ссылке пришли». Ошибку
// возвращать здесь не из-за чего, но сигнатура сохранена общей с установками:
// ветка воркера у них одинаковой формы.
func FromFields(fields map[string]string) (Click, error) {
	received := parseUnixMs(fields["received_ts"])
	c := Click{
		ClickUID:    clip(fields["click_uid"], maxUIDLen),
		CompanyName: clip(fields["company_name"], maxNameLen),
		Platform:    clip(fields["platform"], maxPlatformLen),
		UserAgent:   clip(fields["user_agent"], maxUserAgentLen),
		// clicked_ts — миллисекунды, проставленные роутом `/r/` в момент
		// перехода. Их и received_ts разделяет очередь: пустое или битое
		// значение означает время получения, то есть задержка схлопывается в
		// ноль — «не знаем», а не «доставили мгновенно».
		ClickedAt:  parseUnixMsOr(fields["clicked_ts"], received),
		ReceivedAt: received,
	}

	if raw := strings.TrimSpace(fields["company_id"]); raw != "" {
		id, err := strconv.ParseInt(raw, 10, 64)
		if err == nil && id > 0 {
			c.CompanyID = &id
		}
		// Мусор вместо числа — строка без компании, как и отсутствие поля:
		// переход состоялся, и терять его из-за неразобранного id незачем.
	}
	return c, nil
}

// HasCompany — разрешился ли токен ссылки. Нужен вызывающему для лога.
func (c Click) HasCompany() bool { return c.CompanyID != nil }

func clip(raw string, maxLen int) string {
	s := strings.TrimSpace(raw)
	if len(s) > maxLen {
		s = s[:maxLen]
	}
	return s
}

func parseUnixMs(raw string) time.Time {
	return parseUnixMsOr(raw, time.Now().UTC())
}

func parseUnixMsOr(raw string, fallback time.Time) time.Time {
	if ms, err := strconv.ParseInt(strings.TrimSpace(raw), 10, 64); err == nil && ms > 0 {
		return time.UnixMilli(ms).UTC()
	}
	return fallback
}
