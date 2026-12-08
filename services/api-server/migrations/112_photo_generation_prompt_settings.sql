BEGIN;

-- Глобальный «каркас» промпта для redesign, редактируемый админами.
-- Хранится как key→value, чтобы не плодить колонки: базовый текст на scope
-- (interior/architecture) + общая инструкция про порядок входных изображений
-- и слот {products}. Per-pair описания (комната/тип × стиль) остаются в
-- ai.photo_prompt_templates; сервис склеивает каркас + per-pair + товары.
CREATE TABLE IF NOT EXISTS ai.photo_prompt_settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_by BIGINT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Сиды каркаса (английский, как и per-pair шаблоны). Идемпотентно: ON CONFLICT
-- DO NOTHING — повторный прогон не затирает правки админов.
-- Тексты сформулированы под Nano Banana (Gemini 2.5 Flash Image): естественная
-- описательная проза, явное указание что сохранить (геометрия/ракурс) и что
-- менять, требование цельного фотореалистичного кадра, опора на мульти-фото.
INSERT INTO ai.photo_prompt_settings (key, value) VALUES
(
    'base_interior',
    'Using the first image as the room to redesign, generate a new '
 || 'photorealistic interior of the same room. Keep the room structure exactly '
 || 'as in the first image: wall positions, window and door locations, ceiling '
 || 'height, floor plan, and the camera angle and perspective must stay '
 || 'identical. Only change the decoration, furniture, finishes and styling. '
 || 'Produce a single cohesive, photorealistic photograph with natural '
 || 'lighting, realistic shadows, materials and textures.'
),
(
    'base_architecture',
    'Using the first image as the building to redesign, generate a new '
 || 'photorealistic exterior of the same building. Keep the structure exactly '
 || 'as in the first image: building footprint, number of floors, window and '
 || 'door positions, roofline, and the camera angle and perspective must stay '
 || 'identical. Only change the facade finish, materials, colors and '
 || 'landscaping. Produce a single cohesive, photorealistic photograph with '
 || 'natural lighting and realistic materials.'
),
(
    'products_instruction',
    'The remaining images show specific catalog products. Place these exact '
 || 'items into the scene, preserving each product''s design, shape, color, '
 || 'material and proportions so it stays clearly recognizable. Integrate them '
 || 'naturally with correct scale, perspective and lighting. Products to '
 || 'include: {products}.'
)
ON CONFLICT (key) DO NOTHING;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ai_readonly') THEN
        GRANT SELECT ON ai.photo_prompt_settings TO ai_readonly;
    END IF;
END $$;

COMMIT;
