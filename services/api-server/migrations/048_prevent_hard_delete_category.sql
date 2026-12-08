-- Триггер целостности для categories.
--
-- BEFORE DELETE — запрещает удаление категории у которой есть активные товары.

BEGIN;

CREATE OR REPLACE FUNCTION mydb.prevent_hard_delete_category()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM mydb.productgroup
        WHERE category_id = OLD.id
    ) THEN
        RAISE EXCEPTION
            'Нельзя удалить категорию "%" (id=%) — в ней есть активные товары. Сначала переместите или удалите все товары.',
            OLD.name, OLD.id;
    END IF;
    RETURN OLD;
END;
$$;

DROP TRIGGER IF EXISTS tr_prevent_hard_delete_category ON mydb.categories;
CREATE TRIGGER tr_prevent_hard_delete_category
    BEFORE DELETE ON mydb.categories
    FOR EACH ROW EXECUTE FUNCTION mydb.prevent_hard_delete_category();

COMMIT;
