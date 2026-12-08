-- У ПОЛЫ.сom размер одной планки указан как длина × ширина × толщина в мм.
-- Строки с несколькими форматами оставляем без нормализованных длины и ширины.
ALTER TABLE mydb.compound_attribute_rules
    ADD COLUMN IF NOT EXISTS expected_parts integer
    CHECK (expected_parts BETWEEN cardinality(axes) AND 4);

INSERT INTO mydb.compound_attribute_rules (source_attribute_id, company_id, axes, unit, expected_parts)
VALUES (1086, 50, ARRAY[981, 959], 'мм', 3)
ON CONFLICT (source_attribute_id, company_id) DO NOTHING;
