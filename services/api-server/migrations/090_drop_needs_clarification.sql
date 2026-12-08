BEGIN;

DELETE FROM orders.order_calls WHERE result = 'needs_clarification';

COMMIT;
