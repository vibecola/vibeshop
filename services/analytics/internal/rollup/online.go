package rollup

// Аудиторный агрегат: сколько РАЗНЫХ устройств пользовалось приложением в час и
// в сутки, сколько времени там провели и как это раскладывается на сессии
// (таблицы миграций 026 и 028).
//
// Зачем отдельный проход, если уникальные уже считает Uniques. Тот считает их
// НА ОБЪЕКТ — «сколько разных людей видело этот товар», — и сложить его строки
// в аудиторию нельзя: зритель, открывший два товара, посчитан дважды. Вопрос
// «сколько всего людей было в приложении» не выводится из unique_daily ни при
// каком запросе, и до этой таблицы он не был закрыт нигде.
//
// **Два источника, один отбор.** Устройство живо в минуту, если прислало в неё
// событие аналитики (events) ИЛИ любой запрос к api-server с X-Device-Id
// (app_activity, миграция 028). Второе — присутствие, а не активность: человек,
// листающий экран без карточек, виден по запросам ленты и профиля. Оба
// источника объединяются в один поток пар (устройство, минута) функцией
// activitySource, и все запросы файла читают только его: разошедшиеся отборы
// дали бы «сейчас» и «за сутки» о разном.
//
// Правила, общие для всего файла:
//
//   - отбор строк один и тот же везде: NOT is_test AND device_id IS NOT NULL.
//     Нагрузочные прогоны в аудиторию не входят, веб ни событий, ни X-Device-Id
//     не шлёт, а старые сборки шлют события без device_id — считать их «одним
//     безымянным человеком» было бы хуже, чем не считать;
//   - все upsert'ы ПЕРЕЗАПИСЫВАЮТ значение, а не прибавляют. Уникальные не
//     складываются даже сами с собой: повторный проход по тому же часу с
//     прибавлением удвоил бы охват;
//   - сутки пересчитываются от местной полуночи, а не от начала окна в
//     несколько часов. Перезапись неполным днём — это не недостача, а порча
//     уже посчитанного (та же причина, по которой uniquesSQL берёт
//     aggday.MidnightDaysAgo, а не current_date);
//   - разрезы пересчитываются «удалить интервал и вставить заново». Upsert не
//     убирает строку значения, которое из пересчитанного часа исчезло —
//     например, версии сборки, которую откатили, — и она осталась бы на экране
//     навсегда;
//   - горизонт дозаписи: событие доезжает позже своего часа (офлайн-очередь
//     клиента, батчи показов), поэтому час, посчитанный один раз навсегда,
//     тихо занизил бы вечерний пик. Отсюда LookbackHours.
//
// Периодический проход (Online) и разовый досчёт истории
// (cmd/backfill-online) считают ОДНИМ кодом — OnlineRange. Две реализации
// одного агрегата разошлись бы на первой же правке, и разошлись бы молча:
// сверить график за прошлый месяц не с чем.

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/buildshop/analytics/internal/aggday"
)

const (
	// MaxOnlineWindow — потолок окна онлайна. Час: дальше «одновременно»
	// перестаёт означать одновременно.
	MaxOnlineWindow = time.Hour

	// DefaultOnlineWindow — окно по умолчанию.
	//
	// Пятнадцать минут, а не одна-две: показы карточек, видео-просмотры и
	// чтения статей клиент копит и шлёт пачкой, так что устройство видно с
	// опозданием. Окно короче задержки батча означало бы «онлайн ноль» при
	// живом трафике.
	DefaultOnlineWindow = 15 * time.Minute

	// SessionGap — пауза, после которой следующая активная минута устройства
	// начинает новую сессию. Полчаса — то же правило, что у Google Analytics
	// и AppMetrica по умолчанию, чтобы числа были хотя бы сопоставимы по
	// определению. Константа, не настройка: сессии суток замораживаются в
	// агрегате, и другое значение сделало бы историю несравнимой.
	SessionGap = 30 * time.Minute

	// SessionMinuteSeconds — цена одной активной минуты. Длительность сессии
	// это (последняя минута − первая) плюс одна: минута засчитывается
	// целиком, одиночный пинг это минутная сессия, а не нулевая.
	SessionMinuteSeconds = 60

	// HourlyByRetentionDays / DailyByRetentionDays — сроки хранения РАЗРЕЗОВ.
	//
	// Сами online_hourly и online_daily не чистятся никогда: это по строке на
	// час и на сутки, и после ухода сырья по EVENTS_RETENTION_MONTHS они
	// остаются единственным свидетельством охвата. Разрезы — другое дело: их
	// размер это (период × значение), а одно измерение сверху не ограничено
	// ничем (город приходит числом из заголовка, версия сборки произвольной
	// строкой). Через год за детализацией никто не приходит, поэтому она
	// уходит, а числа остаются.
	HourlyByRetentionDays = 90
	DailyByRetentionDays  = 365

	// ActivityRetentionDays — срок хранения пингов присутствия (app_activity).
	// Год с запасом, как у дневных разрезов: сырьё нужно, пока по нему могут
	// пересчитать сутки или досчитать историю, а посчитанное живёт в
	// online_daily вечно.
	ActivityRetentionDays = 400
)

// SessionBuckets — корзины длительности сессий, закрытый список и порядок
// на экране. Ключ — не подпись: подписывает клиент.
//
//	m1       — одна активная минута (одиночный пинг)
//	m2_3     — от двух до трёх минут
//	m4_10    — от четырёх до десяти
//	m11_30   — от одиннадцати до тридцати
//	m31_plus — дольше получаса
var SessionBuckets = []string{"m1", "m2_3", "m4_10", "m11_30", "m31_plus"}

// OnlineOptions — параметры периодического прохода.
type OnlineOptions struct {
	// LookbackHours — сколько последних часов пересчитывать целиком.
	LookbackHours int
	// Window — окно, в котором устройство считается онлайн после события.
	// Обязано совпадать с окном экрана по умолчанию: иначе пик из агрегата и
	// число «сейчас» на той же странице окажутся о разном.
	Window time.Duration
}

func (o *OnlineOptions) normalize() error {
	if o.LookbackHours < 1 {
		return fmt.Errorf("окно пересчёта должно быть не меньше часа, получено %d", o.LookbackHours)
	}
	if o.Window <= 0 {
		o.Window = DefaultOnlineWindow
	}
	if o.Window > MaxOnlineWindow {
		return fmt.Errorf("окно онлайна больше потолка %s: %s", MaxOnlineWindow, o.Window)
	}
	return nil
}

// ActivitySource — объединённый поток «устройство X было живо в минуту Y» за
// интервал [from, to): события аналитики плюс пинги присутствия. Единственное
// место, где написан отбор аудитории; каждый запрос файла и отчёт «сейчас»
// подставляют его как подзапрос.
//
// Колонки: device_id (text), minute, user_id (веб-кабинет, почти всегда NULL в
// потоке приложения), account_id (мобильный аккаунт), platform, city_id,
// app_version (coalesce в 'other' — «не знаем» это факт, который должен быть
// виден) и events — единица у события и ноль у пинга, чтобы sum(events)
// по-прежнему считал события, а не запросы.
//
// account_id у события лежит в JSONB строкой и приводится к числу только
// когда похож на число: одно кривое значение иначе уронило бы весь пересчёт.
//
// from и to — SQL-выражения (обычно плейсхолдеры), а не значения: у «сейчас»
// границы считает база от now().
func ActivitySource(from, to string) string {
	return fmt.Sprintf(`
    SELECT device_id::text AS device_id,
           date_trunc('minute', occurred_at) AS minute,
           user_id,
           CASE WHEN attributes ->> 'account_id' ~ '^[0-9]{1,18}$'
                THEN (attributes ->> 'account_id')::bigint END AS account_id,
           coalesce(attributes ->> 'platform',    'other') AS platform,
           coalesce(attributes ->> 'city_id',     'other') AS city_id,
           coalesce(attributes ->> 'app_version', 'other') AS app_version,
           1::bigint AS events
    FROM events
    WHERE occurred_at >= %[1]s AND occurred_at < %[2]s
      AND NOT is_test AND device_id IS NOT NULL
    UNION ALL
    SELECT device_id, minute, NULL::bigint, account_id,
           coalesce(platform, 'other'), coalesce(city_id, 'other'),
           coalesce(app_version, 'other'), 0::bigint
    FROM app_activity
    WHERE minute >= %[1]s AND minute < %[2]s
      AND NOT is_test AND device_id IS NOT NULL`, from, to)
}

// boundsSQL — границы периодического прохода, посчитанные БАЗОЙ, а не Go.
//
// Часы контейнера и базы расходятся, и брать «сейчас» у процесса значило бы
// резать час не там, где его режет сама выборка.
var boundsSQL = `
SELECT date_trunc('hour', now()) - ($1::int * interval '1 hour'), now()`

// dayFromSQL — местная полночь суток, в которые попадает момент.
//
// Пояс знает Postgres (см. пакет aggday); считать это в Go значило бы тащить в
// контейнер tzdata и расходиться с БД при её обновлении.
var dayFromSQL = fmt.Sprintf(
	`SELECT (date_trunc('day', $1::timestamptz AT TIME ZONE '%[1]s') AT TIME ZONE '%[1]s')`,
	aggday.TZ)

// dayExpr — сутки по Москве для минуты объединённого потока.
var dayExpr = fmt.Sprintf(`(a.minute AT TIME ZONE '%s')::date`, aggday.TZ)

// hourlySQL — охват, авторизованные, аккаунты, события и активные минуты по
// часам интервала.
//
// active_minutes — count(DISTINCT (устройство, минута)): человеко-минуты в
// приложении. Делённые на 60 это средний онлайн часа.
var hourlySQL = fmt.Sprintf(`
INSERT INTO online_hourly (hour, devices, users, accounts, events, active_minutes, computed_at)
SELECT date_trunc('hour', a.minute),
       count(DISTINCT a.device_id), count(DISTINCT a.user_id), count(DISTINCT a.account_id),
       sum(a.events), count(DISTINCT (a.device_id, a.minute)), now()
FROM (%s) a
GROUP BY 1
ON CONFLICT (hour) DO UPDATE SET
    devices        = EXCLUDED.devices,
    users          = EXCLUDED.users,
    accounts       = EXCLUDED.accounts,
    events         = EXCLUDED.events,
    active_minutes = EXCLUDED.active_minutes,
    computed_at    = EXCLUDED.computed_at`, ActivitySource("$1", "$2"))

// hourlyByInsertSQL — разрезы часа.
//
// Версии сборки здесь нет намеренно: её мощность закрыть нечем (продюсер
// значение не нормализует, только обрезает), а почасовая гранулярность
// умножила бы это на двадцать четыре. Раскатка релиза — вопрос про дни, и
// живёт он в online_daily_by. Запрет тот же, что в шапке миграции 018.
var hourlyByInsertSQL = fmt.Sprintf(`
INSERT INTO online_hourly_by (hour, dimension, value, devices, events)
SELECT date_trunc('hour', a.minute), d.dimension, d.value,
       count(DISTINCT a.device_id), sum(a.events)
FROM (%s) a
CROSS JOIN LATERAL (VALUES
    ('platform', a.platform),
    ('city',     a.city_id)
) AS d(dimension, value)
GROUP BY 1, 2, 3`, ActivitySource("$1", "$2"))

var hourlyByDeleteSQL = `DELETE FROM online_hourly_by WHERE hour >= $1 AND hour < $2`

// dailySQL — сутки от местной полуночи.
//
// Колонки сессий здесь не трогаются: их считает отдельный шаг (updateSessions)
// после того, как строка суток есть.
var dailySQL = fmt.Sprintf(`
INSERT INTO online_daily (day, devices, users, accounts, events, active_minutes, computed_at)
SELECT %s,
       count(DISTINCT a.device_id), count(DISTINCT a.user_id), count(DISTINCT a.account_id),
       sum(a.events), count(DISTINCT (a.device_id, a.minute)), now()
FROM (%s) a
GROUP BY 1
ON CONFLICT (day) DO UPDATE SET
    devices        = EXCLUDED.devices,
    users          = EXCLUDED.users,
    accounts       = EXCLUDED.accounts,
    events         = EXCLUDED.events,
    active_minutes = EXCLUDED.active_minutes,
    computed_at    = EXCLUDED.computed_at`, dayExpr, ActivitySource("$1", "$2"))

// dailyByInsertSQL — разрезы суток. Здесь версия сборки есть: строка на сутки
// на значение, и удаляется она по сроку (DailyByRetentionDays).
var dailyByInsertSQL = fmt.Sprintf(`
INSERT INTO online_daily_by (day, dimension, value, devices, events)
SELECT %s, d.dimension, d.value, count(DISTINCT a.device_id), sum(a.events)
FROM (%s) a
CROSS JOIN LATERAL (VALUES
    ('platform',    a.platform),
    ('city',        a.city_id),
    ('app_version', a.app_version)
) AS d(dimension, value)
GROUP BY 1, 2, 3`, dayExpr, ActivitySource("$1", "$2"))

var dailyByDeleteSQL = fmt.Sprintf(`
DELETE FROM online_daily_by
WHERE day >= (($1::timestamptz AT TIME ZONE '%[1]s')::date)
  AND day <  (($2::timestamptz AT TIME ZONE '%[1]s')::date) + 1`, aggday.TZ)

// minutesSQL — поминутная сетка для расчёта пика.
//
// DISTINCT по паре (устройство, минута): дальше считается, сколько разных
// устройств было онлайн одновременно, и повторы внутри минуты в этом вопросе
// не участвуют.
var minutesSQL = fmt.Sprintf(`
SELECT DISTINCT a.device_id, a.minute
FROM (%s) a`, ActivitySource("$1", "$2"))

// peakUpdateSQL — запись посчитанных пиков одним запросом.
var peakUpdateSQL = `
UPDATE online_hourly h
SET peak_concurrent = p.value, peak_at = p.at
FROM (
    SELECT unnest($1::timestamptz[]) AS hour,
           unnest($2::bigint[])      AS value,
           unnest($3::timestamptz[]) AS at
) p
WHERE h.hour = p.hour`

// dailyPeakSQL — дневной пик это максимум по часам суток, а не отдельный
// расчёт: часы уже посчитаны, а сутки режутся по тому же поясу.
var dailyPeakSQL = fmt.Sprintf(`
WITH ranked AS (
    SELECT (hour AT TIME ZONE '%[1]s')::date AS day, peak_concurrent, peak_at,
           row_number() OVER (
               PARTITION BY (hour AT TIME ZONE '%[1]s')::date
               ORDER BY peak_concurrent DESC NULLS LAST, hour
           ) AS rn
    FROM online_hourly
    WHERE hour >= $1 AND hour < $2 AND peak_concurrent IS NOT NULL
)
UPDATE online_daily d
SET peak_concurrent = r.peak_concurrent, peak_at = r.peak_at
FROM ranked r
WHERE r.rn = 1 AND d.day = r.day`, aggday.TZ)

// dayBoundsSQL — местные границы суток [полночь, следующая полночь) для даты.
var dayBoundsSQL = fmt.Sprintf(`
SELECT ($1::date::timestamp AT TIME ZONE '%[1]s'),
       (($1::date + 1)::timestamp AT TIME ZONE '%[1]s')`, aggday.TZ)

// rollingDevicesSQL — скользящий охват (WAU/MAU) за интервал [$1, $2) по
// объединённому потоку; границы — местные полуночи, посчитанные dayBoundsSQL.
var rollingDevicesSQL = fmt.Sprintf(`
SELECT count(DISTINCT a.device_id)
FROM (%s) a`, ActivitySource("$1", "$2"))

var affectedDaysSQL = fmt.Sprintf(`
SELECT day FROM online_daily
WHERE day >= (($1::timestamptz AT TIME ZONE '%[1]s')::date)
  AND day <  (($2::timestamptz AT TIME ZONE '%[1]s')::date) + 1
ORDER BY day`, aggday.TZ)

// oldestActivitySQL — с какого момента у нас вообще есть сырьё, по обоим
// источникам (least пропускает NULL: пустая таблица не прячет другую).
//
// Нужен ради честного NULL: если партиция уехала по сроку хранения, охват за
// 28 дней посчитается по неполным данным и окажется занижен. Занижённое число
// в отчёте хуже пустого места — по нему делают выводы, а по прочерку идут
// спрашивать.
var oldestActivitySQL = `
SELECT least((SELECT min(occurred_at) FROM events), (SELECT min(minute) FROM app_activity))`

// sessionsSQL — сессии суток.
//
// Сессия — ряд активных минут одного устройства, в котором соседняя минута
// отстоит от предыдущей не больше чем на $5 секунд (SessionGap): lag по
// минутам размечает начала, нарастающая сумма начал нумерует сессии. Сырьё
// читается с запасом в SessionGap по обе стороны суток ($1, $2), а в ответ
// попадают только сессии, НАЧАВШИЕСЯ в сутках [$3, $4): сессия через полночь
// относится к суткам начала, и в соседние сутки её хвост не входит.
//
// Длительность = (последняя минута − первая) + минута (SessionMinuteSeconds).
// Медиана — percentile_cont, потому что среднюю всегда завышают несколько
// людей, оставивших приложение открытым на час; сумма хранится ради средней
// за период, которую из медиан не собрать.
//
// Корзины считаются здесь же одним проходом; порядок столбцов повторяет
// SessionBuckets, и тест на это есть.
var sessionsSQL = fmt.Sprintf(`
WITH a AS (
    SELECT DISTINCT src.device_id, src.minute FROM (%s) src
),
ordered AS (
    SELECT device_id, minute,
           lag(minute) OVER (PARTITION BY device_id ORDER BY minute) AS prev
    FROM a
),
marks AS (
    SELECT device_id, minute,
           CASE WHEN prev IS NULL OR minute - prev > make_interval(secs => $5::int)
                THEN 1 ELSE 0 END AS starts
    FROM ordered
),
numbered AS (
    SELECT device_id, minute,
           sum(starts) OVER (PARTITION BY device_id ORDER BY minute) AS n
    FROM marks
),
sessions AS (
    SELECT device_id, n, min(minute) AS started,
           extract(epoch FROM max(minute) - min(minute))::bigint + %d AS seconds
    FROM numbered
    GROUP BY 1, 2
),
in_day AS (
    SELECT seconds FROM sessions WHERE started >= $3 AND started < $4
)
SELECT count(*)::bigint,
       coalesce(sum(seconds), 0)::bigint,
       coalesce(percentile_cont(0.5) WITHIN GROUP (ORDER BY seconds), 0)::bigint,
       count(*) FILTER (WHERE seconds <= 60)::bigint,
       count(*) FILTER (WHERE seconds > 60   AND seconds <= 180)::bigint,
       count(*) FILTER (WHERE seconds > 180  AND seconds <= 600)::bigint,
       count(*) FILTER (WHERE seconds > 600  AND seconds <= 1800)::bigint,
       count(*) FILTER (WHERE seconds > 1800)::bigint
FROM in_day`, ActivitySource("$1", "$2"), SessionMinuteSeconds)

var sessionsUpdateSQL = `
UPDATE online_daily
SET sessions = $2, session_seconds = $3, session_median_seconds = $4
WHERE day = $1`

var sessionsBucketsDeleteSQL = `DELETE FROM online_daily_sessions WHERE day = $1`

var sessionsBucketsInsertSQL = `
INSERT INTO online_daily_sessions (day, bucket, sessions)
SELECT $1::date, unnest($2::text[]), unnest($3::bigint[])`

// Online пересчитывает агрегат за последние LookbackHours часов и чистит
// разрезы и пинги по сроку. Возвращает число затронутых часов.
func Online(ctx context.Context, pool *pgxpool.Pool, opt OnlineOptions) (int64, error) {
	if err := opt.normalize(); err != nil {
		return 0, err
	}
	if pool == nil {
		return 0, errors.New("нет пула соединений")
	}

	var from, to time.Time
	if err := pool.QueryRow(ctx, boundsSQL, opt.LookbackHours).Scan(&from, &to); err != nil {
		return 0, fmt.Errorf("границы пересчёта онлайна: %w", err)
	}

	hours, err := OnlineRange(ctx, pool, from, to, opt.Window)
	if err != nil {
		return hours, err
	}
	if err := pruneBreakdowns(ctx, pool); err != nil {
		return hours, fmt.Errorf("уборка разрезов по сроку: %w", err)
	}
	return hours, nil
}

// OnlineRange пересчитывает агрегат за интервал [from, to).
//
// Часы берутся по интервалу как есть, сутки — от местной полуночи тех суток, в
// которые попадает from: дневная строка перезаписывается целиком, и посчитать
// её по куску дня значит стереть верное значение неверным.
func OnlineRange(ctx context.Context, pool *pgxpool.Pool, from, to time.Time, window time.Duration) (int64, error) {
	if pool == nil {
		return 0, errors.New("нет пула соединений")
	}
	if !to.After(from) {
		return 0, fmt.Errorf("интервал пересчёта пуст: from=%s to=%s", from, to)
	}
	if window <= 0 {
		window = DefaultOnlineWindow
	}
	if window > MaxOnlineWindow {
		return 0, fmt.Errorf("окно онлайна больше потолка %s: %s", MaxOnlineWindow, window)
	}

	var dayFrom time.Time
	if err := pool.QueryRow(ctx, dayFromSQL, from).Scan(&dayFrom); err != nil {
		return 0, fmt.Errorf("граница суток: %w", err)
	}

	tag, err := pool.Exec(ctx, hourlySQL, from, to)
	if err != nil {
		return 0, fmt.Errorf("пересчёт часов онлайна: %w", err)
	}
	hours := tag.RowsAffected()

	if err := replaceBreakdown(ctx, pool, hourlyByDeleteSQL, hourlyByInsertSQL, from, to); err != nil {
		return hours, fmt.Errorf("разрезы часов онлайна: %w", err)
	}

	if err := updatePeaks(ctx, pool, from, to, window); err != nil {
		return hours, fmt.Errorf("пик одновременных: %w", err)
	}

	if _, err := pool.Exec(ctx, dailySQL, dayFrom, to); err != nil {
		return hours, fmt.Errorf("пересчёт суток онлайна: %w", err)
	}

	if err := replaceBreakdown(ctx, pool, dailyByDeleteSQL, dailyByInsertSQL, dayFrom, to); err != nil {
		return hours, fmt.Errorf("разрезы суток онлайна: %w", err)
	}

	if _, err := pool.Exec(ctx, dailyPeakSQL, dayFrom, to); err != nil {
		return hours, fmt.Errorf("дневной пик онлайна: %w", err)
	}

	days, err := affectedDays(ctx, pool, dayFrom, to)
	if err != nil {
		return hours, fmt.Errorf("дни пересчёта: %w", err)
	}

	if err := updateRolling(ctx, pool, days); err != nil {
		return hours, fmt.Errorf("скользящий охват: %w", err)
	}

	if err := updateSessions(ctx, pool, days); err != nil {
		return hours, fmt.Errorf("сессии: %w", err)
	}

	return hours, nil
}

// replaceBreakdown — «удалить интервал и вставить заново» одной транзакцией.
//
// Транзакция обязательна: между DELETE и INSERT таблица разрезов пуста, и
// запрос экрана в этот момент показал бы разрезы как исчезнувшие.
func replaceBreakdown(ctx context.Context, pool *pgxpool.Pool, delSQL, insSQL string, from, to time.Time) error {
	tx, err := pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback(ctx) }()

	if _, err := tx.Exec(ctx, delSQL, from, to); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, insSQL, from, to); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

// updatePeaks — пик одновременных по часам интервала.
//
// Сырьё читается с запасом в window назад от начала интервала: событие из
// предыдущего часа держит устройство онлайн в начале следующего, и без запаса
// пик первых минут каждого часа был бы занижен.
func updatePeaks(ctx context.Context, pool *pgxpool.Pool, from, to time.Time, window time.Duration) error {
	rows, err := pool.Query(ctx, minutesSQL, from.Add(-window), to)
	if err != nil {
		return err
	}
	defer rows.Close()

	var minutes []DeviceMinute
	for rows.Next() {
		var dm DeviceMinute
		if err := rows.Scan(&dm.Device, &dm.Minute); err != nil {
			return err
		}
		minutes = append(minutes, dm)
	}
	if err := rows.Err(); err != nil {
		return err
	}

	peaks := PeakPerHour(minutes, window)
	if len(peaks) == 0 {
		return nil
	}

	hours := make([]time.Time, 0, len(peaks))
	values := make([]int64, 0, len(peaks))
	ats := make([]time.Time, 0, len(peaks))
	for hour, p := range peaks {
		// Часы из хвоста запаса в интервал не входят: их значение посчитано по
		// неполным данным (сырьё читалось только от from-window).
		if hour.Before(from) || !hour.Before(to) {
			continue
		}
		hours = append(hours, hour)
		values = append(values, p.Value)
		ats = append(ats, p.At)
	}
	if len(hours) == 0 {
		return nil
	}

	_, err = pool.Exec(ctx, peakUpdateSQL, hours, values, ats)
	return err
}

// updateRolling — WAU и MAU на каждый день интервала.
//
// По запросу на день и на глубину: дней в периодическом проходе один-два, а
// вынести это в один групповой запрос нельзя — скользящие окна перекрываются,
// и одно устройство обязано попасть в оба дня.
func updateRolling(ctx context.Context, pool *pgxpool.Pool, days []time.Time) error {
	var oldest *time.Time
	if err := pool.QueryRow(ctx, oldestActivitySQL).Scan(&oldest); err != nil {
		return err
	}
	if oldest == nil {
		return nil
	}

	for _, day := range days {
		d7, err := rollingDevices(ctx, pool, day, 7, *oldest)
		if err != nil {
			return err
		}
		d28, err := rollingDevices(ctx, pool, day, 28, *oldest)
		if err != nil {
			return err
		}
		if _, err := pool.Exec(ctx,
			"UPDATE online_daily SET devices_7d = $2, devices_28d = $3 WHERE day = $1",
			day, d7, d28); err != nil {
			return err
		}
	}
	return nil
}

// affectedDays — дни, попавшие в интервал (в периодическом проходе один-два).
func affectedDays(ctx context.Context, pool *pgxpool.Pool, dayFrom, to time.Time) ([]time.Time, error) {
	rows, err := pool.Query(ctx, affectedDaysSQL, dayFrom, to)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var days []time.Time
	for rows.Next() {
		var d time.Time
		if err := rows.Scan(&d); err != nil {
			return nil, err
		}
		days = append(days, d)
	}
	return days, rows.Err()
}

// dayBounds — местные полуночи суток day: [начало, начало следующих).
func dayBounds(ctx context.Context, pool *pgxpool.Pool, day time.Time) (time.Time, time.Time, error) {
	var from, to time.Time
	if err := pool.QueryRow(ctx, dayBoundsSQL, day).Scan(&from, &to); err != nil {
		return from, to, err
	}
	return from, to, nil
}

// rollingDevices — охват за depth суток, заканчивая днём day включительно.
//
// Возвращает nil, если сырья на всю глубину нет: занижённое число в отчёте
// выглядит как падение аудитории, которого не было.
func rollingDevices(ctx context.Context, pool *pgxpool.Pool, day time.Time, depth int, oldest time.Time) (*int64, error) {
	first := day.AddDate(0, 0, -(depth - 1))
	if first.Before(oldest) {
		return nil, nil
	}
	from, _, err := dayBounds(ctx, pool, first)
	if err != nil {
		return nil, err
	}
	_, to, err := dayBounds(ctx, pool, day)
	if err != nil {
		return nil, err
	}
	var v int64
	if err := pool.QueryRow(ctx, rollingDevicesSQL, from, to).Scan(&v); err != nil {
		return nil, err
	}
	return &v, nil
}

// updateSessions — сессии и их распределение на каждый день интервала.
//
// По дню, а не одним запросом на интервал: сессия через полночь должна
// попасть ровно в сутки начала, и запас в SessionGap по обе стороны суток
// проще держать на одном дне.
func updateSessions(ctx context.Context, pool *pgxpool.Pool, days []time.Time) error {
	for _, day := range days {
		dayFrom, dayTo, err := dayBounds(ctx, pool, day)
		if err != nil {
			return err
		}
		var (
			count, seconds, median int64
			buckets                = make([]int64, len(SessionBuckets))
		)
		if err := pool.QueryRow(ctx, sessionsSQL,
			dayFrom.Add(-SessionGap), dayTo.Add(SessionGap), dayFrom, dayTo,
			int(SessionGap/time.Second),
		).Scan(&count, &seconds, &median,
			&buckets[0], &buckets[1], &buckets[2], &buckets[3], &buckets[4]); err != nil {
			return err
		}

		tx, err := pool.Begin(ctx)
		if err != nil {
			return err
		}
		if _, err := tx.Exec(ctx, sessionsUpdateSQL, day, count, seconds, median); err != nil {
			_ = tx.Rollback(ctx)
			return err
		}
		if _, err := tx.Exec(ctx, sessionsBucketsDeleteSQL, day); err != nil {
			_ = tx.Rollback(ctx)
			return err
		}
		if _, err := tx.Exec(ctx, sessionsBucketsInsertSQL, day, SessionBuckets, buckets); err != nil {
			_ = tx.Rollback(ctx)
			return err
		}
		if err := tx.Commit(ctx); err != nil {
			return err
		}
	}
	return nil
}

// pruneBreakdowns — уборка разрезов и пингов по сроку (см. константы выше).
func pruneBreakdowns(ctx context.Context, pool *pgxpool.Pool) error {
	if _, err := pool.Exec(ctx,
		"DELETE FROM online_hourly_by WHERE hour < now() - ($1::int * interval '1 day')",
		HourlyByRetentionDays); err != nil {
		return err
	}
	if _, err := pool.Exec(ctx, fmt.Sprintf(
		"DELETE FROM online_daily_by WHERE day < (now() AT TIME ZONE '%s')::date - $1::int", aggday.TZ),
		DailyByRetentionDays); err != nil {
		return err
	}
	_, err := pool.Exec(ctx,
		"DELETE FROM app_activity WHERE minute < now() - ($1::int * interval '1 day')",
		ActivityRetentionDays)
	return err
}

// OnlineLoop гоняет проход по интервалу до отмены контекста; первый проход —
// сразу при старте, чтобы перезапуск воркера заодно закрывал пропущенное.
//
// Ошибка не фатальна и цикл не прерывает: приём событий от неё не зависит, а
// значения перезаписываются целиком — пропущенный час догоняется следующим
// проходом, пока он в окне.
func OnlineLoop(ctx context.Context, pool *pgxpool.Pool, interval time.Duration, opt OnlineOptions, log *slog.Logger) {
	run := func() {
		started := time.Now()
		hours, err := Online(ctx, pool, opt)
		if err != nil {
			if ctx.Err() == nil {
				log.Error("пересчёт онлайна не удался", "error", err)
			}
			return
		}
		log.Info("онлайн пересчитан",
			"hours", hours, "lookback_hours", opt.LookbackHours,
			"window_minutes", int(opt.Window/time.Minute),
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
