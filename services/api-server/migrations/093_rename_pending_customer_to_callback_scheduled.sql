BEGIN;

ALTER TABLE orders.orders
    DROP CONSTRAINT IF EXISTS orders_status_check;

ALTER TABLE orders.order_status_history
    DROP CONSTRAINT IF EXISTS order_status_history_from_status_check,
    DROP CONSTRAINT IF EXISTS order_status_history_to_status_check;

UPDATE orders.orders
   SET status = 'callback_scheduled'
 WHERE status = 'pending_customer';

UPDATE orders.order_status_history
   SET from_status = 'callback_scheduled'
 WHERE from_status = 'pending_customer';

UPDATE orders.order_status_history
   SET to_status = 'callback_scheduled'
 WHERE to_status = 'pending_customer';

ALTER TABLE orders.orders
    ADD CONSTRAINT orders_status_check CHECK (status IN (
        'new',
        'awaiting_call',
        'callback_scheduled',
        'confirmed',
        'preparing',
        'ready_for_pickup',
        'in_delivery',
        'completed',
        'cancelled'
    ));

ALTER TABLE orders.order_status_history
    ADD CONSTRAINT order_status_history_from_status_check CHECK (
        from_status IS NULL OR from_status IN (
            'new',
            'awaiting_call',
            'callback_scheduled',
            'confirmed',
            'preparing',
            'ready_for_pickup',
            'in_delivery',
            'completed',
            'cancelled'
        )
    ),
    ADD CONSTRAINT order_status_history_to_status_check CHECK (to_status IN (
        'new',
        'awaiting_call',
        'callback_scheduled',
        'confirmed',
        'preparing',
        'ready_for_pickup',
        'in_delivery',
        'completed',
        'cancelled'
    ));

COMMIT;
