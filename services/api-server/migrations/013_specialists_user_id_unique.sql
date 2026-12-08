-- migrations/011_specialists_user_id_unique.sql
-- Один пользователь может быть привязан только к одному профилю специалиста.

ALTER TABLE mydb.specialists
    ADD CONSTRAINT specialists_user_id_unique UNIQUE (user_id);
