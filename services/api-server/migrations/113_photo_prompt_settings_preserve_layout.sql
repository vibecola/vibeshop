BEGIN;

-- Усиливаем каркас redesign-промпта: явно требуем РЕДАКТИРОВАТЬ присланное фото
-- как основу (а не генерить заново) и СОХРАНИТЬ проёмы — положение и размер окон,
-- дверей, планировку. Это то, что пользователь физически не меняет.
--
-- Перезаписываем только сид-значения (updated_by IS NULL) — правки админов через
-- админ-эндпоинт не трогаем. Параллельно эти же тексты лежат дефолтом в
-- app/services/photo_generation.py (_DEFAULT_PROMPT_SETTINGS).

UPDATE ai.photo_prompt_settings
SET value =
    'Edit the first image, which is the user''s real room, and use it as the '
 || 'base for the result. Do not create a new room from scratch — transform '
 || 'this exact photo. Preserve the room''s architecture precisely: keep all '
 || 'wall positions, the exact location and size of every window and door '
 || 'opening, ceiling height, and the overall floor plan and layout unchanged. '
 || 'Do not add, remove, move or resize any windows, doors or openings. Keep '
 || 'the camera angle, framing and perspective identical to the original photo. '
 || 'Only restyle the interior: change finishes, furniture, decor, materials, '
 || 'colors and lighting mood. Return a single cohesive, photorealistic '
 || 'photograph based on the original room, with natural lighting, realistic '
 || 'shadows, materials and textures.',
    updated_at = NOW()
WHERE key = 'base_interior' AND updated_by IS NULL;

UPDATE ai.photo_prompt_settings
SET value =
    'Edit the first image, which is the user''s real building, and use it as '
 || 'the base for the result. Do not create a new building from scratch — '
 || 'transform this exact photo. Preserve the building''s structure precisely: '
 || 'keep the footprint, number of floors, roofline, and the exact location and '
 || 'size of every window and door opening unchanged. Do not add, remove, move '
 || 'or resize any windows, doors or openings. Keep the camera angle, framing '
 || 'and perspective identical to the original photo. Only change the facade '
 || 'finish, materials, colors and landscaping. Return a single cohesive, '
 || 'photorealistic photograph based on the original building, with natural '
 || 'lighting and realistic materials.',
    updated_at = NOW()
WHERE key = 'base_architecture' AND updated_by IS NULL;

-- Если строк ещё нет (миграция 112 не накатана) — заводим их сразу с новым текстом.
INSERT INTO ai.photo_prompt_settings (key, value)
SELECT 'base_interior',
       'Edit the first image, which is the user''s real room, and use it as the '
    || 'base for the result. Do not create a new room from scratch — transform '
    || 'this exact photo. Preserve the room''s architecture precisely: keep all '
    || 'wall positions, the exact location and size of every window and door '
    || 'opening, ceiling height, and the overall floor plan and layout unchanged. '
    || 'Do not add, remove, move or resize any windows, doors or openings. Keep '
    || 'the camera angle, framing and perspective identical to the original photo. '
    || 'Only restyle the interior: change finishes, furniture, decor, materials, '
    || 'colors and lighting mood. Return a single cohesive, photorealistic '
    || 'photograph based on the original room, with natural lighting, realistic '
    || 'shadows, materials and textures.'
ON CONFLICT (key) DO NOTHING;

INSERT INTO ai.photo_prompt_settings (key, value)
SELECT 'base_architecture',
       'Edit the first image, which is the user''s real building, and use it as '
    || 'the base for the result. Do not create a new building from scratch — '
    || 'transform this exact photo. Preserve the building''s structure precisely: '
    || 'keep the footprint, number of floors, roofline, and the exact location and '
    || 'size of every window and door opening unchanged. Do not add, remove, move '
    || 'or resize any windows, doors or openings. Keep the camera angle, framing '
    || 'and perspective identical to the original photo. Only change the facade '
    || 'finish, materials, colors and landscaping. Return a single cohesive, '
    || 'photorealistic photograph based on the original building, with natural '
    || 'lighting and realistic materials.'
ON CONFLICT (key) DO NOTHING;

COMMIT;
