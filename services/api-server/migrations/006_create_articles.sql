-- Миграция: таблица статей (контент редактора Quill)

CREATE TABLE mydb.articles (
    id           BIGSERIAL PRIMARY KEY,
    title        TEXT NOT NULL,
    slug         TEXT NOT NULL UNIQUE,
    content      TEXT,
    cover_image  TEXT,
    author_id    INT REFERENCES mydb.users(id) ON DELETE SET NULL,
    is_published BOOLEAN NOT NULL DEFAULT false,
    published_at TIMESTAMPTZ,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    deleted_at   TIMESTAMPTZ
);

CREATE INDEX idx_articles_slug        ON mydb.articles(slug);
CREATE INDEX idx_articles_published   ON mydb.articles(is_published, published_at DESC) WHERE deleted_at IS NULL;
CREATE INDEX idx_articles_author      ON mydb.articles(author_id);

-- Триггер автообновления updated_at (аналогичен остальным таблицам)
CREATE OR REPLACE FUNCTION mydb.set_updated_at()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$;

CREATE TRIGGER articles_updated_at
    BEFORE UPDATE ON mydb.articles
    FOR EACH ROW EXECUTE FUNCTION mydb.set_updated_at();
