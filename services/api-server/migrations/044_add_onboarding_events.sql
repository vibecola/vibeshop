-- Таблица аналитики онбординга
CREATE TABLE IF NOT EXISTS mydb.onboarding_events (
    id         BIGSERIAL PRIMARY KEY,
    user_id    INT NOT NULL,
    role       VARCHAR(20) NOT NULL,
    step       SMALLINT NOT NULL,
    action     VARCHAR(20) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_onboarding_role_step
    ON mydb.onboarding_events (role, step, action);

CREATE INDEX IF NOT EXISTS idx_onboarding_user
    ON mydb.onboarding_events (user_id);

CREATE INDEX IF NOT EXISTS idx_onboarding_created_at
    ON mydb.onboarding_events (created_at);
