BEGIN;

DROP INDEX IF EXISTS orders.idx_orders_customer_checkout_idempotency_key;
DROP INDEX IF EXISTS idx_orders_customer_checkout_idempotency_key;

CREATE UNIQUE INDEX IF NOT EXISTS idx_orders_customer_checkout_company_idempotency_key
    ON orders.orders(customer_id, checkout_idempotency_key, company_id)
    WHERE checkout_idempotency_key IS NOT NULL;

COMMIT;
