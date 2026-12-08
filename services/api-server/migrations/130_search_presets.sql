-- Пресеты поиска Typesense. Источник правды — эта таблица; Typesense её зеркалит.
-- Раньше пресеты жили константой PRESETS в app/typesense/setup_collections.py и
-- раскатывались только запуском setup_collections. Теперь — через admin-API.
--
-- Таблица создаётся ПУСТОЙ намеренно. На проде девять пресетов уже лежат в
-- Typesense; их переносят в БД разовым вызовом POST /admin/typesense/presets/import,
-- после чего resync с prune безопасен. См.
-- docs/plans/2026-07-17-typesense-presets-api-design.md.
CREATE TABLE mydb.search_presets (
    name        text PRIMARY KEY,
    value       jsonb NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now(),
    updated_by  bigint          -- admin_id; NULL для сервисных вызовов (X-Service-Token)
);
