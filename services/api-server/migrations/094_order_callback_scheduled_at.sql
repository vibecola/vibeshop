ALTER TABLE orders.orders ADD COLUMN callback_scheduled_at TIMESTAMPTZ;

-- Backfill: для заказов в статусе callback_scheduled берём последнее запланированное время
UPDATE orders.orders o
SET callback_scheduled_at = (
    SELECT c.callback_at
    FROM orders.order_calls c
    WHERE c.order_id = o.id
      AND c.callback_at IS NOT NULL
    ORDER BY c.created_at DESC
    LIMIT 1
)
WHERE o.status = 'callback_scheduled';
