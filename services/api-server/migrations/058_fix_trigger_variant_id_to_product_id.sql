-- NEC-189: update trigger function after variant_id → product_id rename

CREATE OR REPLACE FUNCTION mydb.update_product_variant_search_attributes()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE
    target_product_id INTEGER;
    new_search_attributes JSONB;
BEGIN
    IF (TG_OP = 'DELETE') THEN
        target_product_id := OLD.product_id;
    ELSE
        target_product_id := NEW.product_id;
    END IF;

    WITH attrs AS (
        SELECT
            a.name AS attr_name,
            MAX(av.display_value) AS attr_value
        FROM mydb.product_attributes pa
        JOIN mydb.attribute_values av ON pa.attribute_value_id = av.id
        JOIN mydb.attributes a ON av.attribute_id = a.id
        WHERE pa.product_id = target_product_id
        GROUP BY a.name
    )
    SELECT COALESCE(jsonb_object_agg(attr_name, attr_value), '{}'::jsonb)
    INTO new_search_attributes
    FROM attrs;

    UPDATE mydb.products
    SET search_attributes = new_search_attributes
    WHERE id = target_product_id;

    RETURN NULL;
END;
$$;
