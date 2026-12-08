-- Скидки компаний (NEC-612).
--
-- Компания ставит одну скидку на свой каталог: процент, охват (все товары или
-- только неакционные) и момент окончания. Цена в mydb.products не меняется:
-- скидка считается при чтении функцией ниже, поэтому импорт, выгрузка и правка
-- товара работают с исходной ценой, а окончание скидки ничего не пишет в
-- товары.
--
-- Строка не правится на месте. Изменение закрывает действующую ('replaced') и
-- создаёт новую: на id ссылается снимок заказа, и заказ по 10% не должен
-- задним числом стать заказом по 15%.

CREATE TABLE IF NOT EXISTS mydb.company_discounts (
    id                 serial PRIMARY KEY,
    company_id         int NOT NULL REFERENCES mydb.companies(id) ON DELETE CASCADE,
    percent            int NOT NULL,
    -- 'all' — все товары; 'regular' — только те, у кого нет своей акции
    -- (old_price > price).
    scope              text NOT NULL,
    -- NULL — без срока: скидка действует, пока компания её не снимет.
    ends_at            timestamptz,
    created_at         timestamptz NOT NULL DEFAULT now(),
    created_by_user_id int REFERENCES mydb.users(id) ON DELETE SET NULL,
    ended_at           timestamptz,
    end_reason         text,
    -- Когда поиск отразил нынешнее состояние строки. NULL — ещё не отразил:
    -- строка создана или закрыта, а ресинк каталога не дошёл до Typesense.
    -- Фоновый проход повторяет его, пока не дойдёт; закрытие строки снова
    -- ставит NULL.
    index_synced_at    timestamptz,
    CHECK (percent BETWEEN 1 AND 99),
    CHECK (scope IN ('all', 'regular')),
    CHECK (end_reason IN ('expired', 'cancelled', 'replaced')),
    CHECK ((ended_at IS NULL) = (end_reason IS NULL))
);

-- Вторая действующая скидка невозможна и при двух одновременных запросах.
CREATE UNIQUE INDEX IF NOT EXISTS uq_company_discounts_active
    ON mydb.company_discounts (company_id) WHERE ended_at IS NULL;

CREATE INDEX IF NOT EXISTS ix_company_discounts_history
    ON mydb.company_discounts (company_id, created_at DESC);

-- Действующая скидка компании, применимая к этому товару, или NULL.
-- «Действует» проверяется здесь же по ends_at: карточка и заказ перестают
-- видеть скидку ровно в срок, даже если фоновый проход ещё не закрыл строку.
-- Цена отдаётся строкой: число в jsonb на стороне Python стало бы float.
CREATE OR REPLACE FUNCTION mydb.product_company_discount(
    p_group_id int, p_price numeric, p_old_price numeric
) RETURNS jsonb
    LANGUAGE sql STABLE PARALLEL SAFE
    AS $$
    SELECT jsonb_build_object(
               'id', cd.id,
               'percent', cd.percent,
               'ends_at', extract(epoch FROM cd.ends_at)::bigint,
               'price', round(p_price * (100 - cd.percent) / 100.0, 2)::text)
    FROM mydb.productgroup pg
    JOIN mydb.company_discounts cd ON cd.company_id = pg.company_id
    WHERE pg.id = p_group_id
      AND cd.ended_at IS NULL
      AND (cd.ends_at IS NULL OR cd.ends_at > now())
      AND p_price > 0
      -- Копеечный товар под большой скидкой не должен округлиться до нуля.
      AND round(p_price * (100 - cd.percent) / 100.0, 2) > 0
      AND (cd.scope = 'all' OR p_old_price IS NULL OR p_old_price <= p_price)
    $$;
