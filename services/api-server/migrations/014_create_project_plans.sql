-- migrations/014_create_project_plans.sql
-- Таблица планировок/чертежей для проектов (используется для архитектурных проектов)

CREATE TABLE mydb.project_plans (
    id            BIGSERIAL    PRIMARY KEY,
    project_id    BIGINT       NOT NULL REFERENCES mydb.projects(id) ON DELETE CASCADE,
    file_url      TEXT         NOT NULL,
    thumbnail_url TEXT,
    file_name     TEXT         NOT NULL,
    content_type  TEXT         NOT NULL,
    sort_order    INT          NOT NULL DEFAULT 0,
    created_at    TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX project_plans_project_id_sort_order_id_idx
    ON mydb.project_plans (project_id, sort_order, id);
