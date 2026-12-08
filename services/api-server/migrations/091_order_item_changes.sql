BEGIN;

CREATE TYPE orders.order_item_change_type AS ENUM (
    'item_added',
    'item_removed',
    'item_quantity_changed'
);

CREATE TABLE orders.order_item_changes (
    id                         BIGSERIAL PRIMARY KEY,
    order_id                   BIGINT NOT NULL REFERENCES orders.orders(id) ON DELETE CASCADE,
    change_type                orders.order_item_change_type NOT NULL,
    product_id                 INT,
    product_name_snapshot      TEXT,
    old_quantity               NUMERIC,
    new_quantity               NUMERIC,
    changed_by_company_user_id BIGINT NOT NULL,
    comment                    TEXT,
    created_at                 TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_order_item_changes_order_created
    ON orders.order_item_changes (order_id, created_at DESC);

COMMIT;
