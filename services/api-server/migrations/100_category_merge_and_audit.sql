-- 100: Обратимое объединение категорий (soft-merge) + журнал операций + аудит каталога

-- 1) categories: надгробие вместо удаления при объединении
ALTER TABLE mydb.categories
  ADD COLUMN IF NOT EXISTS merged_into_id INT REFERENCES mydb.categories(id),
  ADD COLUMN IF NOT EXISTS merged_at      TIMESTAMPTZ,
  ADD COLUMN IF NOT EXISTS merged_by      TEXT;

CREATE INDEX IF NOT EXISTS idx_categories_merged_into ON mydb.categories(merged_into_id);

-- 2) журнал операций объединения (для отката и аудита)
CREATE TABLE IF NOT EXISTS mydb.category_merges (
  id            SERIAL PRIMARY KEY,
  source_id     INT NOT NULL REFERENCES mydb.categories(id),
  target_id     INT NOT NULL REFERENCES mydb.categories(id),
  performed_by  TEXT NOT NULL,
  performed_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  status        TEXT NOT NULL DEFAULT 'active',  -- active | reverted
  reverted_at   TIMESTAMPTZ,
  reverted_by   TEXT
);

CREATE INDEX IF NOT EXISTS idx_category_merges_status ON mydb.category_merges(status);
CREATE INDEX IF NOT EXISTS idx_category_merges_source ON mydb.category_merges(source_id);

-- 3) какие группы переехали и откуда (точный откат, поддержка цепочек)
CREATE TABLE IF NOT EXISTS mydb.category_merge_items (
  merge_id         INT NOT NULL REFERENCES mydb.category_merges(id) ON DELETE CASCADE,
  productgroup_id  INT NOT NULL REFERENCES mydb.productgroup(id) ON DELETE CASCADE,
  from_category_id INT NOT NULL,
  PRIMARY KEY (merge_id, productgroup_id)
);

-- 4) общая лента аудита операций каталога (для фронтенда)
CREATE TABLE IF NOT EXISTS mydb.category_audit_log (
  id            SERIAL PRIMARY KEY,
  action        TEXT NOT NULL,    -- create | approve | merge | revert_merge | move_products | delete | update
  category_id   INT,
  category_name TEXT,
  actor         TEXT NOT NULL,
  details       JSONB,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_category_audit_created ON mydb.category_audit_log(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_category_audit_actor   ON mydb.category_audit_log(actor);
CREATE INDEX IF NOT EXISTS idx_category_audit_cat     ON mydb.category_audit_log(category_id);
