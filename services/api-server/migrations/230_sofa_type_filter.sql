-- Тип дивана берётся из слоя фильтров категории 412.
DO $$
DECLARE
    sofa_type_id integer;
BEGIN
    SELECT id INTO sofa_type_id FROM mydb.attributes
    WHERE mydb.attr_value_key(name) = mydb.attr_value_key('Тип дивана');

    IF sofa_type_id IS NULL THEN
        INSERT INTO mydb.attributes (name, value_type, is_filterable, filter_type)
        VALUES ('Тип дивана', 'enum', true, 'checkbox')
        RETURNING id INTO sofa_type_id;
    ELSE
        UPDATE mydb.attributes
        SET value_type = 'enum', unit = NULL, is_filterable = true, filter_type = 'checkbox'
        WHERE id = sofa_type_id;
    END IF;

    INSERT INTO mydb.category_attributes (category_id, attribute_id)
    VALUES (412, sofa_type_id) ON CONFLICT DO NOTHING;

    INSERT INTO mydb.attribute_values (attribute_id, display_value, sort_order, is_canonical)
    VALUES (sofa_type_id, 'Прямой', 0, true),
           (sofa_type_id, 'Угловой', 1, true),
           (sofa_type_id, 'Модульный', 2, true),
           (sofa_type_id, 'С оттоманкой', 3, true)
    ON CONFLICT (attribute_id, mydb.attr_value_key(display_value)) DO UPDATE
    SET is_canonical = true;

    INSERT INTO mydb.category_filter_layer_overrides (category_id, attribute_id)
    VALUES (412, sofa_type_id) ON CONFLICT DO NOTHING;
END
$$;
