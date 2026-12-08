-- Migration 035: rename mydb.products.product_id → group_id
-- The column references mydb.productgroup(id); old name was misleading.
-- CASCADE rename only affects the column name; FK/index names are renamed separately.
-- PL/pgSQL functions referencing the column by name must be recreated.

BEGIN;

-- 1. Rename column
ALTER TABLE mydb.products RENAME COLUMN product_id TO group_id;

-- 2. Rename FK constraint for clarity
ALTER TABLE mydb.products
    RENAME CONSTRAINT product_variants_product_id_fkey
    TO product_variants_group_id_fkey;

-- 3. Rename index
ALTER INDEX IF EXISTS mydb.idx_product_variants_product
    RENAME TO idx_product_variants_group;

-- 4. Recreate functions that reference column by name (they are stored as text, not
--    updated automatically by ALTER TABLE RENAME COLUMN).

CREATE OR REPLACE FUNCTION mydb.prevent_hard_delete_productgroup()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM mydb.products WHERE group_id = OLD.id
    ) THEN
        RAISE EXCEPTION
            'Нельзя удалить группу товаров id=% — в ней есть товары. Сначала удалите или переместите все товары.',
            OLD.id;
    END IF;
    RETURN OLD;
END;
$$;

CREATE OR REPLACE FUNCTION mydb.prevent_soft_delete_productgroup_with_products()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.deleted_at IS NULL AND NEW.deleted_at IS NOT NULL THEN
        IF EXISTS (
            SELECT 1 FROM mydb.products WHERE group_id = OLD.id
        ) THEN
            RAISE EXCEPTION
                'Нельзя удалить группу товаров id=% — в ней есть товары. Сначала удалите или переместите все товары.',
                OLD.id;
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION mydb.auto_cleanup_orphan_productgroup()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.group_id IS DISTINCT FROM NEW.group_id THEN
        IF NOT EXISTS (
            SELECT 1 FROM mydb.products WHERE group_id = OLD.group_id
        ) THEN
            DELETE FROM mydb.productgroup WHERE id = OLD.group_id;
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

-- 5. Recreate trigger that references the column by name (AFTER UPDATE OF <column>)
DROP TRIGGER IF EXISTS tr_auto_cleanup_orphan_productgroup ON mydb.products;
CREATE TRIGGER tr_auto_cleanup_orphan_productgroup
    AFTER UPDATE OF group_id ON mydb.products
    FOR EACH ROW EXECUTE FUNCTION mydb.auto_cleanup_orphan_productgroup();

-- 6. Recreate products_set_company_id (added in migration 033) — also references product_id
CREATE OR REPLACE FUNCTION mydb.products_set_company_id()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' OR NEW.group_id IS DISTINCT FROM OLD.group_id THEN
        SELECT company_id INTO NEW.company_id
        FROM mydb.productgroup
        WHERE id = NEW.group_id;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_products_set_company_id ON mydb.products;
CREATE TRIGGER trg_products_set_company_id
    BEFORE INSERT OR UPDATE OF group_id ON mydb.products
    FOR EACH ROW EXECUTE FUNCTION mydb.products_set_company_id();

COMMIT;
