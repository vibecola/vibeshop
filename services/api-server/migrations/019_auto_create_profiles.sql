-- Разрешить пустое имя при авто-создании
ALTER TABLE mydb.specialists ALTER COLUMN full_name SET DEFAULT '';
ALTER TABLE mydb.companies ALTER COLUMN name SET DEFAULT '';

-- Аудит: кто пригласил пользователя
ALTER TABLE mydb.users ADD COLUMN IF NOT EXISTS invited_by TEXT NULL;
