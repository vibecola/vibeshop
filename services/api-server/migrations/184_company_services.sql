-- Услуги компании: «выезд дизайнера с образцами», «замер», «ремонт под ключ».
--
-- До этого такие предложения жили в каталоге как товары с минимальной ценой,
-- потому что у товара цена обязательна для публикации, а у услуги её часто
-- нет («бесплатно при заказе», «по запросу»). Услуга — это не товар: у неё
-- нет фото, категории и остатка, зато есть условия и формат цены.
--
-- Одна таблица, без словаря: у компании 5–15 услуг, набор у всех разный,
-- и канон здесь не нужен — единообразие карточек даёт `kind` (тип из
-- фиксированного списка в app/models/company_services.py), а свободное
-- название остаётся названием.
--
-- Цена — рубли целым числом, как в дизайне прайса мастера
-- (docs/plans/2026-09-24-master-works-design.md): это ориентир «от 1500»,
-- а не сумма к оплате, и копейки только множили бы ошибки в кабинете.
--
-- Дизайн: docs/plans/2026-09-25-company-services-design.md.
CREATE TABLE IF NOT EXISTS mydb.company_services (
    id           serial PRIMARY KEY,
    company_id   integer NOT NULL REFERENCES mydb.companies(id) ON DELETE CASCADE,
    -- Тип услуги. Список и подписи — в app/models/company_services.py.
    kind         text NOT NULL CHECK (kind IN (
                     'consultation', 'measurement', 'design', 'tailoring',
                     'delivery', 'installation', 'repair', 'other'
                 )),
    name         varchar(120) NOT NULL,
    description  varchar(600),
    -- free: бесплатно; fixed: ровно N ₽; from: от N ₽; on_request: цена по
    -- запросу. Число есть только у fixed и from.
    price_type   text NOT NULL CHECK (price_type IN ('free', 'fixed', 'from', 'on_request')),
    price_rub    integer,
    -- За что взята цена: за выезд, за м², за пог. м, за час, за шт., за объект,
    -- за проект. Только при числовой цене.
    unit         text CHECK (unit IN ('visit', 'sqm', 'meter', 'hour', 'piece', 'object', 'project')),
    position     integer NOT NULL DEFAULT 0,
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now(),
    CHECK (price_rub IS NULL OR price_rub > 0),
    CHECK ((price_type IN ('fixed', 'from')) = (price_rub IS NOT NULL)),
    CHECK (unit IS NULL OR price_rub IS NOT NULL)
);

CREATE INDEX IF NOT EXISTS idx_company_services_company
    ON mydb.company_services (company_id, position, id);
