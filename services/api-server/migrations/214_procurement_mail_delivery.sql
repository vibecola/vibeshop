-- Сколько компаний на самом деле получили письмо о новой заявке и сколько пришли по нему.
--
-- procurement_request_notified отвечала только на «кому разослали»: строка ставится захватом
-- до отправки, и в неё попадают компании, которым письмо не уходило вовсе (почта выключена в
-- матрице, у владельца нет адреса), а сбой SMTP оставался только в логе.
--
-- email_status — итог письма этой компании:
--   sent        — наш relay (maddy) принял письмо; дальше оно в его очереди;
--   bounced     — сервер получателя отказал (письмо-отказ из ящика noreply, причина в email_error);
--   failed      — отправка упала, текст ошибки в email_error;
--   disabled    — у владельца выключена ячейка «новая заявка → почта»;
--   no_address  — у владельца нет адреса;
--   not_allowed — компания вне пилота.
-- NULL — строка записана до этой миграции, или процесс умер между захватом и отправкой.
ALTER TABLE mydb.procurement_request_notified
    ADD COLUMN IF NOT EXISTS email_status text,
    ADD COLUMN IF NOT EXISTS email_error  text,
    ADD COLUMN IF NOT EXISTS email_at     timestamptz,
    -- Наш Message-ID письма: по нему отказ, пришедший через минуты или часы, находит строку.
    ADD COLUMN IF NOT EXISTS email_message_id text;

CREATE INDEX IF NOT EXISTS idx_procurement_request_notified_message_id
    ON mydb.procurement_request_notified (email_message_id)
    WHERE email_message_id IS NOT NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'procurement_request_notified_email_status_check'
    ) THEN
        ALTER TABLE mydb.procurement_request_notified
            ADD CONSTRAINT procurement_request_notified_email_status_check
            CHECK (email_status IN ('sent', 'bounced', 'failed', 'disabled', 'no_address', 'not_allowed'));
    END IF;
END $$;

-- Первое открытие заявки компанией и откуда она пришла. viewed_at для этого не годится: это
-- водяной знак версии заявки (content_updated_at), а не время, и он двигается при каждой правке.
--   email — по ссылке из письма (?from=email), push — из системного уведомления (?from=push),
--   cabinet — из списка в кабинете или без метки.
-- Строки до этой миграции остаются с NULL: заявку открыли, но когда и откуда — неизвестно.
ALTER TABLE mydb.procurement_request_views
    ADD COLUMN IF NOT EXISTS first_viewed_at timestamptz,
    ADD COLUMN IF NOT EXISTS first_source    text;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'procurement_request_views_first_source_check'
    ) THEN
        ALTER TABLE mydb.procurement_request_views
            ADD CONSTRAINT procurement_request_views_first_source_check
            CHECK (first_source IN ('email', 'push', 'cabinet'));
    END IF;
END $$;

-- Отказы доставки: письма-отказы (DSN), которые maddy и чужие серверы шлют на наш адрес
-- отправителя, разобранные фоновым проходом по IMAP. Ключ — адрес получателя, а не
-- компания: по нему кабинет говорит человеку «письма на ваш адрес не доходят», какое бы
-- письмо (заявка, заказ, код) ни отскочило. `source_key` — Message-ID самого отказа (или
-- хэш его тела), чтобы повторный разбор того же письма не записал отказ дважды.
CREATE TABLE IF NOT EXISTS mydb.email_bounces (
    id          bigserial   PRIMARY KEY,
    source_key  text        NOT NULL UNIQUE,
    recipient   text        NOT NULL,
    message_id  text,
    status      text,
    diagnostic  text,
    permanent   boolean     NOT NULL,
    bounced_at  timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_email_bounces_recipient
    ON mydb.email_bounces (lower(recipient), bounced_at DESC);

COMMENT ON TABLE mydb.email_bounces IS
    'Отказы доставки писем (DSN), разобранные из ящика отправителя: плашка в кабинете и админка';

-- «Я проверил адрес»: плашка об отказе скрыта до следующего отказа после этого момента.
CREATE TABLE IF NOT EXISTS mydb.email_bounce_dismissals (
    user_id      integer     PRIMARY KEY REFERENCES mydb.users(id) ON DELETE CASCADE,
    dismissed_at timestamptz NOT NULL DEFAULT now()
);
