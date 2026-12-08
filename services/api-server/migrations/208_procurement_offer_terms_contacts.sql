-- Предложение компании: одно поле условий вместо трёх и дата поставки; контакты компании
-- для выбора менеджера в предложении.
ALTER TABLE mydb.procurement_offers
    ADD COLUMN IF NOT EXISTS terms text,
    ADD COLUMN IF NOT EXISTS delivery_date date;

COMMENT ON COLUMN mydb.procurement_offers.terms IS
    'Условия одним текстом (доставка, оплата, сервис); заменяет delivery_terms, service_terms и comment';
COMMENT ON COLUMN mydb.procurement_offers.delivery_date IS
    'Когда компания может поставить товары';

CREATE TABLE IF NOT EXISTS mydb.procurement_company_contacts (
    id         bigserial PRIMARY KEY,
    company_id bigint NOT NULL REFERENCES mydb.companies(id) ON DELETE CASCADE,
    name       text NOT NULL,
    phone      text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_procurement_company_contacts_company
    ON mydb.procurement_company_contacts (company_id);

COMMENT ON TABLE mydb.procurement_company_contacts IS
    'Менеджеры компании, которых можно указать в предложении по заявке';
