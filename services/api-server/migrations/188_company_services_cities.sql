-- Где услуга доступна: города компании по умолчанию, свои — если уже.
--
-- У компании география уже есть (`city_company`, `is_nationwide`), и почти у
-- всех все услуги идут по тем же городам: требовать город в каждой услуге
-- значило бы вбивать один список по десять раз и разойтись с профилем на
-- первой же новой точке. Но бывает и уже: компания «по всей России» шлёт шторы
-- куда угодно, а дизайнер с образцами ездит по одному городу — такая услуга,
-- взяв географию компании, показалась бы покупателю из Владивостока.
--
-- • `city_ids` — NULL: как у компании; список: только эти города. Справочник,
--   а не текст: по «Ростову и области» приложение не отфильтрует «замер в
--   моём городе». FK на элементы массива в Postgres нет — существование
--   городов проверяет сервис при записи.
-- • `is_online` — услугу оказывают дистанционно (консультация по
--   видеосвязи): доступна в любом городе, даже у местной компании.
--
-- Свободное «Где работаете» (`area`) остаётся — это подробности («за МКАД
-- 50 ₽/км»), по ним не фильтруют.
ALTER TABLE mydb.company_services
    ADD COLUMN IF NOT EXISTS city_ids  integer[],
    ADD COLUMN IF NOT EXISTS is_online boolean NOT NULL DEFAULT false;

ALTER TABLE mydb.company_services DROP CONSTRAINT IF EXISTS company_services_city_ids_check;
ALTER TABLE mydb.company_services
    ADD CONSTRAINT company_services_city_ids_check
        CHECK (city_ids IS NULL OR cardinality(city_ids) BETWEEN 1 AND 50);
