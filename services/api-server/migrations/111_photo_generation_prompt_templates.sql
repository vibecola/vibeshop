BEGIN;

-- Промпт-шаблоны для redesign: пара (комната × стиль) для интерьера,
-- (тип здания × стиль) для архитектуры. prompt — на английском, может
-- содержать слот {products}, который сервис заполняет списком выбранных SKU.
CREATE TABLE IF NOT EXISTS ai.photo_prompt_templates (
    id               SERIAL PRIMARY KEY,
    scope            TEXT NOT NULL,
    room_id          INT REFERENCES mydb.rooms(id) ON DELETE CASCADE,
    building_type_id INT REFERENCES ai.building_types(id) ON DELETE CASCADE,
    style_id         INT NOT NULL REFERENCES ai.photo_styles(id) ON DELETE CASCADE,
    prompt           TEXT NOT NULL,
    is_active        BOOLEAN NOT NULL DEFAULT TRUE,
    updated_by       BIGINT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT photo_prompt_templates_scope_check
        CHECK (scope IN ('interior', 'architecture')),
    CONSTRAINT photo_prompt_templates_scope_payload_check CHECK (
        (scope = 'interior'     AND room_id IS NOT NULL AND building_type_id IS NULL)
        OR (scope = 'architecture' AND room_id IS NULL AND building_type_id IS NOT NULL)
    )
);

-- Одна активная связка на пару.
CREATE UNIQUE INDEX IF NOT EXISTS ux_photo_prompt_templates_interior
    ON ai.photo_prompt_templates(room_id, style_id)
    WHERE scope = 'interior';
CREATE UNIQUE INDEX IF NOT EXISTS ux_photo_prompt_templates_architecture
    ON ai.photo_prompt_templates(building_type_id, style_id)
    WHERE scope = 'architecture';

-- Собранный промпт сохраняем на джобе — будущий ИИ-воркер забирает его как есть.
ALTER TABLE customer.photo_generation_jobs
    ADD COLUMN IF NOT EXISTS resolved_prompt TEXT;

-- Пример-сид (английский промпт); остальные заводит админ. Per-pair шаблон —
-- ТОЛЬКО описание комнаты/стиля, без слота {products}: за товары отвечает
-- глобальный products_instruction (миграция 112), который сервис добавляет
-- отдельным блоком. Кухня × Минимализм (id берём по name/slug — зависят от данных).
INSERT INTO ai.photo_prompt_templates (scope, room_id, style_id, prompt)
SELECT 'interior', r.id, s.id,
       'Photorealistic interior render of a kitchen in a minimalist style: '
    || 'clean lines, neutral palette, hidden storage, natural light, decluttered surfaces.'
FROM mydb.rooms r, ai.photo_styles s
WHERE r.name = 'Кухня' AND s.slug = 'minimalism' AND s.scope = 'interior'
ON CONFLICT DO NOTHING;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ai_readonly') THEN
        GRANT SELECT ON ai.photo_prompt_templates TO ai_readonly;
        GRANT USAGE, SELECT ON SEQUENCE ai.photo_prompt_templates_id_seq TO ai_readonly;
    END IF;
END $$;

COMMIT;
