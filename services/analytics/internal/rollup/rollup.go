// Package rollup — периодический пересчёт агрегатов, которые нельзя доливать
// по одному событию.
//
// Сейчас такой один: уникальные зрители (unique_daily). Инкрементально
// COUNT(DISTINCT device_id) не ведётся — для этого нужно либо HLL-расширение в
// Postgres, либо хранить множество device_id на каждый (объект, день). Поэтому
// число считается запросом по сырью и перезаписывается.
//
// Ради него же существует срок хранения events: после удаления партиции
// пересчитать тот день будет нечем, и unique_daily остаётся единственным
// свидетельством охвата. Отсюда требование — таблица должна наполняться ДО
// того, как включено удаление, а окно пересчёта обязано быть меньше срока
// хранения.
package rollup

import (
	"context"
	"fmt"
	"log/slog"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/buildshop/analytics/internal/aggday"
)

// uniquesSQL — пересчёт уникальных за последние N дней.
//
// Идемпотентен: DO UPDATE ПЕРЕЗАПИСЫВАЕТ значение, а не прибавляет. Прибавление
// здесь было бы прямой ошибкой — повторный проход удвоил бы охват, а уникальные
// не складываются даже сами с собой.
//
// Окно в несколько дней, а не «вчера»: офлайн-очередь клиента доносит события с
// опозданием до суток, и день, посчитанный сразу после полуночи, к вечеру
// становится неполным.
//
// count(DISTINCT user_id) считает только не-NULL — авторизованных; аноним
// попадает лишь в devices, поэтому users <= devices всегда.
//
// Нижняя граница окна — местная полночь, а не current_date (полночь UTC). С
// миграции 013 день считается в поясе aggday.TZ, и current_date - N дал бы
// 03:00 по местному: самый старый день окна пересчитался бы без первых трёх
// часов и ПЕРЕЗАПИСАЛ бы этим верное значение. Для доливающих агрегатов такая
// ошибка была бы недостачей, здесь — прямой порчей уже посчитанного.
// accounts (миграция 019) считается из attributes->>'account_id', а не из
// колонки: мобильный аккаунт приходит из customer.oauth_accounts, а user_id
// хранит id из mydb — разные последовательности, слитые в одну колонку, дали бы
// одного несуществующего человека вместо двух разных. Отсюда же и третья
// колонка вместо переиспользования users.
//
// DISTINCT по тексту, без приведения к числу: считаются РАЗНЫЕ значения, а для
// этого форма не важна; приведение же уронило бы пересчёт на первом событии,
// где продюсер положил туда не число.
var uniquesSQL = fmt.Sprintf(`
INSERT INTO unique_daily (entity_type, entity_id, day, action,
                          devices, users, accounts, computed_at)
SELECT entity_type, entity_id, %[1]s, action,
       count(DISTINCT device_id), count(DISTINCT user_id),
       count(DISTINCT attributes ->> 'account_id'), now()
FROM events
WHERE occurred_at >= %[2]s AND NOT is_test
GROUP BY entity_type, entity_id, %[1]s, action
ON CONFLICT (entity_type, entity_id, day, action)
DO UPDATE SET
    devices     = EXCLUDED.devices,
    users       = EXCLUDED.users,
    accounts    = EXCLUDED.accounts,
    computed_at = EXCLUDED.computed_at`,
	aggday.Expr(""), aggday.MidnightDaysAgo("$1"))

// Uniques пересчитывает unique_daily за последние lookbackDays дней.
// Возвращает число затронутых строк.
func Uniques(ctx context.Context, pool *pgxpool.Pool, lookbackDays int) (int64, error) {
	if lookbackDays < 1 {
		return 0, fmt.Errorf("окно пересчёта должно быть не меньше суток, получено %d", lookbackDays)
	}
	tag, err := pool.Exec(ctx, uniquesSQL, lookbackDays)
	if err != nil {
		return 0, fmt.Errorf("пересчёт уникальных: %w", err)
	}
	return tag.RowsAffected(), nil
}

// Loop гоняет пересчёт по интервалу до отмены контекста; первый проход — сразу
// при старте, чтобы перезапуск воркера заодно закрывал пропущенное.
//
// Ошибка пересчёта не фатальна и не прерывает цикл: приём событий от неё не
// зависит, а неудачный проход повторится следующим — значения перезаписываются
// целиком, и «пропущенный» день догоняется, пока он в окне.
func Loop(ctx context.Context, pool *pgxpool.Pool, interval time.Duration, lookbackDays int, log *slog.Logger) {
	run := func() {
		started := time.Now()
		rows, err := Uniques(ctx, pool, lookbackDays)
		if err != nil {
			if ctx.Err() == nil {
				log.Error("пересчёт уникальных не удался", "error", err)
			}
			return
		}
		log.Info("уникальные пересчитаны",
			"rows", rows, "lookback_days", lookbackDays,
			"duration_ms", time.Since(started).Milliseconds())
	}

	run()
	ticker := time.NewTicker(interval)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			run()
		}
	}
}
