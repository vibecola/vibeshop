-- Добавить thumbnail_url в rooms и categories
ALTER TABLE mydb.rooms
    ADD COLUMN IF NOT EXISTS thumbnail_url TEXT;

ALTER TABLE mydb.categories
    ADD COLUMN IF NOT EXISTS thumbnail_url TEXT;
