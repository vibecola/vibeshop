BEGIN;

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

ALTER TABLE orders.order_calls
    ADD COLUMN IF NOT EXISTS company_user_id INT REFERENCES mydb.users(id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS idx_order_calls_company_user_called_at
    ON orders.order_calls(company_user_id, called_at DESC)
    WHERE company_user_id IS NOT NULL;

COMMIT;
