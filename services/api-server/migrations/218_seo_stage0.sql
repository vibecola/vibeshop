-- 218: «паутина» (SEO), этап 0 — согласие на показ в поисковиках, поля
-- проекта для подборок и справочник жилых комплексов.
--
-- 1. Согласие. Профиль специалиста с ФИО и фото на открытой странице сайта —
--    распространение персональных данных (152-ФЗ, ст. 10.1), на него нужно
--    отдельное согласие. По умолчанию его нет: страница профиля закрыта от
--    индексации, пока специалист сам не включил переключатель в кабинете.
--    `search_indexing_at` — когда включил (NULL — выключено). Каждое
--    включение и выключение пишется в журнал `specialist_search_consents`
--    вместе с версией текста согласия, IP и браузером: это доказательство,
--    что согласие давал сам специалист и на каком тексте.
--
-- 2. Поля проекта. Без них подборки «дизайн квартир в ЖК …» и «… в городе»
--    собираются только вручную, а город проекта нельзя выводить из городов
--    автора: дизайнер из Ростова делает объекты и в Краснодаре.
--    Все поля необязательны — старые проекты остаются как есть.
--
-- 3. Справочник ЖК. Не свободный текст: «Левобережье», «ЖК Левобережье» и
--    «Левобережье-2» иначе станут тремя подборками. Ведёт админ; адрес
--    подборки строится как `слова-{id}`, поэтому отдельного slug нет —
--    переименование ЖК адрес не ломает.


-- 1. Согласие специалиста --------------------------------------------------

ALTER TABLE mydb.specialists
    ADD COLUMN IF NOT EXISTS search_indexing_at timestamptz;

COMMENT ON COLUMN mydb.specialists.search_indexing_at IS
    'Когда специалист разрешил показ профиля в поисковиках (NULL — не разрешал или отозвал). Меняется только через PUT /specialists/me/search-indexing.';

CREATE TABLE IF NOT EXISTS mydb.specialist_search_consents (
    id              bigserial   PRIMARY KEY,
    specialist_id   integer     NOT NULL REFERENCES mydb.specialists(id) ON DELETE CASCADE,
    granted         boolean     NOT NULL,
    consent_version text        NOT NULL,
    actor_user_id   integer     REFERENCES mydb.users(id) ON DELETE SET NULL,
    ip              inet,
    user_agent      text,
    created_at      timestamptz NOT NULL DEFAULT now()
);

COMMENT ON TABLE mydb.specialist_search_consents IS
    'Журнал согласий на показ профиля в поисковиках (152-ФЗ ст. 10.1). Только добавление.';

CREATE INDEX IF NOT EXISTS idx_specialist_search_consents_specialist
    ON mydb.specialist_search_consents (specialist_id, created_at DESC);

-- 3. Справочник ЖК (до проектов: на него ссылается поле проекта) -----------

CREATE TABLE IF NOT EXISTS mydb.residential_complexes (
    id         serial      PRIMARY KEY,
    city_id    integer     NOT NULL REFERENCES mydb.cities(id) ON DELETE RESTRICT,
    name       varchar(150) NOT NULL CHECK (btrim(name) <> ''),
    is_active  boolean     NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

COMMENT ON TABLE mydb.residential_complexes IS
    'Справочник жилых комплексов для поля проекта и подборок «дизайн квартир в ЖК …». Ведёт админ.';

-- Один ЖК в городе — одна строка, без учёта регистра и крайних пробелов.
CREATE UNIQUE INDEX IF NOT EXISTS uq_residential_complexes_city_name
    ON mydb.residential_complexes (city_id, lower(btrim(name)));

-- 2. Поля проекта ----------------------------------------------------------

ALTER TABLE mydb.projects
    ADD COLUMN IF NOT EXISTS object_city_id integer
        REFERENCES mydb.cities(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS residential_complex_id integer
        REFERENCES mydb.residential_complexes(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS area_m2 numeric(7,1)
        CHECK (area_m2 IS NULL OR (area_m2 > 0 AND area_m2 <= 100000)),
    ADD COLUMN IF NOT EXISTS rooms_count smallint
        CHECK (rooms_count IS NULL OR (rooms_count >= 0 AND rooms_count <= 50)),
    ADD COLUMN IF NOT EXISTS object_type text
        CHECK (object_type IS NULL OR object_type IN ('apartment', 'house', 'commercial', 'other')),
    ADD COLUMN IF NOT EXISTS realization text
        CHECK (realization IS NULL OR realization IN ('realized', 'concept'));

COMMENT ON COLUMN mydb.projects.object_city_id IS
    'Город объекта (не автора). Для подборок по городам.';
COMMENT ON COLUMN mydb.projects.residential_complex_id IS
    'Жилой комплекс из справочника mydb.residential_complexes. Город ЖК и object_city_id совпадают — следит API.';
COMMENT ON COLUMN mydb.projects.area_m2 IS 'Площадь объекта, м².';
COMMENT ON COLUMN mydb.projects.rooms_count IS 'Число комнат (0 — студия).';
COMMENT ON COLUMN mydb.projects.object_type IS 'apartment | house | commercial | other.';
COMMENT ON COLUMN mydb.projects.realization IS 'realized — реализован, concept — только проект.';

CREATE INDEX IF NOT EXISTS idx_projects_object_city
    ON mydb.projects (object_city_id) WHERE object_city_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_projects_residential_complex
    ON mydb.projects (residential_complex_id) WHERE residential_complex_id IS NOT NULL;

