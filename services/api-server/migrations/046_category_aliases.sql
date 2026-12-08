CREATE TABLE mydb.category_aliases (
    id          SERIAL PRIMARY KEY,
    alias_text  VARCHAR(255) NOT NULL,
    category_id INTEGER NOT NULL REFERENCES mydb.categories(id) ON DELETE CASCADE,
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX category_aliases_alias_text_lower_idx
    ON mydb.category_aliases (lower(alias_text));
