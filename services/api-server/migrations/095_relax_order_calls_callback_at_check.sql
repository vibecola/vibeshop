BEGIN;

ALTER TABLE orders.order_calls
    DROP CONSTRAINT IF EXISTS order_calls_check1;

ALTER TABLE orders.order_calls
    ADD CONSTRAINT order_calls_callback_at_check
    CHECK (
        result = 'callback_requested'
        OR callback_at IS NULL
    );

COMMIT;
