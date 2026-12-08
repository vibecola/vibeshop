BEGIN;

-- Статус 'confirmed' выводится из эксплуатации: подтверждение по телефону теперь
-- сразу переводит заказ в 'preparing'. Промежуточный статус «Подтверждён» был
-- неинформативным — менеджер всё равно сразу шёл собирать товар, а лишний клик
-- в UI забывали нажимать, и данные начинали врать.
--
-- order_status_history НЕ трогаем: исторические записи (from_status / to_status =
-- 'confirmed') остаются как есть для аудита, их CHECK всё ещё разрешает это значение.

ALTER TABLE orders.orders
    DROP CONSTRAINT IF EXISTS orders_status_check;

UPDATE orders.orders
   SET status = 'preparing',
       updated_at = NOW()
 WHERE status = 'confirmed';

ALTER TABLE orders.orders
    ADD CONSTRAINT orders_status_check CHECK (status IN (
        'new',
        'awaiting_call',
        'callback_scheduled',
        'preparing',
        'ready_for_pickup',
        'in_delivery',
        'completed',
        'cancelled'
    ));

COMMIT;
