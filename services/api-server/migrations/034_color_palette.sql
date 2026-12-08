-- Справочник базовых цветов с HEX-кодами (управляется администратором)
CREATE TABLE IF NOT EXISTS mydb.color_palette (
    id         SERIAL PRIMARY KEY,
    name       VARCHAR(50) NOT NULL UNIQUE,
    hex_code   CHAR(7) NOT NULL,            -- #RRGGBB
    sort_order INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO mydb.color_palette (name, hex_code, sort_order) VALUES
  ('Белый',       '#FFFFFF',  1),
  ('Чёрный',      '#000000',  2),
  ('Серый',       '#808080',  3),
  ('Красный',     '#FF0000',  4),
  ('Оранжевый',   '#FF8C00',  5),
  ('Жёлтый',      '#FFD700',  6),
  ('Зелёный',     '#228B22',  7),
  ('Голубой',     '#87CEEB',  8),
  ('Синий',       '#0000CD',  9),
  ('Фиолетовый',  '#800080', 10),
  ('Розовый',     '#FF69B4', 11),
  ('Бежевый',     '#D2B48C', 12),
  ('Коричневый',  '#8B4513', 13),
  ('Бордовый',    '#800020', 14),
  ('Золотой',     '#DAA520', 15),
  ('Серебряный',  '#C0C0C0', 16),
  ('Бирюзовый',   '#40E0D0', 17),
  ('Слоновая кость', '#FFFFF0', 18),
  ('Мультиколор', '#000000', 19)
ON CONFLICT (name) DO NOTHING;

-- Связь значения атрибута с базовым цветом
ALTER TABLE mydb.attribute_values
    ADD COLUMN IF NOT EXISTS base_color_id INT REFERENCES mydb.color_palette(id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS idx_attribute_values_base_color
    ON mydb.attribute_values(base_color_id)
    WHERE base_color_id IS NOT NULL;
