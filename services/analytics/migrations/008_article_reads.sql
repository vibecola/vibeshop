-- 008_article_reads.sql
-- Forward-only.
--
-- Дочитывание статей: сколько текста прочитано и за сколько времени.
-- Приезжает из приложения батчем (POST /analytics/article-reads →
-- analytics:article_read), одна запись = одно открытие статьи.
--
-- 1. action += 'article_read'.
--
--    Отдельный action, а НЕ 'view' — ровно тот случай, который был обещан
--    миграцией 006: там сказано, что у статьи открытие это открытие, как у
--    товара, и отдельный action понадобится только для дочитывания, где
--    «просмотр» будет значить другую величину. Вот она: 'view' считает
--    открытия, 'article_read' — прочитанное. Смешав их, получили бы число,
--    которое для товара значит «открыл», а для статьи «прочитал».
--
-- 2. Глубина едет в СУЩЕСТВУЮЩУЮ колонку engagement (миграция 005).
--
--    Там она заведена как доля досмотра ролика, здесь это доля прочитанного
--    текста — величина одна и та же: качество взаимодействия с объектом,
--    независимое от доверия к зрителю (weight). Заводить рядом read_depth
--    значило бы держать две колонки под одно понятие и объяснять при каждом
--    чтении, какую из них смотреть для какого entity_type.
--
--    Считает её api-server по карте длины статьи (слов до каждого блока), а не
--    клиент: приняв долю готовой, порог проверял бы клиента им же самим.
--    Значение ЗАМОРАЖИВАЕТСЯ в строке — правка статьи задним числом старые
--    сессии не пересчитывает, и это правильно: читали старый текст.
--
-- 3. view_daily += reads / read_time_ms / read_depth_sum.
--
--    reads — сколько сессий чтения засчитано (counted); средняя глубина
--    считается как read_depth_sum / reads, поэтому сумма долей нужна колонкой:
--    иначе среднее требовало бы AVG по сырью на каждом чтении — та же работа,
--    которой избегали в 004 для watch_time_ms.
--
--    completions переиспользуется (там же, 004): у видео это досмотры, у
--    статьи дочитывания — «дошёл до конца» в обоих случаях. Строки не
--    пересекаются, entity_type разный.
--
--    Открытия статьи по-прежнему считает views (миграция 006). Отсюда
--    инвариант, который стоит помнить: reads <= views у одной статьи за день,
--    и их отношение — это и есть доля открытий, превратившихся в чтение.
--
-- 4. Специфика чтения (active_ms, max_block_index, total_words, words_read,
--    scroll_percent, completed) — в attributes JSONB по правилу миграции 003.
--    Кривая удержания по блокам строится из max_block_index в сырье, поэтому
--    колонок ей не нужно: читается она при разборе конкретной статьи, а не на
--    каждом отчёте.

BEGIN;

ALTER TABLE events DROP CONSTRAINT events_action_check;

ALTER TABLE events
    ADD CONSTRAINT events_action_check
        CHECK (action IN (
            'view',
            'video_view',
            'impression',
            'article_read',
            'contacts_click',
            'favorite_added',
            'favorite_removed',
            'add_to_cart',
            'remove_from_cart'
        ));

ALTER TABLE view_daily ADD COLUMN reads          BIGINT           NOT NULL DEFAULT 0;
ALTER TABLE view_daily ADD COLUMN read_time_ms   BIGINT           NOT NULL DEFAULT 0;
ALTER TABLE view_daily ADD COLUMN read_depth_sum DOUBLE PRECISION NOT NULL DEFAULT 0;

-- Разбор конкретной статьи: «покажи сессии чтения за период». Кривая удержания
-- по блокам считается по ним же, поэтому без фильтра на counted — уход на
-- третьем блоке это факт о статье, а не мусор.
CREATE INDEX idx_events_article_read
    ON events (entity_id, occurred_at)
    WHERE entity_type = 'article' AND action = 'article_read';

COMMIT;
