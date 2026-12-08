BEGIN;

ALTER TABLE orders.orders
    ADD COLUMN IF NOT EXISTS checkout_idempotency_key VARCHAR(128);

CREATE UNIQUE INDEX IF NOT EXISTS idx_orders_customer_checkout_idempotency_key
    ON orders.orders(customer_id, checkout_idempotency_key)
    WHERE checkout_idempotency_key IS NOT NULL;

COMMIT;
