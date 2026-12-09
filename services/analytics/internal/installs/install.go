// Package installs — модель установки приложения, прочитанной из Redis Stream
// `analytics:app_install`.
//
// Отдельно от internal/events намеренно: это не событие взаимодействия с
// сущностью, а запись о факте, пришедшая из ЧУЖОГО сервиса (postback
// AppMetrica через api-server). У неё другая идентичность устройства, свой ключ
// дедупликации и своя таблица без партиций и срока хранения — см. миграцию 022.
package installs

import (
	"fmt"
	"strconv"
	"strings"
	"time"
)

// Потолки длины полей. Значения приходят из чужого сервиса через строку
// запроса; ограничивает их и api-server, но здесь они попадают в таблицу,
// которая живёт вечно, и полагаться в этом на другую сторону не стоит.
const (
	maxDeviceIDLen  = 128
	maxClickIDLen   = 128
	maxNameLen      = 255
	maxOSLen        = 32
	maxModelLen     = 128
	maxMatchTypeLen = 32
	maxTxIDLen      = 128
)

// Install — установка приложения по партнёрской ссылке.
//
// CompanyID указателем: макрос в ссылке может не разрешиться, и постбэк без
// внятного company_id всё равно записывается — потерять факт установки хуже,
// чем не знать её источник.
//
// ClickID — ключ дедупликации ретраев AppMetrica (частичный unique в БД).
// Пустой означает «дедуплицировать нечем», а не ошибку.
//
// MatchType — системный макрос AppMetrica {match_type} (referrer | fingerprint
// | identifier): чем атрибуция была сделана. Не связан с ClickID напрямую —
// на Android атрибуция через install referrer не создаёт объекта клика, так
// что MatchType == "referrer" при пустом ClickID штатное состояние.
//
// TransactionID — макрос {transaction_id}, идентификатор наступления установки.
// Основной ключ дедупликации ретраев (миграция 024): у ретраев одной установки
// он совпадает, у двух разных установок различается, и в отличие от ClickID он
// приходит всегда — в том числе на Android, где ClickID пуст по устройству
// Install Referrer, а не по ошибке.
//
// ClickedAt — макрос {click_timestamp}. Указателем: на referrer-пути клика нет
// вовсе, и «клика не было» это не «клик в эпоху Unix». Вместе с InstalledAt
// даёт окно, за которое атрибуция была засчитана; аномально длинное окно на
// iOS — первый признак, что вероятностный матчинг подобрал чужой клик.
type Install struct {
	CompanyID     *int64
	CompanyName   string
	DeviceID      string
	ClickID       string
	TransactionID string
	OS            string
	DeviceModel   string
	MatchType     string
	ClickedAt     *time.Time
	InstalledAt   time.Time
	ReceivedAt    time.Time
}

// FromFields разбирает запись стрима.
//
// Единственное обязательное поле — device_id: без него строка не отвечает даже
// на вопрос «кто установил», ради которого таблица и заведена. Всё остальное
// необязательно и при отсутствии остаётся пустым.
func FromFields(fields map[string]string) (Install, error) {
	deviceID := clip(fields["device_id"], maxDeviceIDLen)
	if deviceID == "" {
		return Install{}, fmt.Errorf("device_id отсутствует")
	}

	received := parseUnixMs(fields["received_ts"])
	inst := Install{
		CompanyName:   clip(fields["company_name"], maxNameLen),
		DeviceID:      deviceID,
		ClickID:       clip(fields["click_id"], maxClickIDLen),
		TransactionID: clip(fields["transaction_id"], maxTxIDLen),
		OS:            clip(fields["os"], maxOSLen),
		DeviceModel:   clip(fields["model"], maxModelLen),
		MatchType:     clip(fields["match_type"], maxMatchTypeLen),
		// click_ts — секунды Unix из макроса {click_timestamp}. Пусто или мусор
		// означает «клика не было» (referrer-путь) либо «не разобрали», и то и
		// другое — NULL: подставить сюда время установки значило бы нарисовать
		// нулевое окно атрибуции там, где его не измеряли.
		ClickedAt: parseUnixSecondsPtr(fields["click_ts"]),
		// install_ts — секунды Unix из макроса AppMetrica. Мусор или отсутствие
		// означает время получения: постбэк доехал, установка была, и терять её
		// из-за неразрешившегося макроса нельзя. Разница installed_at и
		// received_at при этом схлопывается в ноль — то есть «задержки доставки
		// не знаем», а не «доставили мгновенно».
		InstalledAt: parseUnixSeconds(fields["install_ts"], received),
		ReceivedAt:  received,
	}

	if raw := strings.TrimSpace(fields["company_id"]); raw != "" {
		id, err := strconv.ParseInt(raw, 10, 64)
		if err != nil || id <= 0 {
			// Не ошибка записи: строка сохраняется без компании, а в отчёте
			// попадает в отдельную корзину. api-server такие значения не
			// пропускает вовсе, так что сюда это доедет разве что от нового
			// продюсера — и должно быть видно в логе, а не молча.
			return inst, nil
		}
		inst.CompanyID = &id
	}
	return inst, nil
}

// HasCompany — разрешился ли company_id. Нужен вызывающему для лога: сама по
// себе установка без компании валидна.
func (i Install) HasCompany() bool { return i.CompanyID != nil }

func clip(raw string, maxLen int) string {
	s := strings.TrimSpace(raw)
	if len(s) > maxLen {
		s = s[:maxLen]
	}
	return s
}

func parseUnixMs(raw string) time.Time {
	if ms, err := strconv.ParseInt(strings.TrimSpace(raw), 10, 64); err == nil && ms > 0 {
		return time.UnixMilli(ms).UTC()
	}
	return time.Now().UTC()
}

// parseUnixSecondsPtr — то же, что parseUnixSeconds, но без запасного значения:
// отсутствие времени здесь осмысленный факт, а не повод чем-то его заменить.
func parseUnixSecondsPtr(raw string) *time.Time {
	sec, err := strconv.ParseInt(strings.TrimSpace(raw), 10, 64)
	if err != nil || sec <= 0 {
		return nil
	}
	t := time.Unix(sec, 0).UTC()
	return &t
}

func parseUnixSeconds(raw string, fallback time.Time) time.Time {
	sec, err := strconv.ParseInt(strings.TrimSpace(raw), 10, 64)
	if err != nil || sec <= 0 {
		return fallback
	}
	return time.Unix(sec, 0).UTC()
}
