BEGIN;

ALTER TABLE orders.orders
    DROP COLUMN IF EXISTS delivery_lat,
    DROP COLUMN IF EXISTS delivery_lon;

COMMIT;
