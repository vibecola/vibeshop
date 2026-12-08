-- Что компания уже посмотрела: число у «Комплектации» в меню компании — непрочитанные заявки,
-- а не все заявки без её ответа. Открыла карточку — заявка прочитана; дизайнер поправил её
-- после этого (content_updated_at) — снова непрочитана.
CREATE TABLE IF NOT EXISTS mydb.procurement_request_views (
    request_id bigint      NOT NULL REFERENCES mydb.procurement_requests(id) ON DELETE CASCADE,
    company_id bigint      NOT NULL REFERENCES mydb.companies(id) ON DELETE CASCADE,
    viewed_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (request_id, company_id)
);

COMMENT ON TABLE mydb.procurement_request_views IS
    'Когда компания последний раз открыла заявку комплектации: непрочитанные в меню компании';
