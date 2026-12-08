-- Global Typesense stopword sets.
-- value keeps the administrator-authored representation (for example, Cyrillic),
-- while typesense_value stores the last normalized payload confirmed by Typesense.
CREATE TABLE mydb.typesense_stopwords (
    name             text PRIMARY KEY,
    value            jsonb NOT NULL,
    typesense_value  jsonb,
    created_at       timestamptz NOT NULL DEFAULT now(),
    updated_at       timestamptz NOT NULL DEFAULT now(),
    updated_by       bigint,
    CONSTRAINT typesense_stopwords_value_object
        CHECK (jsonb_typeof(value) = 'object'),
    CONSTRAINT typesense_stopwords_typesense_value_object
        CHECK (typesense_value IS NULL OR jsonb_typeof(typesense_value) = 'object')
);
