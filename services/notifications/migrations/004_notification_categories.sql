CREATE TABLE notification_category_preferences (
    account_id bigint NOT NULL CHECK (account_id > 0),
    category_id text NOT NULL,
    enabled boolean NOT NULL,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (account_id, category_id)
);

ALTER TABLE campaigns ADD COLUMN category_id text NOT NULL DEFAULT 'campaign';
