BEGIN;

-- Инвариант: ready_for_pickup только для pickup, in_delivery только для delivery
ALTER TABLE orders.orders
    DROP CONSTRAINT IF EXISTS orders_status_type_invariant;

ALTER TABLE orders.orders
    ADD CONSTRAINT orders_status_type_invariant CHECK (
        (status <> 'ready_for_pickup' OR type = 'pickup')
        AND (status <> 'in_delivery' OR type = 'delivery')
    );

COMMIT;
