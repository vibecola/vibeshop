-- Свой номер заказа у каждой компании.
--
-- Forward-only.
--
-- До этого компания видела в кабинете, в письме и в уведомлении `orders.id` —
-- сквозной ключ на всю платформу. Первый заказ новичка приходил с номером
-- вроде 41287, и он ничего не говорит ни менеджеру, ни покупателю по телефону:
-- по нему видно только, сколько заказов оформили все остальные. Номер обязан
-- считаться внутри компании: первый заказ компании — №1, второй — №2.
--
-- `orders.id` никуда не девается и остаётся ключом: по нему ходят все ручки,
-- диплинк письма (`/orders?order=<id>`) и связи order_items/history/calls.
-- Новая колонка — только для показа человеку.
--
-- Колонка nullable, и это осознанно. Во-первых, forward-only: строки, которые
-- успеет записать старый api-server между миграцией и подъёмом нового
-- (`api-server-migrate` отрабатывает раньше), номера не получат. Во-вторых,
-- чтение обязано переживать неприменённую миграцию — пустой номер читается как
-- «показывай id», ровно тем же правилом, что и остальные признаки в этой базе.
-- Уникальному индексу ниже это не мешает: NULL в PostgreSQL друг другу не
-- равны, и сколько угодно незаполненных строк в него помещаются.
ALTER TABLE orders.orders
    ADD COLUMN IF NOT EXISTS company_order_number INT;

COMMENT ON COLUMN orders.orders.company_order_number IS
    'Порядковый номер заказа внутри компании (1, 2, 3...). Показывается человеку вместо id';

-- Счётчик на компанию, а не MAX()+1 и не последовательность на компанию.
--
-- MAX(company_order_number) + 1 в двух параллельных checkout'ах читает одно и
-- то же число: без уникального индекса компания получила бы два заказа №7, с
-- индексом — отказ в оформлении заказа, который со стороны покупателя выглядит
-- как «корзина не работает». Строка счётчика блокируется на UPDATE, и второй
-- checkout ждёт на ней, а не на всей таблице заказов.
--
-- CREATE SEQUENCE на компанию — это DDL в момент первого заказа и несколько
-- тысяч объектов в схеме; к тому же последовательность не откатывается вместе
-- с транзакцией, и каждый неудавшийся checkout (недоступный товар, гонка
-- идемпотентности) прожигал бы номер. Здесь инкремент живёт в той же
-- транзакции, что и вставка заказа: откат возвращает номер, и нумерация у
-- компании идёт без дыр.
CREATE TABLE IF NOT EXISTS orders.company_order_counters (
    company_id  INT PRIMARY KEY REFERENCES mydb.companies(id) ON UPDATE CASCADE ON DELETE CASCADE,
    last_number INT NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE orders.company_order_counters IS
    'Последний выданный номер заказа по каждой компании; инкремент в транзакции checkout';

-- Проставляем номера уже существующим заказам — по времени создания, id как
-- тай-брейк. Считаем ВСЕ строки компании, включая удалённые (deleted_at) и
-- нагрузочные (is_load_test): пропуск любой из них сдвинул бы номера соседей,
-- а компания их уже видела в кабинете. Номер — свойство заказа на всю жизнь,
-- он не переезжает.
WITH ranked AS (
    SELECT id,
           ROW_NUMBER() OVER (PARTITION BY company_id ORDER BY created_at ASC, id ASC) AS seq
    FROM orders.orders
)
UPDATE orders.orders o
   SET company_order_number = ranked.seq
  FROM ranked
 WHERE ranked.id = o.id
   AND o.company_order_number IS NULL;

INSERT INTO orders.company_order_counters (company_id, last_number)
SELECT company_id, MAX(company_order_number)
  FROM orders.orders
 WHERE company_order_number IS NOT NULL
 GROUP BY company_id
ON CONFLICT (company_id) DO UPDATE
    SET last_number = GREATEST(company_order_counters.last_number, EXCLUDED.last_number),
        updated_at  = NOW();

CREATE UNIQUE INDEX IF NOT EXISTS idx_orders_company_order_number
    ON orders.orders(company_id, company_order_number);
