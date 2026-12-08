-- Allow administrators to publish articles for designers who do not have an account.
ALTER TABLE mydb.articles
    ALTER COLUMN specialist_id DROP NOT NULL,
    ADD COLUMN IF NOT EXISTS created_by_admin boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS author_name text;

ALTER TABLE mydb.articles
    ADD CONSTRAINT articles_admin_author_name_check
    CHECK (NOT created_by_admin OR NULLIF(btrim(author_name), '') IS NOT NULL);

CREATE INDEX IF NOT EXISTS idx_articles_created_by_admin
    ON mydb.articles (created_at DESC)
    WHERE created_by_admin = true AND deleted_at IS NULL;
