-- Добавляем тип "ландшафтный проект" в таблицу projects
-- Снимаем старый CHECK-constraint и создаём новый с тремя значениями

ALTER TABLE mydb.projects
    DROP CONSTRAINT IF EXISTS interiors_type_check,
    ADD CONSTRAINT projects_type_check CHECK (
        type = ANY (ARRAY['design_project', 'architectural_solution', 'landscape_project'])
    );
