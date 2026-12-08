-- Переименование ролей специализаций: designer -> expert, expert -> master

-- Шаг 1: снимаем CHECK constraint, чтобы пропустить новые значения
ALTER TABLE mydb.specializations DROP CONSTRAINT specializations_role_check;

-- Шаг 2: expert -> master (сначала, чтобы не возникло коллизии)
UPDATE mydb.specializations SET role = 'master' WHERE role = 'expert';

-- Шаг 3: designer -> expert
UPDATE mydb.specializations SET role = 'expert' WHERE role = 'designer';

-- Шаг 4: возвращаем constraint с новыми значениями
ALTER TABLE mydb.specializations ADD CONSTRAINT specializations_role_check CHECK (
    (role)::text = ANY (ARRAY['expert'::text, 'master'::text])
);
