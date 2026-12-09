// Пинги присутствия (миграция 028) — четвёртый путь записи, рядом с событиями,
// установками и переходами.
//
// В events они не идут: пинг — не событие (нет сущности, действия и
// источника), и строка с entity_type='app' сломала бы инвариант «каждое
// событие висит на объекте». Своя таблица читается только аудиторным
// агрегатом и отчётом «сейчас», где объединяется с events.
package store

import (
	"context"
	"fmt"
	"time"

	"github.com/buildshop/analytics/internal/activity"
)

// ON CONFLICT DO NOTHING по первичному ключу (device_id, minute): повтор
// после падения воркера между записью и XACK несёт те же минуты. Обновлять
// account_id при конфликте незачем — api-server шлёт один пинг на минуту, и
// второй с другим аккаунтом в ту же минуту не приезжает.
const insertActivitySQL = `
INSERT INTO app_activity
    (device_id, minute, account_id, platform, city_id, app_version, is_test)
SELECT * FROM unnest(
    $1::text[], $2::timestamptz[], $3::bigint[], $4::text[], $5::text[],
    $6::text[], $7::boolean[]
)
ON CONFLICT (device_id, minute) DO NOTHING`

// HandleActivity пишет пачку пингов одним statement'ом.
func (s *Store) HandleActivity(ctx context.Context, items []activity.Ping) error {
	if len(items) == 0 {
		return nil
	}
	items = dedupeByDeviceMinute(items)

	n := len(items)
	deviceIDs := make([]string, n)
	minutes := make([]time.Time, n)
	accountIDs := make([]*int64, n)
	platforms := make([]*string, n)
	cityIDs := make([]*string, n)
	versions := make([]*string, n)
	isTest := make([]bool, n)

	for i, it := range items {
		deviceIDs[i] = it.DeviceID
		minutes[i] = it.Minute
		accountIDs[i] = it.AccountID
		platforms[i] = nullable(it.Platform)
		cityIDs[i] = nullable(it.CityID)
		versions[i] = nullable(it.AppVersion)
		isTest[i] = it.IsTest
	}

	if _, err := s.pool.Exec(ctx, insertActivitySQL,
		deviceIDs, minutes, accountIDs, platforms, cityIDs, versions, isTest); err != nil {
		return fmt.Errorf("запись пингов присутствия: %w", err)
	}
	return nil
}

// dedupeByDeviceMinute оставляет по одному пингу на (устройство, минута)
// внутри пачки: ON CONFLICT DO NOTHING не спасает от двух одинаковых ключей в
// ОДНОМ statement'е (та же причина, что у dedupeByKeys и dedupeByEventID).
// Побеждает первый с аккаунтом: «в эту минуту человек был в аккаунте» —
// факт, который не должен проиграть анонимному повтору.
func dedupeByDeviceMinute(items []activity.Ping) []activity.Ping {
	type key struct {
		device string
		minute time.Time
	}
	index := make(map[key]int, len(items))
	out := items[:0:0]
	for _, it := range items {
		k := key{it.DeviceID, it.Minute}
		if i, seen := index[k]; seen {
			if out[i].AccountID == nil && it.AccountID != nil {
				out[i].AccountID = it.AccountID
			}
			continue
		}
		index[k] = len(out)
		out = append(out, it)
	}
	return out
}
