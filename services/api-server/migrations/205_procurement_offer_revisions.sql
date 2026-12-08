-- История предложения глазами дизайнера: что компания меняла и когда.
-- Ключ — заявка × компания, а не id предложения: снятие удаляет строку предложения,
-- а снять и отправить заново с другой ценой не должно быть способом стереть историю.
CREATE TABLE IF NOT EXISTS mydb.procurement_offer_revisions (
    id         bigserial   PRIMARY KEY,
    request_id bigint      NOT NULL REFERENCES mydb.procurement_requests(id) ON DELETE CASCADE,
    company_id integer     NOT NULL REFERENCES mydb.companies(id) ON DELETE CASCADE,
    kind       text        NOT NULL CHECK (kind IN ('sent', 'updated', 'withdrawn')),
    -- Позиции с названием и ценами, вознаграждение, условия. Название копируется:
    -- товар, убранный из предложения, больше ни на что не ссылается.
    snapshot   jsonb       NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_procurement_offer_revisions_request
    ON mydb.procurement_offer_revisions (request_id, company_id, id DESC);

COMMENT ON TABLE mydb.procurement_offer_revisions IS
    'Ревизии предложения: первая отправка, правки цены, скидки, состава и условий, снятие';
