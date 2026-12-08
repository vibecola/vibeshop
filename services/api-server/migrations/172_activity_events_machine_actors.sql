-- Журнал действий: актор не обязан быть человеком.
--
-- До сих пор запись шла через INSERT ... SELECT ... FROM mydb.users WHERE id = $1.
-- Это INNER-семантика: нет строки в users — вставляется НОЛЬ строк, исключения
-- нет, RETURNING отдаёт NULL, и вызывающий код считает, что событие записано.
-- Из-за этого нельзя записать ни действие по машинному токену (catalog-importer,
-- колбэк транскодера), ни действие фонового цикла, ни действие мобильного
-- клиента (customer.oauth_accounts — другая последовательность id, в mydb.users
-- его нет вовсе).
--
-- actor_label отвечает на «кто это сделал», когда отвечать некому: для человека
-- там NULL и имя подставляется из users на чтении, для машины — имя сервиса или
-- цикла («catalog-importer», «reaper:transcode»). Колонка, а не справочник:
-- значение пишет наш же код, и join ради одной подписи не нужен.

ALTER TABLE mydb.activity_events
    ALTER COLUMN actor_user_id DROP NOT NULL;

ALTER TABLE mydb.activity_events
    ADD COLUMN IF NOT EXISTS actor_label TEXT;

-- Общая лента админского экрана — без фильтров, только по времени. Ни один из
-- четырёх индексов миграции 143 её не покрывает: все они начинаются с id
-- компании, специалиста, актора или сущности.
CREATE INDEX IF NOT EXISTS idx_activity_events_created
    ON mydb.activity_events (created_at DESC);
