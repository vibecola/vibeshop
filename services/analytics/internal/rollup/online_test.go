package rollup

import (
	"context"
	"strings"
	"testing"
	"time"
)

// Проверяется только валидация параметров: всё остальное в Online — это
// запросы к базе, и тест на них без базы проверял бы обращение к пулу, а не
// пересчёт. Та же граница, что у normalize в internal/reports.

func TestOnlineRejectsNonPositiveLookback(t *testing.T) {
	if _, err := Online(context.Background(), nil, OnlineOptions{LookbackHours: 0}); err == nil {
		t.Fatal("нулевое окно пересчёта должно отвергаться до похода в БД")
	}
}

func TestOnlineRejectsWindowOverCap(t *testing.T) {
	_, err := Online(context.Background(), nil, OnlineOptions{
		LookbackHours: 3, Window: MaxOnlineWindow + time.Minute,
	})
	if err == nil {
		t.Fatal("окно онлайна больше потолка должно отвергаться")
	}
	if !strings.Contains(err.Error(), "потолка") {
		t.Errorf("ошибка должна называть потолок, получено: %v", err)
	}
}

func TestOnlineOptionsFillDefaultWindow(t *testing.T) {
	o := OnlineOptions{LookbackHours: 3}
	if err := o.normalize(); err != nil {
		t.Fatalf("окно по умолчанию должно подставляться: %v", err)
	}
	if o.Window != DefaultOnlineWindow {
		t.Errorf("окно по умолчанию: получено %s, ожидалось %s", o.Window, DefaultOnlineWindow)
	}
}

// Разрез по версии сборки живёт только в дневной таблице: мощность значения
// закрыть нечем, а почасовая гранулярность умножила бы это на двадцать четыре
// (тот же запрет, что в шапке миграции 018).
func TestHourlyBreakdownHasNoAppVersion(t *testing.T) {
	// Ищется измерение в кавычках: колонка app_version есть в объединённом
	// потоке у обоих запросов, а в разрез она должна попадать только у дневного.
	if strings.Contains(hourlyByInsertSQL, "('app_version',") {
		t.Error("почасовой разрез не должен содержать app_version")
	}
	if !strings.Contains(dailyByInsertSQL, "('app_version',") {
		t.Error("дневной разрез обязан содержать app_version")
	}
}

// Оба источника присутствия читаются каждым запросом аудитории: событие и
// пинг — одно и то же «устройство живо в эту минуту», и запрос, читающий
// только events, занизил бы аудиторию на всех, кто листает без карточек.
func TestOnlineQueriesReadBothSources(t *testing.T) {
	for name, sql := range map[string]string{
		"hourly":    hourlySQL,
		"hourly_by": hourlyByInsertSQL,
		"daily":     dailySQL,
		"daily_by":  dailyByInsertSQL,
		"minutes":   minutesSQL,
		"rolling":   rollingDevicesSQL,
		"sessions":  sessionsSQL,
	} {
		if !strings.Contains(sql, "FROM events") || !strings.Contains(sql, "FROM app_activity") {
			t.Errorf("запрос %s обязан читать и events, и app_activity", name)
		}
	}
}

// Корзины длительности — закрытый список, и столбцы запроса сессий идут в
// том же порядке: Scan раскладывает их по индексу.
func TestSessionBucketsMatchQueryColumns(t *testing.T) {
	if n := strings.Count(sessionsSQL, "count(*) FILTER"); n != len(SessionBuckets) {
		t.Fatalf("в запросе сессий %d корзин, в SessionBuckets %d", n, len(SessionBuckets))
	}
	if len(SessionBuckets) != 5 {
		t.Fatalf("Scan в updateSessions рассчитан на пять корзин, получено %d", len(SessionBuckets))
	}
}

// Пинг — не событие: sum(events) считает только события, иначе число
// «событий за час» выросло бы на число запросов.
func TestActivitySourceCountsOnlyEventsAsEvents(t *testing.T) {
	src := ActivitySource("$1", "$2")
	if !strings.Contains(src, "1::bigint AS events") || !strings.Contains(src, "0::bigint") {
		t.Fatal("события должны давать единицу, пинги — ноль в колонке events")
	}
}

// Нагрузочные события и события без устройства не входят в аудиторию нигде.
func TestOnlineQueriesFilterTestAndNullDevice(t *testing.T) {
	for name, sql := range map[string]string{
		"hourly":    hourlySQL,
		"hourly_by": hourlyByInsertSQL,
		"daily":     dailySQL,
		"daily_by":  dailyByInsertSQL,
		"minutes":   minutesSQL,
		"rolling":   rollingDevicesSQL,
	} {
		if !strings.Contains(sql, "is_test") || !strings.Contains(sql, "device_id IS NOT NULL") {
			t.Errorf("запрос %s обязан отсекать нагрузочные события и строки без device_id", name)
		}
	}
}
