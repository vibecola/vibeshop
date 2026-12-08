BEGIN;

-- Редизайн падал в 404 на 99 сочетаниях из 100: шаблон промпта требовался на
-- каждую пару (комната × стиль) и (тип здания × стиль), а заведён был один —
-- «Кухня × Минимализм». Пар 12×7 + 4×4, и каждая новая комната или стиль
-- добавляли ещё ряд обязательных текстов.
--
-- Теперь описание собирается из частей: стиль отдельно, комната (или тип
-- здания) отдельно. Парный шаблон из ai.photo_prompt_templates остаётся как
-- необязательное уточнение и, если есть, заменяет собой обе части. Нет ни
-- шаблона, ни частей — сервис подставляет названия из справочников, так что
-- генерация не отказывает из-за незаполненной админки.
--
-- ref_id без внешнего ключа: он указывает в три разные таблицы (ai.photo_styles,
-- mydb.rooms, ai.building_types). Осиротевшая строка безвредна — её никто не
-- прочитает, потому что чтение идёт от существующего стиля/комнаты.
CREATE TABLE IF NOT EXISTS ai.photo_prompt_parts (
    kind       TEXT NOT NULL,
    ref_id     INT  NOT NULL,
    prompt     TEXT NOT NULL,
    updated_by BIGINT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (kind, ref_id),
    CONSTRAINT photo_prompt_parts_kind_check
        CHECK (kind IN ('style', 'room', 'building_type'))
);

-- Стили интерьера и фасада. Сиды идемпотентны и не затирают правки админов.
INSERT INTO ai.photo_prompt_parts (kind, ref_id, prompt)
SELECT 'style', s.id, v.prompt
FROM ai.photo_styles s
JOIN (VALUES
    ('minimalism',
     'Target style: modern minimalism. Flat handleless fronts, matte surfaces, a restrained neutral palette (white, light grey, warm wood accents), concealed storage, few but precise objects, clean uncluttered planes and simple linear lighting.'),
    ('modern',
     'Target style: contemporary. Calm neutral base with one or two deeper accent colours, comfortable furniture of simple geometry, natural wood and stone next to matte metal, layered lighting, soft textiles and a few well-chosen decor pieces.'),
    ('scandinavian',
     'Target style: Scandinavian. White and light grey walls, pale wood (oak, birch, ash), simple functional furniture on slim legs, natural textiles such as linen and wool, muted pastel accents, green plants and plenty of soft daylight.'),
    ('loft',
     'Target style: industrial loft. Exposed brick or raw concrete surfaces, black metal frames, reclaimed dark wood, leather upholstery, open shelving, visible pipes and track lighting with Edison-style lamps, a palette of graphite, rust and warm brown.'),
    ('classic',
     'Target style: classic. Symmetrical composition, wall mouldings and cornices, panelled fronts, carved wooden furniture, a warm palette of cream, beige and deep wood tones, a chandelier and wall sconces, heavy draped curtains.'),
    ('neoclassic',
     'Target style: neoclassical. Classical symmetry and mouldings in a lighter modern reading: light grey, ivory and dusty pastel tones, restrained panelling, elegant upholstered furniture, brass or gold accents, marble surfaces and refined lighting.'),
    ('high-tech',
     'Target style: high-tech. Glossy and metallic surfaces, glass, chrome and lacquer, strict geometry, a cool monochrome palette with white, grey and black, built-in appliances, hidden LED strip lighting and minimal decor.'),
    ('barnhouse',
     'Target facade style: barnhouse. A simple elongated volume with a gable roof without overhangs, standing-seam metal roofing continuing onto the walls, vertical timber or dark metal cladding, large panoramic glazing in dark frames, no decorative details.'),
    ('high-tech-facade',
     'Target facade style: high-tech. Smooth flat planes, large areas of glazing, metal and composite cladding panels, a cool white, grey and graphite palette, flat or low-pitched roof lines and minimal, precise detailing.'),
    ('chalet',
     'Target facade style: alpine chalet. A stone-clad ground level and timber upper walls, massive exposed wooden beams, deep roof overhangs, wooden balconies and railings, warm brown and natural stone tones.'),
    ('classic-facade',
     'Target facade style: classic. Symmetrical facade with light plaster or stone finish, cornices, pilasters and window surrounds, a pitched tiled roof, a formal entrance portico and a restrained palette of cream, sand and white.')
) AS v(slug, prompt) ON v.slug = s.slug
ON CONFLICT (kind, ref_id) DO NOTHING;

-- Комнаты. У mydb.rooms нет slug, поэтому связываем по имени (включая
-- историческую опечатку «Гостинная»).
INSERT INTO ai.photo_prompt_parts (kind, ref_id, prompt)
SELECT 'room', r.id, v.prompt
FROM mydb.rooms r
JOIN (VALUES
    ('Кухня',
     'The room is a kitchen. Furnish it as a working kitchen: base and wall cabinets, a worktop, a sink, a hob and an oven, a fridge, and a dining spot if space allows. Keep the sink, the hob, the extractor and any radiators at their current positions along the same walls, because plumbing, gas and ventilation cannot be moved.'),
    ('Спальня',
     'The room is a bedroom. Furnish it with a bed as the centrepiece, bedside tables with lamps, a wardrobe or chest of drawers, soft textiles and calm, dimmable lighting.'),
    ('Детская',
     'The room is a child''s room. Furnish it with a bed, a study desk with a chair, storage for toys and books, a play area with a soft rug, safe rounded furniture and cheerful but not garish colours.'),
    ('Ванная',
     'The room is a bathroom. Finish the walls and floor with tile or other moisture-resistant materials and furnish it with a vanity unit with a basin and mirror, a bath or shower, and storage. Keep the bath or shower, the basin, the toilet and the heated towel rail at their current positions, because plumbing cannot be moved.'),
    ('Гардеробная',
     'The room is a walk-in wardrobe. Furnish it with open shelving and hanging rails along the walls, drawers, shoe racks, a full-height mirror and even built-in lighting.'),
    ('Гостинная',
     'The room is a living room. Furnish it with a sofa and armchairs around a coffee table, a TV or media unit, shelving, a rug, curtains and layered lighting with a floor lamp.'),
    ('Гостиная',
     'The room is a living room. Furnish it with a sofa and armchairs around a coffee table, a TV or media unit, shelving, a rug, curtains and layered lighting with a floor lamp.'),
    ('Прихожая',
     'The room is an entrance hallway. Furnish it with a wardrobe or coat rack, a shoe cabinet, a bench or pouffe, a large mirror and bright even lighting, keeping the passage clear.'),
    ('Кабинет',
     'The room is a home office. Furnish it with a desk and an ergonomic chair, bookshelves or cabinets, a desk lamp and a reading armchair if space allows.'),
    ('Прачечная',
     'The room is a laundry room. Furnish it with a washing machine and a dryer, a worktop above them, a sink, cabinets for detergents, a drying rack and moisture-resistant finishes. Keep the appliances and the sink at their current positions, because plumbing cannot be moved.'),
    ('Офис',
     'The room is an office workspace. Furnish it with desks and office chairs, storage cabinets, a meeting spot, neutral durable finishes and bright even working light.'),
    ('Спортзал',
     'The room is a home gym. Furnish it with exercise equipment, a rubber or sports floor, a wall mirror, storage for weights and mats, and bright lighting.'),
    ('Терраса',
     'The space is a terrace. Furnish it with outdoor seating, a dining or coffee table, decking or outdoor tile, planters with greenery and warm outdoor lighting.')
) AS v(name, prompt) ON v.name = r.name
ON CONFLICT (kind, ref_id) DO NOTHING;

-- Типы зданий.
INSERT INTO ai.photo_prompt_parts (kind, ref_id, prompt)
SELECT 'building_type', b.id, v.prompt
FROM ai.building_types b
JOIN (VALUES
    ('house',   'The building is a private family house.'),
    ('cottage', 'The building is a country cottage.'),
    ('villa',   'The building is a large villa with a landscaped plot.'),
    ('banya',   'The building is a Russian banya, a small bathhouse with a porch.')
) AS v(slug, prompt) ON v.slug = b.slug
ON CONFLICT (kind, ref_id) DO NOTHING;

-- Каркасные настройки: отделочные материалы, реальные размеры товаров и
-- комнаты. Тексты те же, что дефолты в services/photo_generation.py.
INSERT INTO ai.photo_prompt_settings (key, value) VALUES
(
    'surface_materials_instruction',
    'Products marked [SURFACE MATERIAL] are finishing materials, not objects: their image is only a sample of the texture, colour and pattern. Never place the sample, a roll, a box or a single tile into the scene as an item. Instead, re-cover the real surface with that material — the wall, floor, backsplash or facade plane that the product''s box lies on, or the most suitable surface when no box is given — across the whole continuous plane up to its natural edges (corners, door and window frames, skirting). Follow the perspective of that plane, keep seams and the pattern repeat at true scale using the stated piece or roll size, and leave the furniture and objects standing in front of the surface untouched.'
),
(
    'product_scale_instruction',
    'Sizes listed next to products are their real physical dimensions. Render every product at exactly that size relative to the room. Judge scale from references visible in the photo: an interior door is about 200 cm tall and 80 cm wide, a kitchen worktop about 85-90 cm high, a chair seat about 45 cm, a wall socket about 30 cm above the floor, a ceiling about 250-270 cm unless stated otherwise. When a marked box is larger or smaller than the product''s true size, keep the true size and treat the box only as the position. Never stretch, squash or resize a product to fill the available space.'
),
(
    'room_dimensions_instruction',
    'Measured dimensions of this room: {dimensions}. Use them as the absolute scale reference: every piece of furniture and every product must be sized consistently with these measurements.'
)
ON CONFLICT (key) DO NOTHING;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ai_readonly') THEN
        GRANT SELECT ON ai.photo_prompt_parts TO ai_readonly;
    END IF;
END $$;

COMMIT;
