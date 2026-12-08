-- NEC-635. Ширина рулонов берётся из нормализованных значений миграции 232.
-- Привязка определяет метаданные фильтра, а override — источник fn_shirina.
INSERT INTO mydb.category_attributes (category_id, attribute_id)
SELECT c.id, a.id
FROM mydb.categories c
CROSS JOIN mydb.attributes a
WHERE c.id = 572 AND a.id = 959
  AND a.is_filterable AND a.value_type = 'number' AND a.filter_type = 'range'
ON CONFLICT (category_id, attribute_id) DO NOTHING;

INSERT INTO mydb.category_filter_layer_overrides (category_id, attribute_id)
SELECT category_id, attribute_id
FROM mydb.category_attributes
WHERE category_id = 572 AND attribute_id = 959
ON CONFLICT (category_id, attribute_id) DO NOTHING;
