// Переходы по партнёрским ссылкам (миграция 025) — третий путь записи, рядом с
// событиями и установками.
//
// Отдельно от HandleInstalls, хотя таблицы соседние: у перехода нет ни
// устройства, ни атрибуции, ни ключей дедупликации AppMetrica, а есть
// User-Agent, которого нет у установки. Общая у них только партнёрская ссылка
// в основании — этого мало, чтобы делить строку.
package store

import (
	"context"
	"fmt"
	"time"

	"github.com/buildshop/analytics/internal/clicks"
)

const insertClicksSQL = `
INSERT INTO app_clicks
    (click_uid, company_id, company_name, platform, user_agent, clicked_at,
     received_at)
SELECT * FROM unnest(
    $1::text[], $2::bigint[], $3::text[], $4::text[], $5::text[],
    $6::timestamptz[], $7::timestamptz[]
)
ON CONFLICT DO NOTHING`

// HandleClicks пишет пачку переходов в одной транзакции.
//
// ON CONFLICT DO NOTHING гасит повтор после падения воркера между записью и
// XACK: перечитанный pending несёт те же click_uid. Без цели конфликта — по той
// же причине, что и у установок: указать можно одну, а гасить надо и первичный
// ключ, которому конфликтовать не с чем (BIGSERIAL).
func (s *Store) HandleClicks(ctx context.Context, items []clicks.Click) error {
	if len(items) == 0 {
		return nil
	}
	items = dedupeByUID(items)

	n := len(items)
	uids := make([]*string, n)
	companyIDs := make([]*int64, n)
	companyNames := make([]*string, n)
	platforms := make([]*string, n)
	userAgents := make([]*string, n)
	clickedAt := make([]time.Time, n)
	receivedAt := make([]time.Time, n)

	for i, it := range items {
		// Пустой uid обязан лечь NULL'ом: в уникальном индексе пустая строка
		// равна сама себе, и второй переход без ключа затёрся бы как дубль
		// первого — то есть отсутствие ключа съедало бы реальные переходы.
		uids[i] = nullable(it.ClickUID)
		companyIDs[i] = it.CompanyID
		companyNames[i] = nullable(it.CompanyName)
		platforms[i] = nullable(it.Platform)
		userAgents[i] = nullable(it.UserAgent)
		clickedAt[i] = it.ClickedAt
		receivedAt[i] = it.ReceivedAt
	}

	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return fmt.Errorf("не удалось начать транзакцию: %w", err)
	}
	defer func() { _ = tx.Rollback(ctx) }()

	if _, err := tx.Exec(ctx, insertClicksSQL,
		uids, companyIDs, companyNames, platforms, userAgents,
		clickedAt, receivedAt); err != nil {
		return fmt.Errorf("запись переходов: %w", err)
	}
	if err := tx.Commit(ctx); err != nil {
		return fmt.Errorf("commit: %w", err)
	}
	return nil
}

// dedupeByUID оставляет по одному переходу на click_uid внутри пачки: ON
// CONFLICT DO NOTHING не спасает от двух одинаковых строк в ОДНОМ statement'е
// (та же причина, что у dedupeByKeys и dedupeByEventID).
//
// Переходы без uid не схлопываются: ключа, по которому два разных перехода
// можно было бы объявить одним, у них нет, а двое с одного устройства подряд —
// это два перехода.
func dedupeByUID(items []clicks.Click) []clicks.Click {
	seen := make(map[string]bool, len(items))
	out := items[:0:0]
	for _, it := range items {
		if it.ClickUID != "" {
			if seen[it.ClickUID] {
				continue
			}
			seen[it.ClickUID] = true
		}
		out = append(out, it)
	}
	return out
}
