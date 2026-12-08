-- Track owner self-service edits separately from admin/system updates.
--
-- For articles and projects, the owner is a specialist. Application code sets
-- manual_edited_at only from /me self-service operations; admin operations and
-- system updates (for example article view counters) leave it unchanged.

ALTER TABLE mydb.articles
    ADD COLUMN IF NOT EXISTS manual_edited_at timestamptz;

ALTER TABLE mydb.projects
    ADD COLUMN IF NOT EXISTS manual_edited_at timestamptz;

CREATE INDEX IF NOT EXISTS idx_articles_manual_edited_at
    ON mydb.articles (manual_edited_at DESC)
    WHERE manual_edited_at IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_projects_manual_edited_at
    ON mydb.projects (manual_edited_at DESC)
    WHERE manual_edited_at IS NOT NULL;
