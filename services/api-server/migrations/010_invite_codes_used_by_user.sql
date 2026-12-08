-- migrations/010_invite_codes_used_by_user.sql
-- Хранит ссылку на пользователя, использовавшего инвайт-код,
-- чтобы можно было восстановить роль при создании профиля специалиста.

ALTER TABLE mydb.invite_codes
    ADD COLUMN used_by_user_id INTEGER REFERENCES mydb.users(id) ON DELETE SET NULL;
