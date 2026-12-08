-- Добавить поле is_idea к таблице проектов
ALTER TABLE mydb.projects
    ADD COLUMN IF NOT EXISTS is_idea BOOLEAN NOT NULL DEFAULT FALSE;
