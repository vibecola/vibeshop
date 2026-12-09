-- 026_online_aggregates.sql
-- Forward-only.
--
-- Аудиторный агрегат: сколько РАЗНЫХ устройств пользовалось приложением в час
-- и в сутки. В существующих таблицах этого числа нет и вывести его оттуда
-- нельзя: unique_daily считает уникальных НА ОБЪЕКТ (PK включает entity_id), а
-- уникальных по объектам складывать нельзя — человек, открывший два товара,
-- посчитан дважды.
--
-- Новых событий от приложения при этом не заводится: считается то же сырьё
-- events, только заранее. Причина считать заранее — стоимость: count(distinct
-- device_id) за неделю это скан миллионов строк, а экран открывают не раз в
-- день.
--
-- «Онлайн» здесь означает АКТИВНОСТЬ: устройство прислало хотя бы одно событие.
-- Человек, залипший на одном экране, событий не шлёт и в счёт не попадает —
-- app_open/session_end мы не принимаем и принимать не будем (см. шапку
-- app/routers/analytics.py в api-server).
--
-- Час хранится в UTC, сутки режутся по Москве (aggday.TZ). Расхождения нет:
-- МСК это UTC+3 без переходов, границы часов совпадают ровно.

BEGIN;

-- Час: охват, авторизованные, события и пик одновременных.
--
-- peak_concurrent считает не БД, а воркер: «сколько устройств было онлайн
-- одновременно» это максимум по скользящему окну внутри часа, и в SQL он
-- стоил бы шестидесяти запросов на час. Воркер читает пары (device_id, минута)
-- один раз и катит окно в памяти.
--
-- peak_concurrent/peak_at NULLABLE: NULL значит «пик не считали», а не «пик
-- нулевой в полночь».
CREATE TABLE IF NOT EXISTS online_hourly (
    hour            TIMESTAMPTZ NOT NULL PRIMARY KEY,
    devices         BIGINT      NOT NULL DEFAULT 0,
    users           BIGINT      NOT NULL DEFAULT 0,
    events          BIGINT      NOT NULL DEFAULT 0,
    peak_concurrent BIGINT,
    peak_at         TIMESTAMPTZ,
    computed_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Разрезы часа. Отдельной таблицей по образцу breakdown_daily (миграция 018),
-- и словарь измерений тот же: 'platform' и 'city' пишутся ровно так же, как
-- там, — одно измерение не должно называться в одной БД двумя словами.
--
-- **Версии сборки здесь НЕТ, и это то же решение, что в 018.** Мощность
-- app_version закрыть нечем: продюсер её не нормализует, а только обрезает до
-- 32 символов (app/utils/client_meta.py), то есть сломанный клиент волен
-- завести по строке на событие. Почасовая гранулярность сделала бы это в
-- двадцать четыре раза хуже дневной. Разрез по версии живёт только в
-- online_daily_by и удаляется по сроку (см. раздел «Ретенция» ниже).
--
-- value = 'other' для событий без значения — отдельная строка, а не пропуск:
-- «не знаем платформу» это факт, который на экране должен быть видно. Слово
-- то же, каким продюсер канонизирует незнакомую платформу (normalize_platform),
-- чтобы разрез не разъехался с разрезами 018 на ровном месте.
CREATE TABLE IF NOT EXISTS online_hourly_by (
    hour      TIMESTAMPTZ NOT NULL,
    dimension TEXT        NOT NULL
              CONSTRAINT online_hourly_by_dimension_check
              CHECK (dimension IN ('platform', 'city')),
    value     TEXT        NOT NULL,
    devices   BIGINT      NOT NULL DEFAULT 0,
    events    BIGINT      NOT NULL DEFAULT 0,
    PRIMARY KEY (hour, dimension, value)
);

CREATE INDEX IF NOT EXISTS idx_online_hourly_by_dim
    ON online_hourly_by (dimension, hour);

-- Сутки. Отдельная строка, а не сумма часов: уникальные не складываются.
--
-- devices_7d / devices_28d — скользящий охват за неделю и месяц (WAU/MAU) на
-- эту дату. NULLABLE намеренно: NULL значит «не считали» (день не закрыт,
-- проход не дошёл, сырья на всю глубину уже нет), ноль значит «никого не
-- было». Экран рисует их по-разному.
CREATE TABLE IF NOT EXISTS online_daily (
    day             DATE        NOT NULL PRIMARY KEY,
    devices         BIGINT      NOT NULL DEFAULT 0,
    users           BIGINT      NOT NULL DEFAULT 0,
    events          BIGINT      NOT NULL DEFAULT 0,
    peak_concurrent BIGINT,
    peak_at         TIMESTAMPTZ,
    devices_7d      BIGINT,
    devices_28d     BIGINT,
    computed_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Разрезы суток. Нужны потому же, почему нужна сама online_daily: сложить
-- почасовые устройства в «сколько людей на iOS за неделю» нельзя.
--
-- Здесь app_version есть, в отличие от часа. Раскатка релиза — вопрос про дни
-- («за неделю половина перешла на 1.5»), а не про часы, и дневная строка
-- ограничивает рост суткой на значение. Само значение всё равно не наше:
-- поэтому строки разрезов удаляются по сроку (ниже), а не живут вечно, как
-- живут числа в online_daily.
CREATE TABLE IF NOT EXISTS online_daily_by (
    day       DATE   NOT NULL,
    dimension TEXT   NOT NULL
              CONSTRAINT online_daily_by_dimension_check
              CHECK (dimension IN ('platform', 'city', 'app_version')),
    value     TEXT   NOT NULL,
    devices   BIGINT NOT NULL DEFAULT 0,
    events    BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (day, dimension, value)
);

CREATE INDEX IF NOT EXISTS idx_online_daily_by_dim
    ON online_daily_by (dimension, day);

-- ============================================================
-- Ретенция
-- ============================================================
--
-- online_hourly и online_daily живут ВЕЧНО: это по строке на час и на сутки,
-- то есть 8 760 и 365 строк в год — величина, которую незачем удалять, и
-- удалить которую значило бы потерять единственное свидетельство охвата после
-- того, как сырьё уйдёт по своему сроку (EVENTS_RETENTION_MONTHS).
--
-- Обе _by таблицы — нет. Их размер это (час × значение), и одно измерение
-- сверху не ограничено ничем: город приходит числом из заголовка, версия
-- сборки — произвольной строкой до 32 символов. Порядок величины при здоровом
-- клиенте: сотня городов и десяток живых версий это ~900 тыс. строк в год у
-- часовой таблицы и ~40 тыс. у дневной. При сломанном — сколько угодно.
--
-- Поэтому строки разрезов удаляются проходом воркера (internal/rollup):
-- почасовые старше 90 суток, дневные старше года. Числа при этом не теряются —
-- online_hourly и online_daily остаются целиком, уходит только детализация,
-- за которой через год никто не приходит.
--
-- Удаление обычным DELETE, без партиций: объёмы на два порядка меньше events,
-- ради которых партиционирование там и заводилось.

COMMIT;
