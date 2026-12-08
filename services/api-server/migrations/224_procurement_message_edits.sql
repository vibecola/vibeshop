-- Правка своих сообщений в обсуждении заявки комплектации.
-- edited_at — когда правили последний раз (экран пишет «изменено»).
-- original_text — первая редакция, ставится один раз: на экран не выходит, но сказанное
-- до правки (цена, срок) не пропадает, если о нём заспорят.
BEGIN;

ALTER TABLE mydb.procurement_request_messages
    ADD COLUMN IF NOT EXISTS edited_at timestamptz,
    ADD COLUMN IF NOT EXISTS original_text text CHECK (char_length(original_text) <= 2000);

COMMIT;
