-- NEC-454: гранты рабочей роли api_server.
--
-- До этой миграции api-server подключался к базе под суперпользователем
-- кластера (secrets/db_user.txt == POSTGRES_USER). Роль api_server заводит
-- services/postgres/bootstrap.sql — там только LOGIN и пароль; сами гранты
-- живут здесь, потому что на свежем кластере схем mydb/customer/orders/
-- payments/support/ai на этапе bootstrap ещё не существует (их создают эти
-- же миграции), и GRANT там падал бы на первом запуске. Тот же порядок, что
-- у роли visual_search (миграция 118).
--
-- Роль получает ровно DML на шесть прикладных схем — ни DDL, ни CREATE,
-- ни владения. Чего у неё больше НЕТ: COPY ... TO PROGRAM (только
-- суперпользователь), pg_read_file/pg_read_server_files, CREATE EXTENSION,
-- доступа к схемам catalog_import и к базам glitchtip/umami/analytics.
--
-- Мигратор (api-server-migrate) остаётся под суперпользователем: он и есть
-- то, что создаёт таблицы. Это отдельный одноразовый контейнер с
-- restart: "no".
--
-- ВАЖНО: новая схема, добавленная будущей миграцией, сюда не попадёт
-- автоматически — её нужно добавить и в GRANT, и в ALTER DEFAULT PRIVILEGES
-- отдельной миграцией, иначе api-server получит permission denied.
--
-- Guard на существование роли — на случай, когда миграции гоняют без
-- bootstrap (дев-контур, локальная база). Идемпотентно.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'api_server') THEN
        RAISE NOTICE 'Роль api_server не найдена, гранты пропущены (bootstrap не запускался?)';
        RETURN;
    END IF;

    -- USAGE на public: там живут расширения (vector, postgis, pg_trgm), их
    -- типы и операторы. Без этого не выполнится ни один запрос с <=>.
    GRANT USAGE ON SCHEMA public TO api_server;

    GRANT USAGE ON SCHEMA mydb, customer, orders, payments, support, ai
        TO api_server;

    GRANT SELECT, INSERT, UPDATE, DELETE
        ON ALL TABLES IN SCHEMA mydb, customer, orders, payments, support, ai
        TO api_server;

    -- USAGE даёт nextval (serial-колонки), SELECT — currval/lastval.
    -- UPDATE (setval) намеренно не выдаётся: приложение последовательности
    -- не двигает, это операция обслуживания.
    GRANT USAGE, SELECT
        ON ALL SEQUENCES IN SCHEMA mydb, customer, orders, payments, support, ai
        TO api_server;

    -- Таблицы, которые создадут БУДУЩИЕ миграции. Владелец (грантор) — та
    -- роль, под которой ходит мигратор, то есть суперпользователь; миграция
    -- выполняется под ним же, поэтому FOR ROLE не нужен — умолчание берётся
    -- от current_user. Если мигратора когда-нибудь переведут на другую роль,
    -- эти дефолты перестанут срабатывать, и новые таблицы окажутся недоступны
    -- api-server до отдельного GRANT.
    ALTER DEFAULT PRIVILEGES IN SCHEMA mydb, customer, orders, payments, support, ai
        GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO api_server;

    ALTER DEFAULT PRIVILEGES IN SCHEMA mydb, customer, orders, payments, support, ai
        GRANT USAGE, SELECT ON SEQUENCES TO api_server;
END $$;
