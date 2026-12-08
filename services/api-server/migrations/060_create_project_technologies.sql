-- Таблица технологий и материалов проекта.
-- Хранит список строк, привязанных к проекту.

CREATE TABLE mydb.project_technologies (
    project_id   INTEGER      NOT NULL REFERENCES mydb.projects(id) ON DELETE CASCADE,
    name         VARCHAR(255) NOT NULL,
    created_at   TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    PRIMARY KEY (project_id, name),
    CHECK (length(btrim(name)) > 0)
);

CREATE INDEX project_technologies_project_id_idx
    ON mydb.project_technologies (project_id);
