-- Своя позиция в предложении: товар, которого нет в каталоге компании на сайте.
-- У поставщика тысячи товаров, выгружена часть; ответить на заявку он должен и тем, чего у нас нет.
-- Позиция живёт только в предложении: в каталог, поиск и ленты она не попадает.
ALTER TABLE mydb.procurement_offer_items
    ALTER COLUMN product_id DROP NOT NULL,
    ADD COLUMN IF NOT EXISTS custom_name text,
    ADD COLUMN IF NOT EXISTS custom_description text,
    -- [{url, thumbnail_url, kind, original_name, size_bytes}], как файлы заявки, но без строк:
    -- позиции переписываются целиком при каждом сохранении предложения.
    ADD COLUMN IF NOT EXISTS custom_files jsonb NOT NULL DEFAULT '[]'::jsonb,
    -- «от 12 000 ₽»: точной цены своей позиции компания может не знать до разговора.
    ADD COLUMN IF NOT EXISTS price_from boolean NOT NULL DEFAULT false;

-- Либо товар каталога, либо своя позиция с названием и ценой; «от» — только у своей.
ALTER TABLE mydb.procurement_offer_items
    ADD CONSTRAINT procurement_offer_items_kind CHECK ((product_id IS NULL) = (custom_name IS NOT NULL)),
    ADD CONSTRAINT procurement_offer_items_custom_price CHECK (product_id IS NOT NULL OR price_kopecks IS NOT NULL),
    ADD CONSTRAINT procurement_offer_items_price_from CHECK (NOT price_from OR product_id IS NULL);

COMMENT ON COLUMN mydb.procurement_offer_items.custom_name IS
    'Название своей позиции (товара нет в каталоге); NULL у товара каталога';
COMMENT ON COLUMN mydb.procurement_offer_items.custom_files IS
    'Фото и PDF своей позиции: [{url, thumbnail_url, kind, original_name, size_bytes}]';
COMMENT ON COLUMN mydb.procurement_offer_items.price_from IS
    'Цена своей позиции указана как «от»';
