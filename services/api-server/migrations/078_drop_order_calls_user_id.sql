BEGIN;

DROP INDEX IF EXISTS orders.idx_order_calls_user_called_at;

ALTER TABLE orders.order_calls
    DROP COLUMN IF EXISTS user_id;

COMMIT;
