-- Миграция 029: orphan productgroup удалять жёстко, убрать WARNING из prevent_hard_delete_productgroup

-- Если все товары ушли из группы, группа больше не нужна — удаляем физически.
CREATE OR REPLACE FUNCTION mydb.auto_cleanup_orphan_productgroup()
RETURNS trigger
LANGUAGE plpgsql
AS $function$
BEGIN
    IF OLD.product_id IS DISTINCT FROM NEW.product_id THEN
        IF NOT EXISTS (
            SELECT 1 FROM mydb.products WHERE product_id = OLD.product_id
        ) THEN
            DELETE FROM mydb.productgroup WHERE id = OLD.product_id;
        END IF;
    END IF;
    RETURN NEW;
END;
$function$;

-- Убираем рекомендацию soft delete — мы его больше не используем.
CREATE OR REPLACE FUNCTION mydb.prevent_hard_delete_productgroup()
RETURNS trigger
LANGUAGE plpgsql
AS $function$
BEGIN
    IF EXISTS (
        SELECT 1 FROM mydb.products WHERE product_id = OLD.id
    ) THEN
        RAISE EXCEPTION
            'Нельзя удалить группу товаров id=% — в ней есть товары. Сначала удалите или переместите все товары.',
            OLD.id;
    END IF;
    RETURN OLD;
END;
$function$;
