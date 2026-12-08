BEGIN;

-- Подравниваем per-pair шаблон «Кухня × Минимализм» под новый каркас (миграция
-- 113): каркас уже отвечает за «редактируй фото / сохрани проёмы / фотореализм»,
-- поэтому шаблон делаем чистым ОПИСАНИЕМ СТИЛЯ без слова render и без команды
-- генерации — он лишь дополняет каркас палитрой/материалами/мебелью.
--
-- Трогаем только сид-строку (updated_by IS NULL) — ручные правки админа не затираем.

UPDATE ai.photo_prompt_templates t
SET prompt =
    'Minimalist kitchen styling: clean lines, neutral palette, matte cabinet '
 || 'fronts with hidden storage, decluttered countertops, integrated '
 || 'appliances, simple hardware, soft natural light.',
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
