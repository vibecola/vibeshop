//go:build integration

package rollup

// Интеграционный тест аудиторного прохода на живом Postgres.
//
// Запуск: применить миграции (cmd/migrate) к пустой БД и
//
//	ANALYTICS_TEST_DSN='host=127.0.0.1 port=5432 user=... dbname=analytics' \
//	  go test -tags integration ./internal/rollup/ -run Integration -v
//
// Без тега не собирается: обычный `go test ./...` живой базы не требует.
// Таблицы events/app_activity/online_* чистятся перед прогоном, поэтому БД
// должна быть тестовой.

import (
	"context"
	"os"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
)

func integrationPool(t *testing.T) *pgxpool.Pool {
	t.Helper()
	dsn := os.Getenv("ANALYTICS_TEST_DSN")
	if dsn == "" {
		t.Skip("ANALYTICS_TEST_DSN не задан")
	}
	pool, err := pgxpool.New(context.Background(), dsn)
	if err != nil {
		t.Fatalf("пул: %v", err)
	}
	t.Cleanup(pool.Close)
	return pool
}

func mustExec(t *testing.T, pool *pgxpool.Pool, sql string, args ...any) {
	t.Helper()
	if _, err := pool.Exec(context.Background(), sql, args...); err != nil {
		t.Fatalf("%s: %v", sql, err)
	}
}

// Один день в сентябре: устройство A живёт пингами 10:00–10:05 (события —
// ни одного), устройство B шлёт события в 10:02 и 10:03 и пингует в 11:00 (новая
// сессия: пауза больше получаса), устройство C — нагрузочное и в счёт не идёт.
func TestOnlineRangeIntegration(t *testing.T) {
	pool := integrationPool(t)
	ctx := context.Background()

	for _, table := range []string{"events", "app_activity", "online_hourly", "online_hourly_by",
		"online_daily", "online_daily_by", "online_daily_sessions"} {
		mustExec(t, pool, "DELETE FROM "+table)
	}

	day := time.Date(2026, 9, 15, 0, 0, 0, 0, time.UTC) // МСК 03:00; сутки 15 сентября
	at := func(h, m int) time.Time { return day.Add(time.Duration(h)*time.Hour + time.Duration(m)*time.Minute) }

	for m := 0; m <= 5; m++ {
		mustExec(t, pool, `INSERT INTO app_activity (device_id, minute, account_id, platform, city_id, app_version)
			VALUES ('aaaaaaaa-0000-0000-0000-000000000001', $1, 42, 'android', '7', '2.7.0')`, at(10, m))
	}
	mustExec(t, pool, `INSERT INTO app_activity (device_id, minute, platform, is_test)
		VALUES ('cccccccc-0000-0000-0000-000000000003', $1, 'ios', true)`, at(10, 1))
	mustExec(t, pool, `INSERT INTO app_activity (device_id, minute, platform)
		VALUES ('bbbbbbbb-0000-0000-0000-000000000002', $1, 'ios')`, at(11, 0))
	for _, m := range []int{2, 3} {
		mustExec(t, pool, `INSERT INTO events (entity_type, entity_id, device_id, occurred_at, action, source, attributes)
			VALUES ('product', 1, 'bbbbbbbb-0000-0000-0000-000000000002', $1, 'view', 'feed',
			        '{"platform":"ios","city_id":"7","account_id":"7"}'::jsonb)`, at(10, m))
	}

	if _, err := OnlineRange(ctx, pool, at(9, 0), at(12, 0), DefaultOnlineWindow); err != nil {
		t.Fatalf("OnlineRange: %v", err)
	}

	var devices, accounts, events, activeMinutes, sessions, sessionSeconds, median int64
	var peak *int64
	if err := pool.QueryRow(ctx, `SELECT devices, accounts, events, active_minutes, sessions,
			session_seconds, session_median_seconds, peak_concurrent FROM online_daily WHERE day = '2026-09-15'`).
		Scan(&devices, &accounts, &events, &activeMinutes, &sessions, &sessionSeconds, &median, &peak); err != nil {
		t.Fatalf("online_daily: %v", err)
	}
	if devices != 2 {
		t.Errorf("devices = %d, ожидалось 2 (нагрузочное не в счёт)", devices)
	}
	if accounts != 2 {
		t.Errorf("accounts = %d, ожидалось 2 (42 из пинга и 7 из события)", accounts)
	}
	if events != 2 {
		t.Errorf("events = %d, ожидалось 2 — пинги событиями не считаются", events)
	}
	// A: 6 минут, B: 10:02, 10:03, 11:00 — 3 минуты.
	if activeMinutes != 9 {
		t.Errorf("active_minutes = %d, ожидалось 9", activeMinutes)
	}
	// A: одна сессия 10:00–10:05 (6 минут). B: 10:02–10:03 (2 минуты) и 11:00 (1 минута).
	if sessions != 3 {
		t.Errorf("sessions = %d, ожидалось 3", sessions)
	}
	if sessionSeconds != (6+2+1)*60 {
		t.Errorf("session_seconds = %d, ожидалось %d", sessionSeconds, (6+2+1)*60)
	}
	if median != 120 {
		t.Errorf("медиана = %d, ожидалось 120", median)
	}
	if peak == nil || *peak != 2 {
		t.Errorf("пик = %v, ожидалось 2 (A и B в 10:02)", peak)
	}

	buckets := map[string]int64{}
	rows, err := pool.Query(ctx, `SELECT bucket, sessions FROM online_daily_sessions WHERE day = '2026-09-15'`)
	if err != nil {
		t.Fatalf("корзины: %v", err)
	}
	for rows.Next() {
		var b string
		var n int64
		if err := rows.Scan(&b, &n); err != nil {
			t.Fatal(err)
		}
		buckets[b] = n
	}
	rows.Close()
	if buckets["m1"] != 1 || buckets["m2_3"] != 1 || buckets["m4_10"] != 1 || buckets["m11_30"] != 0 || buckets["m31_plus"] != 0 {
		t.Errorf("корзины = %v", buckets)
	}

	var hourDevices, hourMinutes int64
	if err := pool.QueryRow(ctx, `SELECT devices, active_minutes FROM online_hourly WHERE hour = $1`, at(10, 0)).
		Scan(&hourDevices, &hourMinutes); err != nil {
		t.Fatalf("online_hourly: %v", err)
	}
	if hourDevices != 2 || hourMinutes != 8 {
		t.Errorf("час 10:00: devices=%d minutes=%d, ожидалось 2 и 8", hourDevices, hourMinutes)
	}

	var platformRows int64
	if err := pool.QueryRow(ctx, `SELECT count(*) FROM online_daily_by WHERE day = '2026-09-15' AND dimension = 'platform'`).
		Scan(&platformRows); err != nil {
		t.Fatal(err)
	}
	if platformRows != 2 {
		t.Errorf("разрез платформ: %d строк, ожидалось 2 (android, ios)", platformRows)
	}

	var d7 *int64
	if err := pool.QueryRow(ctx, `SELECT devices_7d FROM online_daily WHERE day = '2026-09-15'`).Scan(&d7); err != nil {
		t.Fatal(err)
	}
	// Сырьё начинается в этот же день — на семь суток назад его нет, WAU честно NULL.
	if d7 != nil {
		t.Errorf("devices_7d = %d, ожидался NULL: сырья на неделю назад нет", *d7)
	}
}
