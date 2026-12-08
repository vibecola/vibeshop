-- NEC-670. Ширина диванов, сверенная с каталогом СОН И СОВА.
-- Страницы PDF: https://drive.google.com/file/d/1bGDCDYXfGBTJ7efPslcunX3odUHWTEH2/view
-- После выкладки пересчитать слой фильтров компании 41 штатной командой.

CREATE TABLE IF NOT EXISTS mydb.son_and_sova_verified_sofa_widths (
    group_id      integer PRIMARY KEY REFERENCES mydb.productgroup(id) ON DELETE CASCADE,
    width_mm      integer NOT NULL CHECK (width_mm > 0),
    catalog_page  integer NOT NULL CHECK (catalog_page > 0)
);

INSERT INTO mydb.son_and_sova_verified_sofa_widths (group_id, width_mm, catalog_page)
SELECT verified.group_id, verified.width_mm, verified.catalog_page
FROM (VALUES
    (119557, 2750, 61),
    (119586, 2750, 15),
    (119587, 2200, 43),
    (119594, 2200, 25),
    (119596, 3300, 45),
    (119598, 3200, 19),
    (119599, 2200, 39),
    (119604, 2000, 73),
    (119609, 2200, 47),
    (119611, 2400, 3),
    (119621, 2400, 33),
    (119631, 2600, 17),
    (119638, 2200, 35),
    (119643, 2450, 37),
    (119645, 2600, 49),
    (119647, 2450, 27),
    (119655, 2800, 55),
    (119656, 2200, 5),
    (119671, 2400, 21),
    (119687, 2600, 11),
    (119697, 2200, 67),
    (119703, 3100, 51),
    (119705, 2750, 13),
    (119708, 2600, 29),
    (119709, 2250, 23),
    (119712, 1800, 63),
    (119716, 3100, 59),
    (119722, 2800, 9),
    (119723, 2200, 65),
    (119728, 3100, 53),
    (119731, 2750, 41),
    (119739, 3315, 31),
    (119746, 2650, 7)
) AS verified(group_id, width_mm, catalog_page)
JOIN mydb.productgroup pg ON pg.id = verified.group_id
WHERE pg.company_id = 41 AND pg.category_id = 412
ON CONFLICT (group_id) DO NOTHING;
