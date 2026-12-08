-- Миграция: при удалении специалиста его проекты тоже удаляются (SET NULL → CASCADE)

ALTER TABLE mydb.projects
    DROP CONSTRAINT interiors_specialist_id_fkey;

ALTER TABLE mydb.projects
    ADD CONSTRAINT projects_specialist_id_fkey
        FOREIGN KEY (specialist_id)
        REFERENCES mydb.specialists(id)
        ON DELETE CASCADE;