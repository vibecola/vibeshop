-- 128: admin-managed visual search similarity threshold

CREATE TABLE mydb.visual_search_settings (
    singleton boolean PRIMARY KEY DEFAULT TRUE CHECK (singleton),
    similarity_threshold_percent numeric(5, 2) NOT NULL DEFAULT 0
        CHECK (similarity_threshold_percent BETWEEN 0 AND 100),
    updated_by integer,
    updated_at timestamptz NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE mydb.visual_search_settings IS
    'Admin-managed settings for product visual search.';
COMMENT ON COLUMN mydb.visual_search_settings.similarity_threshold_percent IS
    'Minimum cosine similarity (1 - cosine distance), in percent.';

INSERT INTO mydb.visual_search_settings (singleton, similarity_threshold_percent)
VALUES (TRUE, 0)
ON CONFLICT (singleton) DO NOTHING;
