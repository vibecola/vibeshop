-- Allow BuildShop administrators to publish curated interiors without a specialist account.
ALTER TABLE mydb.projects
    ADD COLUMN IF NOT EXISTS created_by_admin boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS author_name text;

ALTER TABLE mydb.projects
    ADD CONSTRAINT projects_admin_author_name_check
    CHECK (NOT created_by_admin OR NULLIF(btrim(author_name), '') IS NOT NULL);

ALTER TABLE mydb.projects
    ADD CONSTRAINT projects_admin_is_idea_check
    CHECK (NOT created_by_admin OR is_idea = true);
CREATE INDEX IF NOT EXISTS idx_projects_created_by_admin
    ON mydb.projects (created_at DESC)
    WHERE created_by_admin = true AND deleted_at IS NULL;
