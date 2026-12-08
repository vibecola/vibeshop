-- Migration 033: Fix product SKU uniqueness
--
-- Problem:
--   1. sku has a global UNIQUE constraint — different companies cannot share the same SKU
--   2. sku is NOT NULL — companies that don't track SKUs cannot create products
--
-- Solution:
--   1. Add company_id to products (denormalized from productgroup) for indexed lookups
--   2. Make sku nullable — NULL means "company does not track SKUs"
--   3. Convert existing empty-string SKUs to NULL
--   4. Drop global UNIQUE constraint and NOT NULL constraint
--   5. Add per-company partial unique index: (company_id, sku) WHERE sku IS NOT NULL

-- Step 1: Add company_id column to products (nullable initially for backfill)
ALTER TABLE mydb.products ADD COLUMN IF NOT EXISTS company_id INTEGER;

-- Step 2: Backfill company_id from productgroup
UPDATE mydb.products p
SET company_id = pg.company_id
FROM mydb.productgroup pg
WHERE p.product_id = pg.id;

-- Step 3: Set NOT NULL on company_id (all rows should be filled)
ALTER TABLE mydb.products ALTER COLUMN company_id SET NOT NULL;

-- Step 4: Add FK constraint
ALTER TABLE mydb.products
    ADD CONSTRAINT products_company_id_fkey
    FOREIGN KEY (company_id) REFERENCES mydb.companies(id) ON DELETE CASCADE;

-- Step 5: Make sku nullable (drop NOT NULL constraint)
ALTER TABLE mydb.products ALTER COLUMN sku DROP NOT NULL;

-- Step 6: Convert empty-string SKUs to NULL
UPDATE mydb.products SET sku = NULL WHERE sku = '';

-- Step 7: Drop global unique constraint and its index
ALTER TABLE mydb.products DROP CONSTRAINT IF EXISTS product_variants_sku_key;
DROP INDEX IF EXISTS mydb.idx_product_variants_sku;

-- Step 8: Add per-company partial unique index (only for non-NULL SKUs)
CREATE UNIQUE INDEX products_company_sku_unique
    ON mydb.products (company_id, sku)
    WHERE sku IS NOT NULL;

-- Step 9: Add index on company_id for join performance
CREATE INDEX IF NOT EXISTS idx_products_company_id ON mydb.products (company_id);

-- Step 10: Add trigger to auto-populate/sync company_id on INSERT and UPDATE
CREATE OR REPLACE FUNCTION mydb.products_set_company_id()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    -- INSERT: всегда заполняем из productgroup
    -- UPDATE: пересчитываем только если сменилась группа (product_id)
    IF TG_OP = 'INSERT' OR NEW.product_id IS DISTINCT FROM OLD.product_id THEN
        SELECT company_id INTO NEW.company_id
        FROM mydb.productgroup
        WHERE id = NEW.product_id;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_products_set_company_id ON mydb.products;
CREATE TRIGGER trg_products_set_company_id
    BEFORE INSERT OR UPDATE OF product_id ON mydb.products
    FOR EACH ROW EXECUTE FUNCTION mydb.products_set_company_id();
