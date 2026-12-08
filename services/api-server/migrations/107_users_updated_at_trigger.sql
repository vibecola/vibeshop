-- ============================================================
-- Автообновление mydb.users.updated_at при любом UPDATE
-- (смена пароля, email и т.п. раньше не трогали updated_at)
-- ============================================================

-- Функция уже определена в миграции 006 (mydb.set_updated_at),
-- здесь подстраховываемся на случай применения миграций не по порядку.
CREATE OR REPLACE FUNCTION mydb.set_updated_at()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_users_updated_at ON mydb.users;

CREATE TRIGGER trg_users_updated_at
    BEFORE UPDATE ON mydb.users
    FOR EACH ROW EXECUTE FUNCTION mydb.set_updated_at();
