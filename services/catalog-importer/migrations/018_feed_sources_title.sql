-- ============================================================
-- Migration: название фида + исходная ссылка как её ввела компания.
--
--   title    — необязательное имя источника («Бамбуковые панели»). Нужно,
--              потому что по ссылке видно только storepartuid, а перейти по ней
--              и посмотреть нельзя: Tilda режет запросы по Referer и с нашего
--              домена отвечает «The Catalog is configured for another domain».
--   raw_url  — ссылка в том виде, в каком её вставили. `url` хранит канонический
--              вид (он участвует в UNIQUE и уходит в запрос), но показывать
--              компании обрезанную строку не нужно — она ищет глазами то, что
--              копировала.
--
-- Существующим строкам raw_url = url: до этой миграции другого исходника нет.
-- ============================================================

ALTER TABLE catalog_import.feed_sources
    ADD COLUMN IF NOT EXISTS title TEXT;

ALTER TABLE catalog_import.feed_sources
    ADD COLUMN IF NOT EXISTS raw_url TEXT;

UPDATE catalog_import.feed_sources
   SET raw_url = url
 WHERE raw_url IS NULL;
