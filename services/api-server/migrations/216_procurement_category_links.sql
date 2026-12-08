-- Комплектация: связи категорий «на заказ» с товарными категориями.
--
-- Проект видят компании, у которых есть товар в категории позиции (или под ней). Изготовители
-- на заказ держат товары в «Услугах для дома» («Мебель на заказ», «Кухни на заказ»), а позиции
-- дизайнеров стоят в товарных категориях («Шкафы и стеллажи», «Кухонная мебель»). Без связи
-- такой изготовитель не видел ни одной заявки, хотя дизайнеру он нужнее всего (компания 38
-- «Маранд Мебель» не получила заявку «Мебель и освещение»).
--
-- Строка: компания с товаром в source_category_id видит позиции target_category_id — в ней самой,
-- в её поддереве и в её предках (позиция «Мебель» шире «Кухонной мебели», как и в основной
-- формуле). Связь в одну сторону: продавец готовых диванов позиции «диван на заказ» не видит.
--
-- Без внешних ключей, как company_discount_categories: слияние категорий удаляет источник, и
-- ON DELETE снял бы связь молча. Каждое чтение идёт через mydb.live_category_id.

CREATE TABLE IF NOT EXISTS mydb.procurement_category_links (
    source_category_id INT NOT NULL CHECK (source_category_id > 0),
    target_category_id INT NOT NULL CHECK (target_category_id > 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (source_category_id, target_category_id),
    CHECK (source_category_id <> target_category_id)
);

CREATE INDEX IF NOT EXISTS ix_procurement_category_links_target
    ON mydb.procurement_category_links (target_category_id);

-- Начальный набор. Вставляются только пары, где обе категории есть в базе: на чужом стенде
-- id другие, и связь с несуществующей категорией ничего бы не значила.
INSERT INTO mydb.procurement_category_links (source_category_id, target_category_id)
SELECT pair.source_id, pair.target_id
FROM (VALUES
    (579, 6),    -- Мебель на заказ → весь раздел «Мебель»
    (494, 61),   -- Кухни на заказ → Кухонная мебель
    (523, 408),  -- Прихожие на заказ → Прихожие
    (565, 488),  -- Гардеробные на заказ → Шкафы и стеллажи
    (514, 577),  -- Столовые на заказ → Обеденные столы и группы
    (595, 395)   -- Шторы на заказ → Шторы и гардины
) AS pair(source_id, target_id)
WHERE EXISTS (SELECT 1 FROM mydb.categories WHERE id = pair.source_id)
  AND EXISTS (SELECT 1 FROM mydb.categories WHERE id = pair.target_id)
ON CONFLICT DO NOTHING;

-- Открытые проекты, уже разосланные, разослать ещё раз: claim_recipients пишет только тем, кому
-- проект ещё не уходил (ON CONFLICT DO NOTHING), то есть ровно изготовителям, которых связь
-- только что добавила. Если старый api-server успеет пройти догоняющим проходом до старта
-- нового, он поставит отметку обратно без новых адресатов — проект изготовитель всё равно
-- увидит в кабинете (видимость считается на лету), не будет только письма.
UPDATE mydb.procurement_requests
SET notified_at = NULL
WHERE status = 'open' AND notified_at IS NOT NULL;
