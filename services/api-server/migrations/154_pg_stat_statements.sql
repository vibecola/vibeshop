-- 154: расширение pg_stat_statements и доступ к нему для роли наблюдения.
--
-- Зачем: до этой миграции о нагрузке на базу можно было сказать только
-- «коммитов столько-то, cache hit ratio такой-то». Какой именно SQL съедает
-- время — не видно ничем: pg_stat_activity показывает лишь выполняющееся
-- прямо сейчас и не ловит запрос, который отрабатывает за 20 мс, но
-- вызывается тысячами.
--
-- Что физически появляется в базе: две вьюхи (pg_stat_statements,
-- pg_stat_statements_info) и функции pg_stat_statements_reset()/
-- pg_stat_statements(bool), плюс строка в pg_extension. Ни одной таблицы и ни
-- одной строки данных: сама статистика живёт в разделяемой памяти, а тексты
-- запросов — в файле внутри PGDATA.
--
-- ВАЖНО про порядок деплоя. Расширение создастся и без загруженной библиотеки,
-- но обращение к вьюхе будет отвечать «pg_stat_statements must be loaded via
-- shared_preload_libraries». Библиотека прописана в
-- services/postgres/postgresql.conf, и параметр читается только при СТАРТЕ
-- сервера — reload не поможет, контейнер postgres обязан быть ПЕРЕСОЗДАН.
-- Обычный `docker compose up -d` это обеспечивает (postgres →
-- postgres-bootstrap → api-server-migrate); выкатка одного лишь api-server
-- оставит базу на старом конфиге, и панели с запросами будут пусты, хотя
-- миграция пройдёт.
--
-- Падение здесь безопасно и повторяемо: миграции идут forward-only и каждая
-- в своей транзакции, ничего не записав в mydb.schema_migrations.

-- Нормализация схемы, а не просто CREATE EXTENSION.
--
-- На dev-кластере расширение уже оказалось создано вручную (ни одна миграция
-- этого не делала) и лежало в схеме mydb. Наивный вариант
--
--     CREATE EXTENSION IF NOT EXISTS pg_stat_statements SCHEMA public;
--
-- в такой ситуации МОЛЧА НИЧЕГО НЕ ДЕЛАЕТ: IF NOT EXISTS видит существующее
-- расширение и пропускает команду вместе с указанием схемы. Следующий за ним
-- GRANT на public.pg_stat_statements падал бы с «relation does not exist» и
-- блокировал весь деплой — при том что расширение на месте.
--
-- Схема обязана быть предсказуемой ещё по одной причине: SQL панели «самые
-- дорогие запросы» в Grafana статичен, и подставить туда фактическое имя
-- схемы неоткуда. Приводим к public — общепринятому месту для расширений;
-- mydb — схема приложения, и расширению там делать нечего.
DO $$
DECLARE
    ext_schema text;
BEGIN
    SELECT n.nspname
      INTO ext_schema
      FROM pg_extension e
      JOIN pg_namespace n ON n.oid = e.extnamespace
     WHERE e.extname = 'pg_stat_statements';

    IF ext_schema IS NULL THEN
        CREATE EXTENSION pg_stat_statements SCHEMA public;
        RAISE NOTICE 'pg_stat_statements создано в схеме public';
    ELSIF ext_schema <> 'public' THEN
        -- Расширение объявлено relocatable (extrelocatable = true), так что
        -- переезд — это переименование схемы у его объектов, без пересоздания
        -- и без потери накопленной статистики.
        ALTER EXTENSION pg_stat_statements SET SCHEMA public;
        RAISE NOTICE 'pg_stat_statements перенесено из схемы % в public', ext_schema;
    END IF;
END $$;

-- Роль создаётся в services/postgres/bootstrap.sql (секция grafana), который
-- отрабатывает раньше миграций. Проверка нужна, потому что bootstrap выполняет
-- секцию только если ему передали переменные: без секрета grafana_db_password
-- роли не будет, и безусловный GRANT уронил бы миграцию на ровном месте.
--
-- ОГОВОРКА: миграция forward-only и выполняется РОВНО ОДИН РАЗ. Если роль
-- появится позже (завели секрет и перезапустили bootstrap), эти гранты сами
-- не доедут — migrate уже считает файл применённым. Тогда либо выдать их
-- руками, либо завести новую миграцию. На проде это не выстрелит: без файла
-- секрета контейнер postgres-bootstrap не стартует вовсе, так что к моменту
-- миграций роль либо есть, либо не поднялся весь деплой.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'grafana_ro') THEN
        -- Только вьюхи статистики. Ни одной таблицы приложения роль не видит:
        -- панель показывает текст запроса, а не данные, которые он вернул.
        GRANT SELECT ON public.pg_stat_statements TO grafana_ro;

        -- pg_stat_statements_info — время последнего сброса счётчиков.
        -- Без него «этот запрос отработал 4 миллиона раз» не с чем соотнести:
        -- счётчики кумулятивные с момента reset, а не за окно дашборда.
        GRANT SELECT ON public.pg_stat_statements_info TO grafana_ro;

        -- USAGE без грантов на таблицы не даёт доступа ни к чему, кроме
        -- перечисленного выше.
        GRANT USAGE ON SCHEMA public TO grafana_ro;

        -- Подключаться к базе. CONNECT у PUBLIC обычно есть по умолчанию,
        -- но полагаться на дефолт в роли, весь смысл которой — узкие права,
        -- не стоит. Через format(), потому что GRANT ON DATABASE требует
        -- литерального имени: ни CURRENT_CATALOG, ни current_database() в
        -- этой позиции не принимаются.
        EXECUTE format(
            'GRANT CONNECT ON DATABASE %I TO grafana_ro',
            current_database()
        );
    ELSE
        RAISE WARNING
            'роль grafana_ro отсутствует: гранты на pg_stat_statements пропущены '
            'НАВСЕГДА (миграция применяется один раз). Если роль появится позже — '
            'выдать GRANT SELECT ON public.pg_stat_statements вручную.';
    END IF;
END $$;
