-- Самостоятельная лента видео-постов: загружает компания/специалист/админ.
-- Presigned upload: запись создаётся ДО загрузки байт (pending_upload), затем
-- confirm переводит в queued, транскодер (отдельный сервис) — в processing -> ready|failed.
CREATE TABLE mydb.video_posts (
    id                  bigserial PRIMARY KEY,
    author_type         text NOT NULL CHECK (author_type IN ('company', 'specialist', 'admin')),
    author_id           bigint NOT NULL,
    title               text,
    description         text,
    status              text NOT NULL DEFAULT 'pending_upload'
                            CHECK (status IN ('pending_upload', 'queued', 'processing', 'ready', 'failed')),
    is_verified         boolean NOT NULL DEFAULT false,
    is_active           boolean NOT NULL DEFAULT true,
    source_url          text,
    duration_seconds    integer,
    poster_url          text,
    hls_master_url      text,
    error_message       text,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    deleted_at          timestamptz
);

-- source_url без NOT NULL: ключ в S3 (video-posts/{id}/original.<ext>) зависит
-- от собственного id записи, поэтому заполняется вторым UPDATE сразу после
-- INSERT ... RETURNING id (см. VideoPostRepository.create/set_source_url).

CREATE INDEX idx_video_posts_author ON mydb.video_posts (author_type, author_id)
    WHERE deleted_at IS NULL;
CREATE INDEX idx_video_posts_status ON mydb.video_posts (status)
    WHERE deleted_at IS NULL;

CREATE TRIGGER trg_video_posts_updated_at
    BEFORE UPDATE ON mydb.video_posts
    FOR EACH ROW EXECUTE FUNCTION mydb.set_updated_at();
