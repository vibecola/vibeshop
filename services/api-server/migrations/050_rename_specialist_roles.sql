-- Переименование ролей специалистов: designer → expert, expert → master

-- Шаг 1: снимаем CHECK constraints, которые не пропускают новые значения
ALTER TABLE mydb.invite_codes DROP CONSTRAINT invite_codes_role_check;
ALTER TABLE mydb.specialists  DROP CONSTRAINT specialists_role_check;

-- Шаг 2: expert → master (первым, чтобы не возникло коллизии)
UPDATE mydb.invite_codes SET role = 'master' WHERE role = 'expert';
UPDATE mydb.specialists  SET role = 'master' WHERE role = 'expert';

-- Шаг 3: designer → expert
UPDATE mydb.invite_codes SET role = 'expert' WHERE role = 'designer';
UPDATE mydb.specialists  SET role = 'expert' WHERE role = 'designer';

-- Шаг 4: восстанавливаем constraints с новыми значениями
ALTER TABLE mydb.invite_codes ADD CONSTRAINT invite_codes_role_check CHECK (
    (((target_type)::text = 'specialist'::text) AND (role IS NOT NULL) AND ((role)::text = ANY (ARRAY['expert'::text, 'master'::text])))
    OR
    (((target_type)::text = 'company'::text) AND (role IS NULL))
);

ALTER TABLE mydb.specialists ADD CONSTRAINT specialists_role_check CHECK (
    (role)::text = ANY (ARRAY['expert'::text, 'master'::text])
);
