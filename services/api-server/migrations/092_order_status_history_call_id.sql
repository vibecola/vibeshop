ALTER TABLE orders.order_status_history
    ADD COLUMN call_id INTEGER REFERENCES orders.order_calls(id) ON DELETE SET NULL;
