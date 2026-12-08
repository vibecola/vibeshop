BEGIN;

CREATE SCHEMA IF NOT EXISTS support;

CREATE TABLE IF NOT EXISTS support.tickets (
    id                       BIGSERIAL PRIMARY KEY,
    user_id                  INT NOT NULL REFERENCES mydb.users(id) ON DELETE CASCADE,
    title                    VARCHAR(200) NOT NULL,
    status                   VARCHAR(16) NOT NULL DEFAULT 'new',
    assigned_to              INT REFERENCES mydb.users(id) ON DELETE SET NULL,
    internal_note            TEXT,
    internal_note_updated_by INT REFERENCES mydb.users(id) ON DELETE SET NULL,
    internal_note_updated_at TIMESTAMPTZ,
    user_last_read_id        BIGINT,
    assignee_last_read_id    BIGINT,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_message_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    closed_at                TIMESTAMPTZ,
    closed_by                INT REFERENCES mydb.users(id) ON DELETE SET NULL,
    CHECK (status IN ('new', 'in_progress', 'closed'))
);

CREATE TABLE IF NOT EXISTS support.messages (
    id          BIGSERIAL PRIMARY KEY,
    ticket_id   BIGINT NOT NULL REFERENCES support.tickets(id) ON DELETE CASCADE,
    author_id   INT REFERENCES mydb.users(id) ON DELETE SET NULL,
    author_role VARCHAR(16) NOT NULL,
    body        TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    edited_at   TIMESTAMPTZ,
    deleted_at  TIMESTAMPTZ,
    CHECK (author_role IN ('user', 'admin', 'system'))
);

CREATE TABLE IF NOT EXISTS support.media (
    id            BIGSERIAL PRIMARY KEY,
    message_id    BIGINT NOT NULL REFERENCES support.messages(id) ON DELETE CASCADE,
    url           TEXT NOT NULL,
    thumbnail_url TEXT,
    sort_order    INT NOT NULL DEFAULT 0,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS support.message_revisions (
    id            BIGSERIAL PRIMARY KEY,
    message_id    BIGINT NOT NULL REFERENCES support.messages(id) ON DELETE CASCADE,
    previous_body TEXT NOT NULL,
    editor_id     INT REFERENCES mydb.users(id) ON DELETE SET NULL,
    edited_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_support_tickets_user
    ON support.tickets(user_id, last_message_at DESC);

CREATE INDEX IF NOT EXISTS idx_support_tickets_status
    ON support.tickets(status, last_message_at DESC);

CREATE INDEX IF NOT EXISTS idx_support_tickets_assigned
    ON support.tickets(assigned_to, last_message_at DESC)
    WHERE assigned_to IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_support_messages_ticket
    ON support.messages(ticket_id, id);

CREATE INDEX IF NOT EXISTS idx_support_media_message
    ON support.media(message_id, sort_order);

CREATE INDEX IF NOT EXISTS idx_support_revisions_message
    ON support.message_revisions(message_id, edited_at DESC);

COMMIT;
