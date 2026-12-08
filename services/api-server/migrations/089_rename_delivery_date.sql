BEGIN;

ALTER TABLE orders.orders
    RENAME COLUMN delivery_date_from TO delivery_date;

COMMIT;
