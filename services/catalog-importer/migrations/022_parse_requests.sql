-- ============================================================
-- Migration: заявка на разбор (NEC-549).
--
-- Тупик перестаёт быть перепиской с поддержкой и становится объектом со
-- статусом. До этого незнакомая ссылка объявлялась YML (detect_importer_slug
-- отдаёт DEFAULT_FEED_SLUG всему, что не Tilda и не Google Drive) и падала с
-- «В YML отсутствует элемент <shop>». Компания на Битриксе читала это как
-- «мы виноваты», и следующим её шагом было письмо или уход.
--
--   parse_requests      — сама заявка: причина, образец, статус, срок.
--   feed_sources.state  — источник, ссылку которого мы не прочитали, всё равно
--                         создаётся и ждёт парсера, а не теряется.
-- ============================================================

CREATE TABLE IF NOT EXISTS catalog_import.parse_requests (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id      INT NOT NULL,

    -- Источник, из-за которого заявка. NULL — заявка на файл, ещё не ставший
    -- источником (проба ссылки, ручная загрузка).
    --
    -- SET NULL, а не CASCADE: компания вправе удалить источник, пока мы пишем
    -- под неё парсер, и CASCADE тихо унёс бы из очереди начатую работу. Заявка
    -- переживает свой источник, связь просто обрывается.
    feed_source_id  UUID REFERENCES catalog_import.feed_sources(id) ON DELETE SET NULL,

    -- Задача, на которой всё встало. NULL, если заявка пришла с пробы ссылки:
    -- там задачи ещё нет по замыслу — проба не пишет в БД.
    job_id          UUID,

    -- Код причины из ParseIssue.code (NEC-548) плюс коды уровня источника
    -- (`format_unknown`). Без CHECK намеренно: коды заводятся вместе с
    -- парсерами, и CHECK означал бы миграцию на каждый новый код.
    code            TEXT NOT NULL,

    -- Что мы получили от компании: ссылка, которую не прочитали, и/или копия
    -- присланного файла. Оба поля необязательны: заявка по коду причины
    -- («не заполнена цена») не несёт ни того, ни другого — образец уже лежит
    -- в задаче.
    sample_url      TEXT,
    sample_path     TEXT,

    -- Что написала компания своими словами. Это единственное место, где она
    -- может сказать то, чего мы не спросили.
    comment         TEXT,

    status          TEXT NOT NULL DEFAULT 'new'
                    CHECK (status IN ('new', 'in_progress', 'waiting_company', 'done')),

    -- Чем закрывается: правилом источника (прямо в админке, без выкладки) или
    -- новым парсером (слаг в реестре и деплой). NULL — ещё не разобрали.
    -- Это поле делит очередь надвое, и по замыслу 'rule' — большая половина.
    outcome         TEXT CHECK (outcome IN ('rule', 'parser')),

    -- Срок, который видит компания. Обещание, а не расчёт: держим его отдельно
    -- от статуса, чтобы «в работе» не означало автоматически «сегодня».
    expected_at     TIMESTAMPTZ,

    -- Ответ компании при закрытии: что мы сделали и что ей теперь доступно.
    resolution      TEXT,

    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolved_at     TIMESTAMPTZ
);

-- Кабинет компании: её заявки, свежие сверху.
CREATE INDEX IF NOT EXISTS idx_parse_requests_company
    ON catalog_import.parse_requests (company_id, created_at DESC);

-- Очередь админки — только незакрытые. Частичный индекс, потому что закрытые
-- копятся навсегда, а очередь смотрит мимо них.
CREATE INDEX IF NOT EXISTS idx_parse_requests_open
    ON catalog_import.parse_requests (created_at)
    WHERE status <> 'done';

-- Состояние источника. 'active' — обычная жизнь; 'pending_parser' — ссылку мы
-- не прочитали и ждём парсера.
--
-- Отдельная колонка, а не enabled=false: выключенный источник означает
-- «разовый импорт, синхронизируйте руками», и планировщик молчит про него
-- по просьбе компании. Здесь молчание вынужденное, и как только парсер
-- выкачен, синхронизация обязана включиться сама — то есть расписание должно
-- быть сохранено, а не стёрто. Смешав два смысла в одном флаге, мы потеряли бы
-- разницу между «компания так захотела» и «мы ещё не умеем».
ALTER TABLE catalog_import.feed_sources
    ADD COLUMN IF NOT EXISTS state TEXT NOT NULL DEFAULT 'active';

DO $$
BEGIN
    ALTER TABLE catalog_import.feed_sources
        ADD CONSTRAINT feed_sources_state_check
        CHECK (state IN ('active', 'pending_parser'));
EXCEPTION
    WHEN duplicate_object THEN NULL;
END
$$;
