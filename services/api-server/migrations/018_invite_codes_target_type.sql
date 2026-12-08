-- migrations/018_invite_codes_target_type.sql
-- Добавляет target_type для поддержки инвайт-кодов для компаний.
-- target_type определяет, какой тип пользователя создаётся при регистрации.
-- role становится nullable (для company инвайтов роль не нужна).

ALTER TABLE mydb.invite_codes
    ADD COLUMN target_type VARCHAR(20) NOT NULL DEFAULT 'specialist'
        CHECK (target_type IN ('specialist', 'company'));

-- Снимаем старый CHECK на role и ставим новый: role обязателен только для specialist
ALTER TABLE mydb.invite_codes
    DROP CONSTRAINT IF EXISTS invite_codes_role_check;

ALTER TABLE mydb.invite_codes
    ALTER COLUMN role DROP NOT NULL;

ALTER TABLE mydb.invite_codes
    ADD CONSTRAINT invite_codes_role_check
        CHECK (
            (target_type = 'specialist' AND role IS NOT NULL AND role IN ('designer', 'expert'))
            OR
            (target_type = 'company' AND role IS NULL)
        );
