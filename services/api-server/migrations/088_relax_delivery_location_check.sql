BEGIN;

-- Ослабляем констрейнт: для доставки достаточно только delivery_address.
-- Координаты (delivery_geo) опциональны — не у всех клиентов есть возможность
-- передать точные координаты, адрес является обязательным.
ALTER TABLE orders.orders
    DROP CONSTRAINT IF EXISTS orders_delivery_location_check;

ALTER TABLE orders.orders
    ADD CONSTRAINT orders_delivery_location_check CHECK (
        type = 'pickup'
        OR delivery_address IS NOT NULL
    );

COMMIT;
