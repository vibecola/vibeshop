-- Аренда воркера над задачей транскодирования + счётчик попыток.
-- Закрывает два независимых сценария зависания (см. CLAUDE.md, "## Video posts"):
--   1) воркер умер посреди транскода -> запись навсегда в 'processing';
--   2) job потерялся между confirm и стримом (Redis лёг в момент xadd) ->
--      запись навсегда в 'queued'.
-- Оба лечит периодическая сверка по БД (_video_post_transcode_reaper_loop,
-- app/main.py); heartbeat нужен, чтобы не объявлять мёртвым воркера, который
-- просто долго транскодирует длинное видео.

-- Когда воркер последний раз подтвердил, что жив и работает над записью.
-- NULL у записей, начатых до этой миграции (или ещё не взятых в работу) —
-- сверка трактует это как "не было аренды вовсе" и падает на updated_at.
ALTER TABLE mydb.video_posts ADD COLUMN heartbeat_at timestamptz;

-- Прогресс транскода 0..100 от ffmpeg (парсится из stderr воркером), шлётся
-- вместе с heartbeat. Без этого приложение показывает бесконечный спиннер —
-- пользователь не отличит "осталась минута" от "воркер завис".
ALTER TABLE mydb.video_posts ADD COLUMN progress_percent smallint;

-- Счётчик попыток транскода. Без него видео, которое стабильно роняет воркер
-- (например, битый кодек), переставлялось бы в очередь бесконечно — реап
-- гонял бы его по кругу processing -> queued -> processing вечно вместо того,
-- чтобы один раз сдаться и сообщить об ошибке.
ALTER TABLE mydb.video_posts ADD COLUMN transcode_attempts smallint NOT NULL DEFAULT 0;

-- Частичный индекс именно по heartbeat_at (не по status): сверке нужны строки
-- status='processing' с "старым" heartbeat_at, а отдельный indexed_status уже
-- есть (idx_video_posts_status, миграция 150) и покрывает выборку по queued.
-- WHERE status = 'processing' держит индекс маленьким — 'ready'/'failed' в
-- нём никогда не участвуют, и он не разрастается с ростом всей таблицы.
CREATE INDEX idx_video_posts_heartbeat ON mydb.video_posts (heartbeat_at)
    WHERE status = 'processing' AND deleted_at IS NULL;
