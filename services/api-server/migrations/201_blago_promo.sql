-- Промокод БЛАГО (переделка NEC-612).
--
-- Скидка компании перестаёт менять цену на витрине: она становится промокодом
-- «БЛАГО», который применяется только в корзине и при оформлении. Охват теперь
-- задаётся выбором: все товары или выбранные категории и отдельные товары.
-- Строка «regular» («только неакционные») превращается в охват «все» с флагом
-- exclude_on_sale: смысл тот же, но флаг работает и поверх выбора категорий.
--
-- Функция mydb.product_company_discount здесь НЕ трогается: между
-- api-server-migrate и стартом нового образа ещё работает старый api-server и
-- вызывает именно её, трёхаргументную. Новая функция лежит рядом; старую
-- удалит следующая миграция, когда старого кода уже не будет.

ALTER TABLE mydb.company_discounts
    ADD COLUMN IF NOT EXISTS exclude_on_sale boolean NOT NULL DEFAULT false;

-- Строки переводятся ДО нового CHECK, иначе 'regular' его не пройдёт.
ALTER TABLE mydb.company_discounts DROP CONSTRAINT IF EXISTS company_discounts_scope_check;

UPDATE mydb.company_discounts
   SET scope = 'all', exclude_on_sale = true
 WHERE scope = 'regular';

ALTER TABLE mydb.company_discounts
    ADD CONSTRAINT company_discounts_scope_check CHECK (scope IN ('all', 'selected'));

-- Выбранные категории. Без внешнего ключа на categories: объединение категорий
-- удаляет источник, а выбор компании должен пережить это — id резолвится через
-- mydb.live_category_id в момент чтения.
CREATE TABLE IF NOT EXISTS mydb.company_discount_categories (
    discount_id int NOT NULL REFERENCES mydb.company_discounts(id) ON DELETE CASCADE,
    category_id int NOT NULL,
    PRIMARY KEY (discount_id, category_id)
);

-- Выбранные товары поштучно. Явный выбор сильнее exclude_on_sale.
CREATE TABLE IF NOT EXISTS mydb.company_discount_products (
    discount_id int NOT NULL REFERENCES mydb.company_discounts(id) ON DELETE CASCADE,
    product_id  int NOT NULL REFERENCES mydb.products(id) ON DELETE CASCADE,
    PRIMARY KEY (discount_id, product_id)
);

CREATE INDEX IF NOT EXISTS ix_company_discount_products_product
    ON mydb.company_discount_products (product_id);

-- Какой промокод лёг на заказ.
ALTER TABLE orders.orders ADD COLUMN IF NOT EXISTS promo_code text;

-- live_category_id (миграция 168) только читает, но объявлена без метки и
-- потому PARALLEL UNSAFE; функция ниже помечена PARALLEL SAFE и зовёт её.
ALTER FUNCTION mydb.live_category_id(integer) PARALLEL SAFE;

-- Скидка по промокоду для товара или NULL. Одна функция на все пути
-- (корзина, оформление, правка заказа менеджером): менеджер, добавляющий товар
-- в заказ, видит ту же действующую скидку, что и покупатель.
-- Цена отдаётся строкой: число в jsonb на стороне Python стало бы float.
CREATE OR REPLACE FUNCTION mydb.product_blago_promo(
    p_product_id int, p_group_id int, p_price numeric, p_old_price numeric
) RETURNS jsonb
    LANGUAGE sql STABLE PARALLEL SAFE
    AS $$
    SELECT jsonb_build_object(
               'id', cd.id,
               'percent', cd.percent,
               'ends_at', extract(epoch FROM cd.ends_at)::bigint,
               'price', round(p_price * (100 - cd.percent) / 100.0, 2)::text,
               'code', 'БЛАГО')
    FROM mydb.productgroup pg
    JOIN mydb.company_discounts cd ON cd.company_id = pg.company_id
    WHERE pg.id = p_group_id
      AND cd.ended_at IS NULL
      AND (cd.ends_at IS NULL OR cd.ends_at > now())
      AND p_price > 0
      -- Копеечный товар под большой скидкой не должен округлиться до нуля.
      AND round(p_price * (100 - cd.percent) / 100.0, 2) > 0
      AND (
          EXISTS (SELECT 1 FROM mydb.company_discount_products dp
                  WHERE dp.discount_id = cd.id AND dp.product_id = p_product_id)
          OR (
              NOT (cd.exclude_on_sale AND p_old_price IS NOT NULL AND p_old_price > p_price)
              AND (
                  cd.scope = 'all'
                  OR EXISTS (
                      -- Категория товара и все её предки против выбранных
                      -- (объединённые в живые) — выбор родителя берёт поддерево.
                      WITH RECURSIVE anc(id, depth) AS (
                          SELECT pg.category_id, 0
                          UNION ALL
                          SELECT c.parent_id, anc.depth + 1
                          FROM anc JOIN mydb.categories c ON c.id = anc.id
                          WHERE c.parent_id IS NOT NULL AND anc.depth < 20
                      )
                      -- Живая выбранная категория сравнивается по ключу;
                      -- через цепочку объединений резолвится только мёртвый
                      -- id — иначе live_category_id звался бы на каждую
                      -- пару (предок × выбранная) каждого товара корзины.
                      SELECT 1
                      FROM anc
                      JOIN mydb.company_discount_categories dc
                        ON dc.discount_id = cd.id AND dc.category_id = anc.id
                      UNION ALL
                      SELECT 1
                      FROM mydb.company_discount_categories dc
                      WHERE dc.discount_id = cd.id
                        AND NOT EXISTS (SELECT 1 FROM mydb.categories c0 WHERE c0.id = dc.category_id)
                        AND mydb.live_category_id(dc.category_id) IN (SELECT id FROM anc WHERE id IS NOT NULL)
                  )
              )
          )
      )
    $$;
