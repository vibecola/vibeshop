-- Установки из магазинов: первые загрузки, снапшот истории и перечитка iOS.
--
-- **Обновление приложения — не установка.** Первый настоящий файл Apple
-- (срез 2026-09-18) показал, что в отчёте «App Store Installation and Deletion»
-- событие `Install` пишется и на обновление: колонка `Download Type` различает
-- «First-time download», «Redownload» и «Manual update» / «Auto-update». Разбор
-- эту колонку не читал, и из 42 «установок» за 13–15 сентября 40 оказались
-- обновлениями, а первых загрузок было две. Строки iOS, записанные тем разбором,
-- удаляются, а отметка прочитанного среза сбрасывается — Apple держит срезы у
-- себя, и тянучка на следующем заходе перечитает их исправленным разбором.
--
-- `first_downloads` — отдельной колонкой, а не вместо `installs`: это ровно то
-- число, что App Store Connect показывает как «первые загрузки», и сверять экран
-- с консолью Apple иначе нечем. `installs` остаётся мерой, сравнимой с Android
-- (первая загрузка + повторная), и обновлений в ней больше нет. У Android
-- колонка пустая: у Google такого разреза нет, а ноль там был бы враньём.
ALTER TABLE mydb.app_store_installs
    ADD COLUMN IF NOT EXISTS first_downloads integer;

DELETE FROM mydb.app_store_installs WHERE platform = 'ios';

UPDATE mydb.app_store_report_state
SET last_instance = NULL
WHERE source = 'app_store';

-- Историю до подписки ONGOING Apple отдаёт только разовым снапшотом — отдельной
-- подпиской ONE_TIME_SNAPSHOT со своими срезами. Своя строка состояния, потому
-- что у снапшота своя отметка прочитанного: общая с ONGOING пропустила бы срезы
-- одной подписки, сравнивая их даты с датами другой.
ALTER TABLE mydb.app_store_report_state
    DROP CONSTRAINT IF EXISTS app_store_report_state_source_chk;
ALTER TABLE mydb.app_store_report_state
    ADD CONSTRAINT app_store_report_state_source_chk
        CHECK (source IN ('app_store', 'app_store_snapshot', 'google_play'));
