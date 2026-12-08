-- Добавить scope и фото к таблице стилей
ALTER TABLE mydb.ai_photo_styles
  ADD COLUMN scope VARCHAR(20) NOT NULL DEFAULT 'interior'
    CHECK (scope IN ('interior', 'architecture')),
  ADD COLUMN image_url TEXT,
  ADD COLUMN thumbnail_url TEXT;

UPDATE mydb.ai_photo_styles SET scope = 'interior';

-- Заменить уникальный ключ по name на (name, scope)
ALTER TABLE mydb.ai_photo_styles DROP CONSTRAINT ai_photo_styles_name_key;
ALTER TABLE mydb.ai_photo_styles ADD CONSTRAINT ai_photo_styles_name_scope_key UNIQUE (name, scope);

-- Добавить стили фасадов
INSERT INTO mydb.ai_photo_styles (name, slug, sort_order, is_active, scope)
VALUES
  ('Барнхаус', 'barnhouse',       10, TRUE, 'architecture'),
  ('Хай-тек',  'high-tech-facade', 20, TRUE, 'architecture'),
  ('Шале',     'chalet',          30, TRUE, 'architecture'),
  ('Классика', 'classic-facade',  40, TRUE, 'architecture');

-- Создать таблицу типов зданий
CREATE TABLE mydb.ai_building_types (
    id            SERIAL PRIMARY KEY,
    name          VARCHAR(100) NOT NULL,
    slug          VARCHAR(100) NOT NULL UNIQUE,
    sort_order    INT NOT NULL DEFAULT 0,
    is_active     BOOLEAN NOT NULL DEFAULT TRUE,
    image_url     TEXT,
    thumbnail_url TEXT
);

INSERT INTO mydb.ai_building_types (name, slug, sort_order)
VALUES
  ('Дом',     'house',   10),
  ('Коттедж', 'cottage', 20),
  ('Вилла',   'villa',   30),
  ('Баня',    'banya',   40);

-- Заменить building_type VARCHAR на building_type_id FK
ALTER TABLE customer.ai_photo_generation_requests
  DROP COLUMN building_type,
  ADD COLUMN building_type_id INT REFERENCES mydb.ai_building_types(id);
