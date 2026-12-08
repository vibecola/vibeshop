BEGIN;

CREATE EXTENSION IF NOT EXISTS postgis;

ALTER TABLE orders.orders
    ADD COLUMN IF NOT EXISTS delivery_geo geography(Point, 4326);

ALTER TABLE orders.orders
    DROP CONSTRAINT IF EXISTS orders_delivery_location_check;

ALTER TABLE orders.orders
    ADD CONSTRAINT orders_delivery_location_check CHECK (
        type = 'pickup'
        OR (
            delivery_address IS NOT NULL
            AND delivery_geo IS NOT NULL
        )
    ) NOT VALID;

CREATE INDEX IF NOT EXISTS idx_orders_delivery_geo
    ON orders.orders USING GIST(delivery_geo)
    WHERE delivery_geo IS NOT NULL;

COMMIT;
