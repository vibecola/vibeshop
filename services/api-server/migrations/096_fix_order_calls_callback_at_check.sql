BEGIN;

-- Дропаем все check-констрейнты на order_calls динамически
DO $$
DECLARE
    r RECORD;
BEGIN
    FOR r IN
        SELECT conname
        FROM pg_constraint
        WHERE conrelid = 'orders.order_calls'::regclass
          AND contype = 'c'
    LOOP
        EXECUTE format('ALTER TABLE orders.order_calls DROP CONSTRAINT %I', r.conname);
    END LOOP;
END;
$$;

-- result — допустимые значения
ALTER TABLE orders.order_calls
    ADD CONSTRAINT order_calls_result_check
    CHECK (result IN (
        'no_answer',
        'callback_requested',
        'confirmed',
        'cancelled'
    ));

-- callback_at разрешён только при callback_requested, но не обязателен
ALTER TABLE orders.order_calls
    ADD CONSTRAINT order_calls_callback_at_check
    CHECK (
        result = 'callback_requested'
        OR callback_at IS NULL
    );

COMMIT;
