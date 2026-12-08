BEGIN;

-- Фикс: модель воспринимала redesign как «убрать лишнее» (decluttering), а не
-- как замену мебели. Усиливаем КОМАНДУ ЗАМЕНЫ в пределах неизменных стен.
--
-- 1) Каркас base_interior: добавляем явное «actively redesign — replace
--    furniture/cabinetry/finishes, full restyle, not just tidying». Геометрия и
--    проёмы по-прежнему фиксированы (формулировки из миграции 113 сохранены).
-- 2) Per-pair шаблон «Кухня × Минимализм»: описание стиля → команда замены.
--
-- Только сид-строки (updated_by IS NULL) — ручные правки админа не затираем.

UPDATE ai.photo_prompt_settings
SET value =
    'Edit the first image, which is the user''s real room, and use it as the '
 || 'base for the result. Do not create a new room from scratch — transform '
 || 'this exact photo. Preserve the room''s architecture precisely: keep all '
 || 'wall positions, the exact location and size of every window and door '
 || 'opening, ceiling height, and the overall floor plan and layout unchanged. '
 || 'Do not add, remove, move or resize any windows, doors or openings. Keep '
 || 'the camera angle, framing and perspective identical to the original photo. '
 || 'Within those fixed walls, actively redesign the interior: replace the '
 || 'existing furniture, cabinetry, finishes and decor with new pieces that '
 || 'match the target style — this is a full restyle, not just tidying or '
 || 'decluttering. Return a single cohesive, photorealistic photograph based on '
 || 'the original room, with natural lighting, realistic shadows, materials and '
 || 'textures.',
    updated_at = NOW()
WHERE key = 'base_interior' AND updated_by IS NULL;

UPDATE ai.photo_prompt_templates t
SET prompt =
    'Restyle the kitchen into a modern minimalist design: replace the existing '
 || 'cabinetry and furniture with new flat, handleless matte fronts in a '
 || 'neutral palette (white, light grey, warm wood accents), integrated '
 || 'appliances, concealed storage, a clean uncluttered worktop and simple '
 || 'linear lighting. Update all finishes and materials to match.',
    updated_at = NOW()
FROM mydb.rooms r, ai.photo_styles s
WHERE t.scope = 'interior'
  AND t.room_id = r.id
  AND t.style_id = s.id
  AND r.name = 'Кухня'
  AND s.slug = 'minimalism'
  AND s.scope = 'interior'
  AND t.updated_by IS NULL;

COMMIT;
