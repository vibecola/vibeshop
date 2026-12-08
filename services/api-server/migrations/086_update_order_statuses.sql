BEGIN;

-- Сначала дропаем старые constraints, потом мигрируем данные
ALTER TABLE orders.orders
    DROP CONSTRAINT IF EXISTS orders_status_check;

ALTER TABLE orders.order_status_history
    DROP CONSTRAINT IF EXISTS order_status_history_from_status_check,
    DROP CONSTRAINT IF EXISTS order_status_history_to_status_check;

-- Переименовываем clarifying → pending_customer
UPDATE orders.orders
   SET status = 'pending_customer'
 WHERE status = 'clarifying';

UPDATE orders.order_status_history
   SET from_status = 'pending_customer'
 WHERE from_status = 'clarifying';

UPDATE orders.order_status_history
   SET to_status = 'pending_customer'
 WHERE to_status = 'clarifying';

-- Добавляем новые constraints
ALTER TABLE orders.orders
    ADD CONSTRAINT orders_status_check CHECK (status IN (
        'new',
        'awaiting_call',
        'pending_customer',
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
            'pending_customer',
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
        'pending_customer',
        'confirmed',
        'preparing',
        'ready_for_pickup',
        'in_delivery',
        'completed',
        'cancelled'
    ));

-- Удаляем is_delayed и delay_reason
ALTER TABLE orders.orders
    DROP CONSTRAINT IF EXISTS orders_delay_reason_check;

ALTER TABLE orders.orders
    DROP COLUMN IF EXISTS is_delayed,
    DROP COLUMN IF EXISTS delay_reason;

COMMIT;
