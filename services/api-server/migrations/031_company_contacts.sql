-- Таблица контактов компании (аналог specialist_contacts)
CREATE TABLE mydb.company_contacts (
    id SERIAL PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES mydb.companies(id) ON DELETE CASCADE,
    name VARCHAR(100) NOT NULL,
    value VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_company_contacts_company_id ON mydb.company_contacts(company_id);

-- Мигрируем существующие phone_number и url в контакты
INSERT INTO mydb.company_contacts (company_id, name, value)
SELECT id, 'Телефон', phone_number
FROM mydb.companies
WHERE phone_number IS NOT NULL AND phone_number != '';

INSERT INTO mydb.company_contacts (company_id, name, value)
SELECT id, 'Сайт', url
FROM mydb.companies
WHERE url IS NOT NULL AND url != '';

-- Удаляем старые колонки
ALTER TABLE mydb.companies DROP COLUMN phone_number;
ALTER TABLE mydb.companies DROP COLUMN url;
