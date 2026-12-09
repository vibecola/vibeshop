-- ============================================================
-- Снятие покомпанийного форка `sonandsova` (NEC-547).
--
-- ЭТО НЕ МИГРАЦИЯ. Файл лежит в scripts/, а не в migrations/, намеренно:
-- шагов два, и между ними должна пройти успешная синхронизация, которую
-- смотрит человек. Автоприменение при выкладке лишило бы этой паузы, а
-- вместе с ней и пути назад.
--
-- Что происходит. Форк `sonandsova` — это два значения (цена текстом в
-- `descr`, оси варианта из `json_options`), и с NEC-547 они выражаются
-- правилами источника. Слаг после этого не нужен: тот же каталог читает
-- обычный `tilda`, получив те же два значения из `feed_sources.rules`.
--
-- ПОРЯДОК ОБЯЗАТЕЛЕН. Убрать слаг из реестра, не переведя источник, значит
-- уронить синхронизацию компании: воркер получит `unknown importer`.
--
--   разделы 0-2 — перевести источник на `tilda` + правила, прогнать
--                 синхронизацию, СВЕРИТЬ числа;
--   раздел 3    — только после успешной сверки убрать `sonandsova` из
--                 `importers/registry.py` и `PERSONAL_FORKS`
--                 (`services/feed_url.py`), удалить пакет
--                 `importers/sonandsova/`.
--
-- Откат ниже, в самом конце файла.
-- ============================================================


-- ────────────────────────────────────────────────────────────
-- 0. Что мы собираемся тронуть. Смотрим ДО, а не после.
-- ────────────────────────────────────────────────────────────
-- Ожидаем одну строку: источник компании 41 «Сон и Сова». Строк больше или
-- ноль — остановиться и разобраться, а не править условие.
SELECT id,
       company_id,
       state,
       enabled,
       delete_missing,
       interval_hours,
       rules,
       last_sync_status,
       last_sync_at,
       left(url, 90) AS url_head
  FROM catalog_import.feed_sources
 WHERE importer_slug = 'sonandsova';

-- Выданный доступ к форку. Его снимаем той же транзакцией, и вот почему:
-- `_apply_company_fork` (services/intake.py) подставляет форк ПО КОМПАНИИ при
-- каждой правке источника. Оставив доступ, мы получили бы источник, который
-- сам возвращается на `sonandsova`, стоит компании поправить ссылку, — и
-- падает уже громко: у этого слага нет `rule_adapter`, а правила в строке
-- останутся.
SELECT company_id, importer_slug, created_at
  FROM catalog_import.company_importer_access
 WHERE importer_slug = 'sonandsova';


-- ────────────────────────────────────────────────────────────
-- 1. Перевод. Одной транзакцией: между слагом и доступом не должно быть
--    промежутка, в котором работает старая половина правил.
-- ────────────────────────────────────────────────────────────
BEGIN;

-- Правила — ровно `SONANDSOVA_RULES` из importers/sonandsova/parser.py.
-- Отличие хоть в одном символе означает другой каталог, и заметить это можно
-- будет только сверив витрину.
--
-- `last_feed_hash = NULL` здесь не уборка, а условие работы: планировщик
-- сравнивает отпечаток скачанного фида с этим полем и пропускает синк, если
-- они совпали (workers/scheduler.py). Фид не изменился — изменились правила,
-- и без сброса новый разбор просто не запустился бы НИКОГДА.
--
-- `next_sync_at = now()` — прогон нужен сразу: пауза перед разделом 3 стоит на
-- том, что мы увидим его результат.
UPDATE catalog_import.feed_sources
   SET importer_slug    = 'tilda',
       rules            = '{"price_from_descr": {"pattern": "from_amount"},
                            "edition_axes": {"source": "json_options"}}'::jsonb,
       last_feed_hash   = NULL,
       last_sync_status = NULL,
       last_sync_error  = NULL,
       next_sync_at     = now(),
       updated_at       = now()
 WHERE importer_slug = 'sonandsova';
-- Ожидаем UPDATE 1.

DELETE FROM catalog_import.company_importer_access
 WHERE importer_slug = 'sonandsova';
-- Ожидаем DELETE 1; ноль тоже допустим (доступ уже сняли раньше).

-- Сверка внутри транзакции: правила на месте, слаг сменился, хэш сброшен.
--
-- Проверяем через `->>`, а не через оператор `?`: последний ломается, стоит
-- пропустить запрос через что-нибудь, кроме psql, — драйверы принимают `?` за
-- placeholder параметра.
SELECT id, company_id, importer_slug, state, rules, last_feed_hash, next_sync_at
  FROM catalog_import.feed_sources
 WHERE rules ->> 'price_from_descr' IS NOT NULL;

COMMIT;
-- Не сошлось — ROLLBACK; и разбираться. После COMMIT возврат только через
-- блок отката в конце файла.


-- ────────────────────────────────────────────────────────────
-- 2. Дождаться синхронизации и СВЕРИТЬ ЧИСЛА.
-- ────────────────────────────────────────────────────────────
-- Прогон стартует в ближайшее окно планировщика. Ускорить можно кнопкой
-- «Синхронизировать» в админке — она бьёт в ту же очередь.
--
-- Что должно получиться на живом каталоге компании 41: из 223 товаров
-- загружаются 202, без цены остаётся 21. Ключевое число — 123: столько
-- товаров получают цену «от N ₽» из описания. Если их 0 — правило не
-- доехало, и раздел 3 делать НЕЛЬЗЯ.
SELECT j.id,
       j.status,
       j.importer_slug,                       -- обязан быть 'tilda'
       j.finished_at,
       j.stats -> 'preview'  AS preview,
       j.stats -> 'finalize' AS finalize,
       jsonb_array_length(COALESCE(j.stats -> 'parse_errors', '[]'::jsonb))
           AS parse_errors,
       j.stats -> 'parse_reasons' AS parse_reasons
  FROM catalog_import.jobs j
  JOIN catalog_import.feed_sources f ON f.id = j.feed_source_id
 WHERE f.rules ->> 'price_from_descr' IS NOT NULL
 ORDER BY j.created_at DESC
 LIMIT 5;

-- Товары с ценой «от» — то самое, ради чего форк писался. Считаем по
-- каталогу, а не по отчёту: цифра из отчёта врёт ровно тогда, когда сломано.
--
-- ЭТОТ ЗАПРОС — ПОД ДРУГИМ ПОДКЛЮЧЕНИЕМ. Схема `mydb` принадлежит
-- api-server, и пользователь catalog-importer её не видит вовсе.
--
--   SELECT count(*) FILTER (WHERE is_custom)          AS custom_price,
--          count(*) FILTER (WHERE price IS NOT NULL)  AS with_price,
--          count(*)                                   AS total
--     FROM mydb.products
--    WHERE company_id = 41 AND deleted_at IS NULL;
--
-- Ожидаем ~123 / ~202 / ~223. `custom_price = 0` означает, что правило не
-- доехало: раздел 3 делать НЕЛЬЗЯ, откатываться по блоку в конце файла.

-- Удалений быть не должно. Если разбор оказался неполным, apply.py всё равно
-- закрывает удаление гейтом `incomplete_read` — но проверить дешевле, чем
-- потом восстанавливать.
SELECT count(*) AS deleted_rows
  FROM catalog_import.import_deletions d
  JOIN catalog_import.jobs j ON j.id = d.job_id
  JOIN catalog_import.feed_sources f ON f.id = j.feed_source_id
 WHERE f.rules ->> 'price_from_descr' IS NOT NULL
   AND d.deleted_at > now() - interval '1 day';
-- Ожидаем 0.


-- ────────────────────────────────────────────────────────────
-- 3. Только теперь — код.
-- ────────────────────────────────────────────────────────────
-- Убрать SONANDSOVA_SLUG из importers/registry.py и PERSONAL_FORKS
-- (services/feed_url.py), удалить пакет importers/sonandsova/, поправить
-- _PERSONAL_FEED_SLUGS в services/intake.py и справочник имён парсеров во
-- фронтах (static/js/catalog-feeds.js, src/lib/catalog-import.ts).


-- ════════════════════════════════════════════════════════════
-- ОТКАТ (пока код ещё знает слаг `sonandsova`)
-- ════════════════════════════════════════════════════════════
-- После раздела 3 этот откат уже не работает: слага в реестре нет, и воркер
-- ответит `unknown importer`. Возврат оттуда — только выкладкой назад.
--
-- BEGIN;
-- UPDATE catalog_import.feed_sources
--    SET importer_slug    = 'sonandsova',
--        rules            = '{}'::jsonb,
--        last_feed_hash   = NULL,
--        last_sync_status = NULL,
--        last_sync_error  = NULL,
--        next_sync_at     = now(),
--        updated_at       = now()
--  WHERE company_id = 41
--    AND rules ->> 'price_from_descr' IS NOT NULL;
-- INSERT INTO catalog_import.company_importer_access (company_id, importer_slug)
--      VALUES (41, 'sonandsova')
-- ON CONFLICT DO NOTHING;
-- COMMIT;
