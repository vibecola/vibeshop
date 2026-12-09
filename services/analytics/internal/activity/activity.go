// Пинги присутствия — записи стрима analytics:app_activity (миграция 028).
//
// Продюсер — api-server (services/app_activity.py): один пинг на устройство в
// минуту по заголовку X-Device-Id любого запроса приложения и по device_id из
// тела событий аналитики. Это не событие: у пинга нет сущности, действия и
// источника, и разбирается он своим пакетом, как установки и переходы, а не
// через events.FromFields.
//
// Поля: device_id (обязательно), ts (миллисекунды, время api-server),
// account_id (мобильный аккаунт, если запрос шёл с токеном), platform,
// city_id, app_version (свойства клиента из заголовков, уже нормализованные
// продюсером) и is_load_test (нагрузочный прогон, тег инструмента).
package activity

import (
	"fmt"
	"strconv"
	"strings"
	"time"
)

const (
	// Потолки те же, что у продюсера: device_id до 64 символов
	// (app_activity.MAX_DEVICE_ID_LEN), свойства клиента до 32
	// (client_meta.MAX_LEN). Обрезка здесь — страховка от чужого продюсера, а
	// не правило разбора.
	maxDeviceIDLen = 64
	maxMetaLen     = 32
)

// Ping — «устройство X было живо в минуту Y».
type Ping struct {
	DeviceID   string
	Minute     time.Time
	AccountID  *int64
	Platform   string
	CityID     string
	AppVersion string
	IsTest     bool
}

// FromFields разбирает запись стрима. Единственная причина отказа — нет
// device_id: без него пинг не про что.
func FromFields(fields map[string]string) (Ping, error) {
	deviceID := clip(fields["device_id"], maxDeviceIDLen)
	if deviceID == "" {
		return Ping{}, fmt.Errorf("device_id отсутствует")
	}

	p := Ping{
		DeviceID: deviceID,
		// Минута, а не момент: ключ таблицы (устройство, минута), и две
		// записи одной минуты (их не должно быть, но pending после рестарта
		// перечитывается) обязаны схлопнуться в одну строку.
		Minute:     parseUnixMs(fields["ts"]).Truncate(time.Minute),
		Platform:   clip(fields["platform"], maxMetaLen),
		CityID:     clip(fields["city_id"], maxMetaLen),
		AppVersion: clip(fields["app_version"], maxMetaLen),
		// Непустой тег уже истина — то же правило, что AttrBool у событий.
		IsTest: strings.TrimSpace(fields["is_load_test"]) != "",
	}

	if raw := strings.TrimSpace(fields["account_id"]); raw != "" {
		if id, err := strconv.ParseInt(raw, 10, 64); err == nil && id > 0 {
			p.AccountID = &id
		}
		// Мусор вместо числа — пинг без аккаунта: присутствие дороже того,
		// кто именно присутствовал.
	}
	return p, nil
}

func clip(raw string, maxLen int) string {
	s := strings.TrimSpace(raw)
	if len(s) > maxLen {
		s = s[:maxLen]
	}
	return s
}

// parseUnixMs — время продюсера; пустое или битое значение означает «сейчас»:
// пинг приезжает через очередь за секунды, и минута почти всегда та же.
func parseUnixMs(raw string) time.Time {
	if ms, err := strconv.ParseInt(strings.TrimSpace(raw), 10, 64); err == nil && ms > 0 {
		return time.UnixMilli(ms).UTC()
	}
	return time.Now().UTC()
}
