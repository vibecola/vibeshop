BEGIN;

ALTER TABLE orders.orders
    DROP CONSTRAINT IF EXISTS orders_status_check;

ALTER TABLE orders.orders
    ADD CONSTRAINT orders_status_check CHECK (status IN (
        'new',
        'awaiting_call',
        'clarifying',
        'confirmed',
        'in_delivery',
        'completed',
        'cancelled'
    ));

ALTER TABLE orders.orders
    ALTER COLUMN status SET DEFAULT 'new';

ALTER TABLE orders.order_status_history
    DROP CONSTRAINT IF EXISTS order_status_history_from_status_check,
    DROP CONSTRAINT IF EXISTS order_status_history_to_status_check;

ALTER TABLE orders.order_status_history
    ADD CONSTRAINT order_status_history_from_status_check CHECK (
        from_status IS NULL OR from_status IN (
            'new',
            'awaiting_call',
            'clarifying',
            'confirmed',
            'in_delivery',
            'completed',
            'cancelled'
        )
    ),
    ADD CONSTRAINT order_status_history_to_status_check CHECK (to_status IN (
        'new',
        'awaiting_call',
        'clarifying',
        'confirmed',
        'in_delivery',
        'completed',
        'cancelled'
    ));

COMMIT;
