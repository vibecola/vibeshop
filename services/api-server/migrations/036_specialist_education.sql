-- migrations/036_specialist_education.sql

CREATE TABLE mydb.specialist_education (
    id          SERIAL PRIMARY KEY,
    specialist_id INT NOT NULL REFERENCES mydb.specialists(id) ON DELETE CASCADE,
    institution VARCHAR(255) NOT NULL,
    degree      VARCHAR(255),
    graduation_year SMALLINT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_specialist_education_specialist_id
    ON mydb.specialist_education(specialist_id);
