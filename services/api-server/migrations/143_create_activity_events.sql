-- Единый append-only журнал действий веб-пользователей.
--
-- company_id / specialist_id фиксируют контекст владельца на момент события:
-- история не меняется, если профиль позже удалят или перепривяжут.
-- metadata содержит только безопасные технические детали, без токенов,
-- паролей и содержимого пользовательских объектов.

CREATE TABLE IF NOT EXISTS mydb.activity_events (
    id             BIGSERIAL PRIMARY KEY,
    actor_user_id  INTEGER NOT NULL,
    company_id     INTEGER,
    specialist_id  INTEGER,
    actor_kind     VARCHAR(32) NOT NULL,
    action         VARCHAR(32) NOT NULL,
    entity_type    VARCHAR(64) NOT NULL,
    entity_id      BIGINT,
    source         VARCHAR(32) NOT NULL DEFAULT 'web',
    metadata       JSONB NOT NULL DEFAULT '{}'::jsonb,
    ip             TEXT,
    user_agent     TEXT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_activity_events_company_created
    ON mydb.activity_events (company_id, created_at DESC)
    WHERE company_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_activity_events_specialist_created
    ON mydb.activity_events (specialist_id, created_at DESC)
    WHERE specialist_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_activity_events_user_created
    ON mydb.activity_events (actor_user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_activity_events_entity_created
    ON mydb.activity_events (entity_type, entity_id, created_at DESC);
