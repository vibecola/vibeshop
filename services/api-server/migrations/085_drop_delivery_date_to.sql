BEGIN;

ALTER TABLE orders.orders
    DROP CONSTRAINT IF EXISTS orders_delivery_date_range_check;

ALTER TABLE orders.orders
    DROP COLUMN IF EXISTS delivery_date_to;

COMMIT;
