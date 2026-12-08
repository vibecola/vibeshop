-- Вложения в обсуждении заявки комплектации: фото и PDF (скрепка у поля ввода).
--
-- files — массив как у своих позиций предложения (`procurement_offer_items.custom_files`):
-- {url, thumbnail_url, kind, original_name, size_bytes}. Адреса сверены с бакетом при
-- отправке (`verify_uploaded`), как у файлов проекта и предложения.
--
-- Сообщение может быть одним вложением без подписи, поэтому текст теперь бывает пустым, но
-- только вместе с файлом. Старый api-server между миграцией и новым образом пишет текст как
-- раньше и файлов не знает: `DEFAULT '[]'` его не касается.
BEGIN;

ALTER TABLE mydb.procurement_request_messages
    ADD COLUMN IF NOT EXISTS files jsonb NOT NULL DEFAULT '[]'::jsonb;

ALTER TABLE mydb.procurement_request_messages
    DROP CONSTRAINT IF EXISTS procurement_request_messages_text_check;

ALTER TABLE mydb.procurement_request_messages
    DROP CONSTRAINT IF EXISTS procurement_request_messages_text_or_files;

ALTER TABLE mydb.procurement_request_messages
    ADD CONSTRAINT procurement_request_messages_text_or_files CHECK (
        char_length(text) <= 2000
        AND (char_length(text) >= 1 OR jsonb_array_length(files) BETWEEN 1 AND 10)
        AND jsonb_array_length(files) <= 10
    );

COMMENT ON COLUMN mydb.procurement_request_messages.files IS
    'Вложения сообщения: фото и PDF, сверенные с бакетом при отправке. Текст пуст только вместе с файлом.';

COMMIT;
