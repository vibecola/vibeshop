BEGIN;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ai_readonly') THEN
        GRANT USAGE ON SCHEMA customer TO ai_readonly;
        GRANT SELECT ON ALL TABLES IN SCHEMA customer TO ai_readonly;
        GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA customer TO ai_readonly;

        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'buildshop_user') THEN
            ALTER DEFAULT PRIVILEGES FOR ROLE buildshop_user IN SCHEMA customer
            GRANT SELECT ON TABLES TO ai_readonly;

            ALTER DEFAULT PRIVILEGES FOR ROLE buildshop_user IN SCHEMA customer
            GRANT USAGE, SELECT ON SEQUENCES TO ai_readonly;
        END IF;
    END IF;
END $$;

COMMIT;
