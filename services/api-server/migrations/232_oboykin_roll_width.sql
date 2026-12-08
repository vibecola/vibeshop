-- NEC-673. Размер рулона «Обойкин ЮГ»: ширина × длина в метрах.
-- Сохраняем ширину в миллиметрах только в отдельном слое фильтров.
INSERT INTO mydb.compound_attribute_rules (source_attribute_id, company_id, axes, unit, expected_parts)
VALUES (1105, 62, ARRAY[959], 'м', 2)
ON CONFLICT (source_attribute_id, company_id) DO NOTHING;

WITH roll_widths AS (
    SELECT p.id AS product_id, replace(parts[1], ',', '.')::numeric * 1000 AS width_mm
    FROM mydb.attribute_values av
    JOIN mydb.product_attributes pa ON pa.attribute_value_id = av.id
    JOIN mydb.products p ON p.id = pa.product_id
    JOIN mydb.productgroup pg ON pg.id = p.group_id
    CROSS JOIN LATERAL regexp_match(
        av.display_value,
        '^\s*([0-9]+(?:[.,][0-9]+)?)\s*[xх×*]\s*([0-9]+(?:[.,][0-9]+)?)\s*$',
        'i'
    ) AS parts
    WHERE av.attribute_id = 1105 AND pg.company_id = 62 AND pg.category_id = 572
      AND p.deleted_at IS NULL
      AND replace(parts[1], ',', '.')::numeric > 0
      AND replace(parts[1], ',', '.')::numeric < replace(parts[2], ',', '.')::numeric
)
INSERT INTO mydb.product_filter_values
    (product_id, attribute_id, value_text, value_num, source_attribute_id, rule)
SELECT product_id, 959, trim_scale(width_mm)::text, width_mm, 1105, 'compound'
FROM roll_widths
ON CONFLICT (product_id, attribute_id, value_text) DO NOTHING;
