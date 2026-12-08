-- 155_orders_load_test_flag.sql
-- Forward-only.
--
-- Нагрузочное тестирование (k6) гоняет реальный checkout и создаёт реальные
-- заказы в orders.orders — без пометки они неотличимы от заказов настоящих
-- покупателей: попадают в кабинет компании, в письмо о новом заказе, в
-- финансовую отчётность.
--
-- NOT NULL DEFAULT false — тем же правилом, что и у kill switch'ей: отсутствие
-- значения должно читаться как «обычный заказ», а не как побочный эффект
-- неприменённой миграции.
ALTER TABLE orders.orders
    ADD COLUMN is_load_test BOOLEAN NOT NULL DEFAULT false;
