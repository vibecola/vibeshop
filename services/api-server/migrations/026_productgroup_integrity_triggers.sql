-- Триггеры целостности для productgroup.
--
-- 1. BEFORE DELETE  — запрещает жёсткое удаление группы с товарами.
-- 2. BEFORE UPDATE  — запрещает мягкое удаление (установку deleted_at) группы с товарами.
-- 3. AFTER UPDATE   — авто-мягкое-удаление осиротевшей группы при переносе товара.
-- 4. Исправленные функции soft_delete_productgroup / restore_productgroup
--    (старые soft_delete_product / restore_product ошибочно обновляли mydb.products).

BEGIN;

-- ──────────────────────────────────────────────────────────────
-- 1. Блокировка жёсткого DELETE группы с товарами
-- ──────────────────────────────────────────────────────────────

CREATE OR REPLACE FUNCTION mydb.prevent_hard_delete_productgroup()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM mydb.products WHERE product_id = OLD.id
    ) THEN
        RAISE EXCEPTION
            'Нельзя удалить группу товаров id=% — в ней есть товары. Сначала удалите или переместите все товары.',
            OLD.id;
    END IF;
    RAISE WARNING
        'Рекомендуется использовать мягкое удаление: UPDATE mydb.productgroup SET deleted_at = NOW() WHERE id = %',
        OLD.id;
    RETURN OLD;
END;
$$;

DROP TRIGGER IF EXISTS tr_prevent_hard_delete_productgroup ON mydb.productgroup;
CREATE TRIGGER tr_prevent_hard_delete_productgroup
    BEFORE DELETE ON mydb.productgroup
    FOR EACH ROW EXECUTE FUNCTION mydb.prevent_hard_delete_productgroup();

-- ──────────────────────────────────────────────────────────────
-- 2. Блокировка мягкого удаления группы с товарами
--    (срабатывает когда deleted_at меняется NULL → NOT NULL)
-- ──────────────────────────────────────────────────────────────

CREATE OR REPLACE FUNCTION mydb.prevent_soft_delete_productgroup_with_products()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.deleted_at IS NULL AND NEW.deleted_at IS NOT NULL THEN
        IF EXISTS (
            SELECT 1 FROM mydb.products WHERE product_id = OLD.id
        ) THEN
            RAISE EXCEPTION
                'Нельзя удалить группу товаров id=% — в ней есть товары. Сначала удалите или переместите все товары.',
                OLD.id;
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS tr_prevent_soft_delete_productgroup_with_products ON mydb.productgroup;
CREATE TRIGGER tr_prevent_soft_delete_productgroup_with_products
    BEFORE UPDATE ON mydb.productgroup
    FOR EACH ROW EXECUTE FUNCTION mydb.prevent_soft_delete_productgroup_with_products();

-- ──────────────────────────────────────────────────────────────
-- 3. Авто-мягкое-удаление осиротевшей группы при переносе товара
--    Срабатывает AFTER UPDATE на mydb.products когда product_id меняется.
--    К этому моменту строка уже обновлена, поэтому EXISTS на старый group_id
--    вернёт false если товар был последним.
-- ──────────────────────────────────────────────────────────────

CREATE OR REPLACE FUNCTION mydb.auto_cleanup_orphan_productgroup()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.product_id IS DISTINCT FROM NEW.product_id THEN
        IF NOT EXISTS (
            SELECT 1 FROM mydb.products WHERE product_id = OLD.product_id
        ) THEN
            UPDATE mydb.productgroup
            SET deleted_at = NOW(), is_active = false, updated_at = NOW()
            WHERE id = OLD.product_id AND deleted_at IS NULL;
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS tr_auto_cleanup_orphan_productgroup ON mydb.products;
CREATE TRIGGER tr_auto_cleanup_orphan_productgroup
    AFTER UPDATE OF product_id ON mydb.products
    FOR EACH ROW EXECUTE FUNCTION mydb.auto_cleanup_orphan_productgroup();

-- ──────────────────────────────────────────────────────────────
-- 4. Исправленные функции для soft-delete / restore productgroup
--    (старые soft_delete_product / restore_product ошибочно
--     обновляли mydb.products, у которой нет колонки deleted_at)
-- ──────────────────────────────────────────────────────────────

CREATE OR REPLACE FUNCTION mydb.soft_delete_productgroup(p_group_id integer)
RETURNS boolean LANGUAGE plpgsql AS $$
BEGIN
    UPDATE mydb.productgroup
    SET deleted_at = NOW(), is_active = false, updated_at = NOW()
    WHERE id = p_group_id AND deleted_at IS NULL;
    RETURN FOUND;
END;
$$;

CREATE OR REPLACE FUNCTION mydb.restore_productgroup(p_group_id integer)
RETURNS boolean LANGUAGE plpgsql AS $$
BEGIN
    UPDATE mydb.productgroup
    SET deleted_at = NULL, is_active = true, updated_at = NOW()
    WHERE id = p_group_id AND deleted_at IS NOT NULL;
    RETURN FOUND;
END;
$$;

COMMIT;
