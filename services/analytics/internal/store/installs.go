// Установки приложения (миграция 022) — отдельный путь записи, рядом с
// событиями, но не через них.
//
// В HandleBatch не встроено намеренно: у установки нет ни entity_type, ни
// action, ни дневного агрегата, в который её следовало бы долить. Общей у двух
// путей остаётся только транзакция на пачку одного стрима — «либо всё, либо
// ничего», иначе неудавшаяся запись не ack-ается и перечитывается как pending.
package store

import (
	"context"
	"fmt"
	"time"

	"github.com/buildshop/analytics/internal/installs"
)

const insertInstallsSQL = `
INSERT INTO app_installs
    (company_id, company_name, device_id, click_id, transaction_id, os,
     device_model, match_type, clicked_at, installed_at, received_at)
SELECT * FROM unnest(
    $1::bigint[], $2::text[], $3::text[], $4::text[], $5::text[], $6::text[],
    $7::text[], $8::text[], $9::timestamptz[], $10::timestamptz[],
    $11::timestamptz[]
)
ON CONFLICT DO NOTHING`

// HandleInstalls пишет пачку установок в одной транзакции.
//
// ON CONFLICT DO NOTHING — дедупликация ретраев AppMetrica: она повторяет
// postback, пока не получит 200, и без ключа одна установка посчиталась бы
// столько раз, сколько было попыток.
//
// БЕЗ указания цели конфликта, и это не небрежность. Ключей дедупликации два
// (миграция 024): transaction_id для всего, что приходит сейчас, и click_id для
// строк, записанных до неё, — а ON CONFLICT принимает ровно одну цель. Гасить
// же надо конфликт по любому из двух индексов. Цена решения: под DO NOTHING без
// цели попадает и первичный ключ, но он BIGSERIAL и конфликтовать ему не с чем.
//
// RETURNING здесь, в отличие от persistEvents, не нужен: дневного агрегата у
// установок нет, и знать, что именно оказалось дублем, некому.
func (s *Store) HandleInstalls(ctx context.Context, items []installs.Install) error {
	if len(items) == 0 {
		return nil
	}
	items = dedupeByKeys(items)

	n := len(items)
	companyIDs := make([]*int64, n)
	companyNames := make([]*string, n)
	deviceIDs := make([]string, n)
	clickIDs := make([]*string, n)
	txIDs := make([]*string, n)
	oses := make([]*string, n)
	models := make([]*string, n)
	matchTypes := make([]*string, n)
	clickedAt := make([]*time.Time, n)
	installedAt := make([]time.Time, n)
	receivedAt := make([]time.Time, n)

	for i, it := range items {
		companyIDs[i] = it.CompanyID
		companyNames[i] = nullable(it.CompanyName)
		deviceIDs[i] = it.DeviceID
		// Пустой click_id обязан лечь NULL'ом, а не пустой строкой: в
		// уникальном индексе пустая строка равна сама себе, и вторая установка
		// без клика затёрлась бы как дубль первой.
		clickIDs[i] = nullable(it.ClickID)
		// Ровно та же причина, что у click_id: пустая строка в уникальном
		// индексе равна сама себе, и вторая установка без transaction_id
		// затёрлась бы как дубль первой.
		txIDs[i] = nullable(it.TransactionID)
		oses[i] = nullable(it.OS)
		models[i] = nullable(it.DeviceModel)
		matchTypes[i] = nullable(it.MatchType)
		clickedAt[i] = it.ClickedAt
		installedAt[i] = it.InstalledAt
		receivedAt[i] = it.ReceivedAt
	}

	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return fmt.Errorf("не удалось начать транзакцию: %w", err)
	}
	defer func() { _ = tx.Rollback(ctx) }()

	if _, err := tx.Exec(ctx, insertInstallsSQL,
		companyIDs, companyNames, deviceIDs, clickIDs, txIDs,
		oses, models, matchTypes, clickedAt, installedAt, receivedAt); err != nil {
		return fmt.Errorf("запись установок: %w", err)
	}
	if err := tx.Commit(ctx); err != nil {
		return fmt.Errorf("commit: %w", err)
	}
	return nil
}

// dedupeByKeys оставляет по одной установке на каждый ключ внутри пачки.
//
// Ровно та же причина, что у dedupeByEventID: ON CONFLICT DO NOTHING внутри
// ОДНОГО statement'а не защищает от двух одинаковых строк в самой пачке —
// PostgreSQL отвергает такую вставку целиком («ON CONFLICT DO UPDATE command
// cannot affect row a second time» у DO UPDATE, а у DO NOTHING второй строки
// просто нет, но сама пачка при этом уже собрана). Два постбэка одной установки
// в одном чтении стрима — обычное дело: AppMetrica ретраит быстро.
//
// Ключей два, и проверяются оба независимо: строка отбрасывается, если её
// transaction_id ИЛИ её click_id уже встречались в пачке. Считать ключом только
// первый непустой было бы неверно — ретрай несёт оба, и достаточно совпадения
// по любому, чтобы это была та же установка.
//
// Установки, у которых пусты оба, не схлопываются: ключа, по которому две
// разные установки можно было бы объявить одной, у них нет.
func dedupeByKeys(items []installs.Install) []installs.Install {
	seenTx := make(map[string]bool, len(items))
	seenClick := make(map[string]bool, len(items))
	out := items[:0:0]
	for _, it := range items {
		if it.TransactionID != "" && seenTx[it.TransactionID] {
			continue
		}
		if it.ClickID != "" && seenClick[it.ClickID] {
			continue
		}
		if it.TransactionID != "" {
			seenTx[it.TransactionID] = true
		}
		if it.ClickID != "" {
			seenClick[it.ClickID] = true
		}
		out = append(out, it)
	}
	return out
}

// nullable — пустая строка как NULL. Отсутствие значения и пустая строка это
// одно и то же («макрос не разрешился»), и хранить их по-разному значило бы
// заводить два написания одного факта.
func nullable(v string) *string {
	if v == "" {
		return nil
	}
	return &v
}
