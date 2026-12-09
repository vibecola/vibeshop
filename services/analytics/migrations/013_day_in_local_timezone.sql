-- 013_day_in_local_timezone.sql
-- Forward-only.
--
-- Граница суток дневных агрегатов переезжает с UTC на Europe/Moscow.
--
-- До сих пор day считался как occurred_at::date, то есть в поясе сессии
-- Postgres — UTC в контейнере. Наружу это прорастало неверными числами: у
-- компании в Москве сутки начинались в 03:00, а всё, что произошло вечером,
-- лежало в предыдущем дне. Разрез по дням в кабинете после этого сравнивать не
-- с чем: «вчера» у отчёта и у человека — разные вчера.
--
-- Почему это чинится сейчас, а не когда появится первая ручка чтения: цена
-- растёт со временем. Переразложить историю можно ТОЛЬКО пересчётом из events,
-- то есть пока живо сырьё (EVENTS_RETENTION_MONTHS, сейчас 12). Дни, чьи
-- партиции уже удалены, остались бы в UTC навсегда, и в одной колонке жили бы
-- два разных определения дня без признака, где какое.
--
-- Пересчёт ПОВТОРЯЕТ правила агрегации воркера (internal/store) на SQL — это
-- дубль, и он опасен ровно один раз: миграция forward-only и выполняется
-- однократно, разойтись с воркером в будущем ей уже негде. Соответствие
-- проверено на живой БД сравнением со свежепосчитанным агрегатом.
--
-- Что НЕ трогается:
--   * границы партиций events (internal/partitions) — они режут сырьё по
--     месяцам ради срока хранения, а не ради отчётов, и трёхчасовой сдвиг на
--     границе месяца там ничего не значит;
--   * строки агрегатов за дни, которых уже нет в events. Их пересчитать нечем,
--     и удалять их значило бы потерять единственное свидетельство того периода.
--     Они остаются в UTC — оговорка, которая перестанет существовать сама,
--     когда срок хранения переживёт эту дату.
--
-- Каверат ровно один: самый старый день диапазона считается по тем событиям,
-- что есть. Если его первые три часа (00:00–03:00 MSK = предыдущие сутки UTC)
-- уже вычищены удалением партиции, этот день окажется занижен. На сегодня
-- партиции не удалялись ни разу, и вопрос теоретический.

-- Разбор целого числа из attributes ровно по правилам events.AttrInt:
-- не-целое, отсутствующее и нечисловое дают 0. Живёт только внутри миграции.
CREATE FUNCTION mig013_attr_int(attrs jsonb, key text)
RETURNS bigint LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE
        WHEN attrs ->> key ~ '^-?[0-9]+$' THEN (attrs ->> key)::bigint
        ELSE 0
    END
$$;

DO $$
DECLARE
    first_day date;
    last_day  date;
    touched   bigint;
BEGIN
    -- Диапазон, который сырьё способно воспроизвести. DELETE ниже бьёт ровно по
    -- нему — иначе пересчёт либо оставил бы старые строки поверх новых, либо
    -- снёс бы то, что восстановить нечем.
    SELECT (min(occurred_at) AT TIME ZONE 'Europe/Moscow')::date,
           (max(occurred_at) AT TIME ZONE 'Europe/Moscow')::date
      INTO first_day, last_day
      FROM events;

    IF first_day IS NULL THEN
        RAISE NOTICE 'events пуста — пересчитывать нечего';
        RETURN;
    END IF;

    RAISE NOTICE 'пересчёт агрегатов за % .. % в поясе Europe/Moscow',
        first_day, last_day;

    -- ------------------------------------------------------------------ --
    -- view_daily — витрина и ранжирование
    -- ------------------------------------------------------------------ --
    DELETE FROM view_daily WHERE day BETWEEN first_day AND last_day;

    INSERT INTO view_daily (
        entity_type, entity_id, day,
        views, impressions, weighted_views, watch_time_ms, completions,
        card_impressions, card_visible_ms,
        reads, read_time_ms, read_depth_sum)
    SELECT
        entity_type,
        entity_id,
        (occurred_at AT TIME ZONE 'Europe/Moscow')::date,

        -- views: обычное открытие считается по факту, видео-просмотр — только
        -- зачтённый (упсерт воркера складывает эти два потока в одну колонку).
        count(*) FILTER (WHERE action = 'view')
            + count(*) FILTER (WHERE action = 'video_view' AND counted),

        -- impressions: КАЖДАЯ сохранённая сессия видео, независимо от вердикта
        -- — это знаменатель удержания.
        count(*) FILTER (WHERE action = 'video_view'),

        -- weighted_views: weight × engagement по зачтённым. Умножение в real,
        -- как в Go (оба поля real), и лишь потом расширение до double.
        coalesce(sum((weight * engagement)::double precision)
                 FILTER (WHERE action = 'video_view' AND counted), 0),

        coalesce(sum(mig013_attr_int(attributes, 'watched_ms'))
                 FILTER (WHERE action = 'video_view' AND counted), 0),

        -- completions: колонка общая у видео и статьи, строки не пересекаются —
        -- entity_type разный.
        count(*) FILTER (
            WHERE action IN ('video_view', 'article_read')
              AND counted
              AND attributes ->> 'completed' = 'true'),

        -- card_impressions: СУММА свёрнутых появлений, а не число строк. Строка
        -- показа это (объект, пачка) со счётчиком внутри; отсутствующий или
        -- бессмысленный счётчик это одно появление, а не ноль.
        coalesce(sum(greatest(mig013_attr_int(attributes, 'count'), 1))
                 FILTER (WHERE action = 'impression'), 0),
        coalesce(sum(greatest(mig013_attr_int(attributes, 'visible_ms'), 0))
                 FILTER (WHERE action = 'impression'), 0),

        count(*) FILTER (WHERE action = 'article_read' AND counted),
        coalesce(sum(mig013_attr_int(attributes, 'active_ms'))
                 FILTER (WHERE action = 'article_read' AND counted), 0),
        coalesce(sum(engagement::double precision)
                 FILTER (WHERE action = 'article_read' AND counted), 0)
    FROM events
    WHERE action IN ('view', 'video_view', 'impression', 'article_read')
    GROUP BY entity_type, entity_id,
             (occurred_at AT TIME ZONE 'Europe/Moscow')::date;

    GET DIAGNOSTICS touched = ROW_COUNT;
    RAISE NOTICE 'view_daily: % строк', touched;

    -- ------------------------------------------------------------------ --
    -- action_daily — воронка
    -- ------------------------------------------------------------------ --
    DELETE FROM action_daily WHERE day BETWEEN first_day AND last_day;

    INSERT INTO action_daily (
        entity_type, entity_id, day, action, source,
        count, counted, watch_time_ms, engagement_sum)
    SELECT
        entity_type,
        entity_id,
        (occurred_at AT TIME ZONE 'Europe/Moscow')::date,
        action,
        -- Пустая строка, а не NULL: source входит в первичный ключ, а NULL не
        -- равен сам себе.
        coalesce(source, ''),

        sum(facts),
        -- coalesce обязателен: если в группе нет ни одной зачтённой строки,
        -- отфильтрованный агрегат даёт NULL, а колонка NOT NULL. sum(facts)
        -- строкой выше без него обходится — группа непустая по построению.
        coalesce(sum(facts) FILTER (WHERE counted), 0),

        coalesce(sum(CASE action
                        WHEN 'video_view'   THEN mig013_attr_int(attributes, 'watched_ms')
                        WHEN 'article_read' THEN mig013_attr_int(attributes, 'active_ms')
                        ELSE 0
                     END) FILTER (WHERE counted), 0),

        coalesce(sum(CASE WHEN action IN ('video_view', 'article_read')
                          THEN engagement::double precision
                          ELSE 0
                     END) FILTER (WHERE counted), 0)
    FROM (
        SELECT e.*,
               -- Сколько фактов несёт одно событие: у показа это свёрнутые
               -- появления, у всего остального — единица.
               CASE WHEN e.action = 'impression'
                    THEN greatest(mig013_attr_int(e.attributes, 'count'), 1)
                    ELSE 1
               END AS facts
        FROM events e
    ) e
    GROUP BY entity_type, entity_id,
             (occurred_at AT TIME ZONE 'Europe/Moscow')::date,
             action, coalesce(source, '');

    GET DIAGNOSTICS touched = ROW_COUNT;
    RAISE NOTICE 'action_daily: % строк', touched;

    -- ------------------------------------------------------------------ --
    -- unique_daily — охват
    -- ------------------------------------------------------------------ --
    -- Заодно заполняется за весь срок хранения, а не только за окно пересчёта
    -- (UNIQUE_ROLLUP_LOOKBACK_DAYS): периодический проход умеет догонять лишь
    -- последние дни, а здесь сырьё всё равно читается целиком.
    DELETE FROM unique_daily WHERE day BETWEEN first_day AND last_day;

    INSERT INTO unique_daily (
        entity_type, entity_id, day, action, devices, users, computed_at)
    SELECT
        entity_type,
        entity_id,
        (occurred_at AT TIME ZONE 'Europe/Moscow')::date,
        action,
        count(DISTINCT device_id),
        count(DISTINCT user_id),
        now()
    FROM events
    GROUP BY entity_type, entity_id,
             (occurred_at AT TIME ZONE 'Europe/Moscow')::date,
             action;

    GET DIAGNOSTICS touched = ROW_COUNT;
    RAISE NOTICE 'unique_daily: % строк', touched;
END $$;

DROP FUNCTION mig013_attr_int(jsonb, text);
