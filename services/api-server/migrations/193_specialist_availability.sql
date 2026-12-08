-- Занятость мастера (NEC-356): что он поставил сам и когда подтвердил.
--
-- Хранится СТАТУС, а клиенту и выдаче отдаётся СОСТОЯНИЕ, вычисленное из
-- статуса, даты и давности подтверждения (app/utils/availability.py): «свободен»
-- протухает через AVAILABILITY_CONFIRM_DAYS, прошедшая busy_until сама в
-- «свободен» не превращается. Поэтому отдельной колонки под состояние нет —
-- оно меняется со временем без единой записи.
--
-- DEFAULT 'available' при пустом availability_confirmed_at читается как «не
-- подтверждено»: существующие мастера получают метку «Свободен» только после
-- своего нажатия, и порядок выдачи в день выката не меняется.
--
-- Колонки есть и у экспертов (role = 'expert'), но не читаются и не пишутся:
-- занятость пока только у мастеров, и вторая таблица ради трёх полей была бы
-- лишним JOIN в каждом запросе индексации.
--
-- Права api_server приходят из ALTER DEFAULT PRIVILEGES миграции 157.

ALTER TABLE mydb.specialists
    ADD COLUMN IF NOT EXISTS availability_status text NOT NULL DEFAULT 'available',
    ADD COLUMN IF NOT EXISTS busy_until date,
    ADD COLUMN IF NOT EXISTS availability_confirmed_at timestamptz;

ALTER TABLE mydb.specialists
    DROP CONSTRAINT IF EXISTS specialists_availability_status_check;
ALTER TABLE mydb.specialists
    ADD CONSTRAINT specialists_availability_status_check
    CHECK (availability_status IN ('available', 'busy', 'not_accepting'));

-- Дата есть ровно у «занят»: «свободен до 12-го» и «занят без срока» — оба
-- состояния, которые выдаче нечем показать.
ALTER TABLE mydb.specialists
    DROP CONSTRAINT IF EXISTS specialists_busy_until_check;
ALTER TABLE mydb.specialists
    ADD CONSTRAINT specialists_busy_until_check
    CHECK ((availability_status = 'busy') = (busy_until IS NOT NULL));
