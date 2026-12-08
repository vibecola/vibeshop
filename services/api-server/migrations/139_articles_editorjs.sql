-- Миграция: статьи специалистов (контент Editor.js) + фотографии статей.
--
-- Старая таблица mydb.articles (создана в 006 под редактор Quill) пуста и ни
-- одним кодом не используется — пересоздаём её под новую модель:
--   * владелец статьи — специалист (эксперт), а не произвольный пользователь;
--   * контент хранится как JSONB-документ Editor.js ({"blocks": [...]});
--   * фотографии вынесены в отдельную таблицу-реестр article_images.
--
-- Удаление статьи мягкое (deleted_at), как в остальном коде. Фотографии при
-- этом сервис удаляет физически: строки article_images и объекты в S3 — чтобы
-- удалённая статья не держала за собой файлы в хранилище.

DROP TABLE IF EXISTS mydb.articles CASCADE;

CREATE TABLE mydb.articles (
    id              BIGSERIAL PRIMARY KEY,
    specialist_id   INT NOT NULL REFERENCES mydb.specialists(id) ON DELETE CASCADE,
    title           TEXT NOT NULL DEFAULT '',
    excerpt         TEXT NOT NULL DEFAULT '',
    -- Документ Editor.js: {"blocks": [...]}
    content         JSONB NOT NULL DEFAULT '{"blocks": []}'::jsonb,
    -- Обложка: ссылка на строку article_images (FK добавлен ниже, после
    -- создания таблицы). NULL — обложки нет.
    cover_image_id  BIGINT,
    is_published    BOOLEAN NOT NULL DEFAULT false,
    published_at    TIMESTAMPTZ,
    views_count     INTEGER NOT NULL DEFAULT 0,
    -- Время чтения в минутах, пересчитывается сервером при сохранении
    reading_minutes SMALLINT NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    deleted_at      TIMESTAMPTZ
);

CREATE INDEX idx_articles_specialist ON mydb.articles(specialist_id, created_at DESC)
    WHERE deleted_at IS NULL;
CREATE INDEX idx_articles_published  ON mydb.articles(is_published, published_at DESC)
    WHERE is_published = true AND deleted_at IS NULL;

-- Фотографии статьи: обложка и все изображения, вставленные в текст.
-- Таблица — реестр владения объектами в S3: по ней сервис знает, какие файлы
-- нужно удалить из хранилища вместе со статьёй.
CREATE TABLE mydb.article_images (
    id            BIGSERIAL PRIMARY KEY,
    article_id    BIGINT NOT NULL REFERENCES mydb.articles(id) ON DELETE CASCADE,
    image_url     TEXT NOT NULL,
    thumbnail_url TEXT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_article_images_article ON mydb.article_images(article_id);

ALTER TABLE mydb.articles
    ADD CONSTRAINT articles_cover_image_fkey
    FOREIGN KEY (cover_image_id) REFERENCES mydb.article_images(id) ON DELETE SET NULL;

-- Функция mydb.set_updated_at() уже существует (создана миграцией 006)
CREATE TRIGGER articles_updated_at
    BEFORE UPDATE ON mydb.articles
    FOR EACH ROW EXECUTE FUNCTION mydb.set_updated_at();
