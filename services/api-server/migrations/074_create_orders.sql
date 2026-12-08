BEGIN;

CREATE SCHEMA IF NOT EXISTS orders;

CREATE TABLE IF NOT EXISTS orders.orders (
    id               BIGSERIAL PRIMARY KEY,
    customer_id      BIGINT NOT NULL REFERENCES customer.oauth_accounts(id) ON DELETE RESTRICT,
    company_id       INT NOT NULL REFERENCES mydb.companies(id) ON UPDATE CASCADE ON DELETE RESTRICT,
    status           VARCHAR(32) NOT NULL DEFAULT 'awaiting_call',
    type             VARCHAR(16) NOT NULL,
    delivery_address TEXT,
    phone            VARCHAR(32) NOT NULL,
    customer_comment TEXT,
    manager_comment  TEXT,
    total_amount     NUMERIC(14, 2),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deleted_at       TIMESTAMPTZ,
    CHECK (status IN (
        'awaiting_call',
        'confirmed',
        'clarifying',
        'in_progress',
        'completed',
        'cancelled'
    )),
    CHECK (type IN ('delivery', 'pickup'))
);

CREATE TABLE IF NOT EXISTS orders.order_items (
    id               BIGSERIAL PRIMARY KEY,
    order_id         BIGINT NOT NULL REFERENCES orders.orders(id) ON DELETE CASCADE,
    product_id       INT REFERENCES mydb.products(id) ON DELETE SET NULL,
    quantity         NUMERIC(14, 3) NOT NULL,
    unit_price       NUMERIC(14, 2),
    line_total       NUMERIC(14, 2),
    product_snapshot JSONB NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (quantity > 0)
);

CREATE TABLE IF NOT EXISTS orders.order_status_history (
    id                         BIGSERIAL PRIMARY KEY,
    order_id                   BIGINT NOT NULL REFERENCES orders.orders(id) ON DELETE CASCADE,
    from_status                VARCHAR(32),
    to_status                  VARCHAR(32) NOT NULL,
    changed_by_role            VARCHAR(16) NOT NULL,
    changed_by_company_user_id INT REFERENCES mydb.users(id) ON DELETE SET NULL,
    changed_by_customer_id     BIGINT REFERENCES customer.oauth_accounts(id) ON DELETE SET NULL,
    comment                    TEXT,
    created_at                 TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (to_status IN (
        'awaiting_call',
        'confirmed',
        'clarifying',
        'in_progress',
        'completed',
        'cancelled'
    )),
    CHECK (from_status IS NULL OR from_status IN (
        'awaiting_call',
        'confirmed',
        'clarifying',
        'in_progress',
        'completed',
        'cancelled'
    )),
    CHECK (changed_by_role IN ('customer', 'company', 'system')),
    CHECK (
        (changed_by_role = 'customer' AND changed_by_customer_id IS NOT NULL)
        OR (changed_by_role = 'company' AND changed_by_company_user_id IS NOT NULL)
        OR (changed_by_role = 'system')
    )
);

CREATE INDEX IF NOT EXISTS idx_orders_company_status
    ON orders.orders(company_id, status)
    WHERE deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_orders_company_created_at
    ON orders.orders(company_id, created_at DESC)
    WHERE deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_orders_customer_id
    ON orders.orders(customer_id)
    WHERE deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_order_items_order_id
    ON orders.order_items(order_id);

CREATE INDEX IF NOT EXISTS idx_order_status_history_order_created_at
    ON orders.order_status_history(order_id, created_at DESC);

COMMIT;
