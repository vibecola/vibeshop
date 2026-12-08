-- Обсуждение заявки между дизайнером и компанией (вопросы до предложения и переписка по предложению).
BEGIN;

CREATE TABLE IF NOT EXISTS mydb.procurement_request_messages (
    id bigserial PRIMARY KEY,
    request_id bigint NOT NULL REFERENCES mydb.procurement_requests(id) ON DELETE CASCADE,
    company_id integer NOT NULL REFERENCES mydb.companies(id) ON DELETE CASCADE,
    sender_role text NOT NULL CHECK (sender_role IN ('designer', 'company')),
    text text NOT NULL CHECK (char_length(text) BETWEEN 1 AND 2000),
    quote_text text CHECK (char_length(quote_text) <= 500),
    quote_sender text CHECK (char_length(quote_sender) <= 120),
    read_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_procurement_request_messages_thread
    ON mydb.procurement_request_messages (request_id, company_id, id);

COMMENT ON TABLE mydb.procurement_request_messages IS
    'Личная переписка дизайнера и конкретной компании в рамках одной заявки комплектации';

COMMIT;
