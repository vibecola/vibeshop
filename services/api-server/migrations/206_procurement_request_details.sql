-- Экраны дизайнера в комплектации: количество числом, название от нейросети, история
-- правок заявки и рассылка по компаниям, а не один раз на заявку.
--
-- Права api_server на новые таблицы приходят из ALTER DEFAULT PRIVILEGES миграции 157.

-- quantity остаётся текстом, который читают письма и экран компании; пишется только из
-- этой пары. Заявки до этой миграции сохраняют свободный текст и пару NULL.
ALTER TABLE mydb.procurement_requests
    ADD COLUMN IF NOT EXISTS quantity_value numeric(12, 3) CHECK (quantity_value > 0),
    ADD COLUMN IF NOT EXISTS quantity_unit text,
    -- pending: в title черновик из текста, ждём нейросеть; ai: она ответила; text: не вышло,
    -- остался черновик; designer: написал человек.
    ADD COLUMN IF NOT EXISTS title_source text NOT NULL DEFAULT 'designer'
        CHECK (title_source IN ('pending', 'ai', 'text', 'designer')),
    -- Когда дизайнер последний раз менял содержание заявки; с этим сравнивается updated_at
    -- предложения: категория и контакт сюда не входят.
    ADD COLUMN IF NOT EXISTS content_updated_at timestamptz;

ALTER TABLE mydb.procurement_requests
    ADD CONSTRAINT procurement_requests_quantity_pair
        CHECK ((quantity_value IS NULL) = (quantity_unit IS NULL)),
    ADD CONSTRAINT procurement_requests_quantity_unit
        CHECK (quantity_unit IN ('шт', 'комплект', 'пара', 'м', 'пог. м', 'м²', 'м³', 'кг', 'т', 'л',
                                 'упаковка', 'рулон', 'мешок', 'лист'));

-- Кому заявка уже разослана. Смена категории шлёт только новым компаниям, а смена туда и
-- обратно не даёт второго письма. requests.notified_at остаётся отметкой «рассылка состоялась»
-- для догоняющего прохода.
CREATE TABLE IF NOT EXISTS mydb.procurement_request_notified (
    request_id  bigint      NOT NULL REFERENCES mydb.procurement_requests(id) ON DELETE CASCADE,
    company_id  integer     NOT NULL REFERENCES mydb.companies(id) ON DELETE CASCADE,
    notified_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (request_id, company_id)
);

COMMENT ON TABLE mydb.procurement_request_notified IS
    'Компании, которым разослана заявка; повторно одной и той же компании письмо не уходит';

-- Что дизайнер менял в заявке: компания с предложением видит изменения после своего ответа.
CREATE TABLE IF NOT EXISTS mydb.procurement_request_changes (
    id           bigserial   PRIMARY KEY,
    request_id   bigint      NOT NULL REFERENCES mydb.procurement_requests(id) ON DELETE CASCADE,
    field        text        NOT NULL,
    -- Значения текстом: бюджет числом копеек, срок датой ISO.
    before_value text,
    after_value  text,
    changed_at   timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_procurement_request_changes_request
    ON mydb.procurement_request_changes (request_id, id);

COMMENT ON TABLE mydb.procurement_request_changes IS
    'История правок заявки дизайнером: описание, название, количество, бюджет, срок';
