-- Исправление триггеров целостности:
--
-- 1. prevent_hard_delete_productgroup / prevent_soft_delete_productgroup_with_products:
--    Миграция 035 переименовала products.product_id → group_id, но функции не обновили.
--    Исправляем оба места.
--
-- 2. auto_cleanup_orphan_productgroup:
--    AFTER UPDATE OF product_id ON mydb.products — колонка переименована, триггер мёртв.
--    Пересоздаём с group_id.
--
-- 3. prevent_hard_delete_category:
--    Блокировала удаление при наличии ЛЮБОЙ записи в productgroup (даже пустой / soft-deleted).
--    Теперь блокирует только если в категории есть реальные товары (JOIN products).

BEGIN;

-- ──────────────────────────────────────────────────────────────
-- 1. Блокировка hard DELETE группы с товарами (product_id → group_id)
-- ──────────────────────────────────────────────────────────────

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
    RAISE WARNING
        'Рекомендуется использовать мягкое удаление: UPDATE mydb.productgroup SET deleted_at = NOW() WHERE id = %',
        OLD.id;
    RETURN OLD;
END;
$$;

-- ──────────────────────────────────────────────────────────────
-- 2. Блокировка soft DELETE группы с товарами (product_id → group_id)
-- ──────────────────────────────────────────────────────────────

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

-- ──────────────────────────────────────────────────────────────
-- 3. Авто-soft-delete осиротевшей группы при переносе товара (product_id → group_id)
-- ──────────────────────────────────────────────────────────────

CREATE OR REPLACE FUNCTION mydb.auto_cleanup_orphan_productgroup()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.group_id IS DISTINCT FROM NEW.group_id THEN
        IF NOT EXISTS (
            SELECT 1 FROM mydb.products WHERE group_id = OLD.group_id
        ) THEN
            UPDATE mydb.productgroup
            SET deleted_at = NOW(), is_active = false, updated_at = NOW()
            WHERE id = OLD.group_id AND deleted_at IS NULL;
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS tr_auto_cleanup_orphan_productgroup ON mydb.products;
CREATE TRIGGER tr_auto_cleanup_orphan_productgroup
    AFTER UPDATE OF group_id ON mydb.products
    FOR EACH ROW EXECUTE FUNCTION mydb.auto_cleanup_orphan_productgroup();

-- ──────────────────────────────────────────────────────────────
-- 4. Блокировка удаления категории — только если есть реальные товары
-- ──────────────────────────────────────────────────────────────

CREATE OR REPLACE FUNCTION mydb.prevent_hard_delete_category()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM mydb.productgroup pg
        JOIN mydb.products p ON p.group_id = pg.id
        WHERE pg.category_id = OLD.id
    ) THEN
        RAISE EXCEPTION
            'Нельзя удалить категорию "%" (id=%) — в ней есть товары. Сначала переместите или удалите все товары.',
            OLD.name, OLD.id;
    END IF;
    RETURN OLD;
END;
$$;

COMMIT;
