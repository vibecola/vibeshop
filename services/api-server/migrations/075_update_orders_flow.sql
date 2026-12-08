BEGIN;

-- Existing orders schema was introduced in 074_create_orders.sql.
-- This migration keeps company_id/customer_id and reshapes the order lifecycle.

ALTER TABLE orders.orders
    ADD COLUMN IF NOT EXISTS customer_name VARCHAR(255),
    ADD COLUMN IF NOT EXISTS delivery_date_from DATE,
    ADD COLUMN IF NOT EXISTS delivery_date_to DATE,
    ADD COLUMN IF NOT EXISTS is_delayed BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS delay_reason TEXT;

-- Map old statuses into the new lifecycle before replacing CHECK constraints.
UPDATE orders.orders
   SET status = CASE status
       WHEN 'in_progress' THEN 'in_delivery'
       ELSE status
   END
 WHERE status IN ('in_progress');

UPDATE orders.order_status_history
   SET from_status = CASE from_status
       WHEN 'in_progress' THEN 'in_delivery'
       ELSE from_status
   END,
       to_status = CASE to_status
       WHEN 'in_progress' THEN 'in_delivery'
       ELSE to_status
   END
 WHERE from_status IN ('in_progress')
    OR to_status IN ('in_progress');

ALTER TABLE orders.orders
    DROP CONSTRAINT IF EXISTS orders_status_check;

ALTER TABLE orders.orders
    ADD CONSTRAINT orders_status_check CHECK (status IN (
        'awaiting_call',
        'clarifying',
        'confirmed',
        'in_delivery',
        'completed',
        'cancelled'
    ));

ALTER TABLE orders.order_status_history
    DROP CONSTRAINT IF EXISTS order_status_history_from_status_check,
    DROP CONSTRAINT IF EXISTS order_status_history_to_status_check;

ALTER TABLE orders.order_status_history
    ADD CONSTRAINT order_status_history_from_status_check CHECK (
        from_status IS NULL OR from_status IN (
            'awaiting_call',
            'clarifying',
            'confirmed',
            'in_delivery',
            'completed',
            'cancelled'
        )
    ),
    ADD CONSTRAINT order_status_history_to_status_check CHECK (to_status IN (
        'awaiting_call',
        'clarifying',
        'confirmed',
        'in_delivery',
        'completed',
        'cancelled'
    ));

ALTER TABLE orders.orders
    ADD CONSTRAINT orders_delivery_date_range_check CHECK (
        delivery_date_from IS NULL
        OR delivery_date_to IS NULL
        OR delivery_date_from <= delivery_date_to
    ),
    ADD CONSTRAINT orders_delay_reason_check CHECK (
        is_delayed = FALSE
        OR delay_reason IS NOT NULL
    );

CREATE TABLE IF NOT EXISTS orders.order_calls (
    id          BIGSERIAL PRIMARY KEY,
    order_id    BIGINT NOT NULL REFERENCES orders.orders(id) ON DELETE CASCADE,
    company_user_id INT REFERENCES mydb.users(id) ON DELETE SET NULL,
    called_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    result      VARCHAR(32) NOT NULL,
    callback_at TIMESTAMPTZ,
    note        TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (result IN (
        'no_answer',
        'callback_requested',
        'needs_clarification',
        'confirmed',
        'cancelled'
    )),
    CHECK (
        (result = 'callback_requested' AND callback_at IS NOT NULL)
        OR (result <> 'callback_requested' AND callback_at IS NULL)
    )
);

CREATE INDEX IF NOT EXISTS idx_order_calls_order_called_at
    ON orders.order_calls(order_id, called_at DESC);

CREATE INDEX IF NOT EXISTS idx_orders_company_callback
    ON orders.orders(company_id, status, updated_at DESC)
    WHERE deleted_at IS NULL;

COMMIT;
