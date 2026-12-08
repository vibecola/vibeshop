-- migrations/037_specialist_education_degree_check.sql
-- Добавить CHECK constraint на поле degree в уже существующей таблице

ALTER TABLE mydb.specialist_education
    ALTER COLUMN degree TYPE VARCHAR(50),
    ADD CONSTRAINT specialist_education_degree_check CHECK (degree IN (
        'среднее_профессиональное',
        'бакалавр',
        'специалист',
        'магистр',
        'аспирантура',
        'курсы'
    ));
