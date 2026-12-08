-- Комплектация 2.0 (NEC-640): у проекта список позиций вместо отдельных заявок.
--
-- Дизайнер пишет одним текстом, что нужно; нейросеть делит текст на позиции, у каждой своя
-- узкая категория. Проект видят компании, продающие в категориях его открытых позиций.
-- Компания отвечает на проект одним предложением и может его дополнять; дизайнер выбирает
-- несколько предложений, каждое целиком.
--
-- Строка procurement_requests остаётся, но теперь она одна на проект и наружу не показывается:
-- на ней держатся предложения, их история, рассылка и просмотры. Категория, название-черновик
-- и количество заявки больше не читаются — их место заняли позиции.

CREATE TABLE IF NOT EXISTS mydb.procurement_positions (
    id              bigserial   PRIMARY KEY,
    request_id      bigint      NOT NULL REFERENCES mydb.procurement_requests(id) ON DELETE CASCADE,
    text            text        NOT NULL CHECK (char_length(text) BETWEEN 1 AND 500),
    -- Без внешнего ключа, как у заявки раньше: слияние категорий удаляет исходную.
    -- Читать только через mydb.live_category_id.
    category_id     integer,
    category_source text        NOT NULL DEFAULT 'pending'
                                CHECK (category_source IN ('pending', 'ai', 'designer', 'failed')),
    category_attempts smallint  NOT NULL DEFAULT 0,
    -- Закрытая позиция остаётся в списке зачёркнутой и больше никого не приводит в проект.
    closed_at       timestamptz,
    sort_order      integer     NOT NULL DEFAULT 0,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_procurement_positions_request
    ON mydb.procurement_positions (request_id, sort_order, id);

CREATE INDEX IF NOT EXISTS ix_procurement_positions_pending
    ON mydb.procurement_positions (created_at)
    WHERE category_source = 'pending';

COMMENT ON TABLE mydb.procurement_positions IS
    'Позиции проекта комплектации: текст дизайнера и узкая категория; по ним проект находят компании';

-- К какой позиции относится товар предложения: дизайнер видит ответы по позициям.
ALTER TABLE mydb.procurement_offer_items
    ADD COLUMN IF NOT EXISTS position_id bigint REFERENCES mydb.procurement_positions(id) ON DELETE SET NULL;

-- Выбрать можно несколько предложений: снимок и время выбора живут на предложении, не на заявке.
ALTER TABLE mydb.procurement_offers
    ADD COLUMN IF NOT EXISTS accepted_at timestamptz,
    ADD COLUMN IF NOT EXISTS accepted_snapshot jsonb;

-- До какого времени компании уже написали о позициях проекта: письмо о новых позициях
-- уходит не чаще раза в сутки.
ALTER TABLE mydb.procurement_request_notified
    ADD COLUMN IF NOT EXISTS positions_notified_at timestamptz NOT NULL DEFAULT now();

UPDATE mydb.procurement_request_notified SET positions_notified_at = notified_at
WHERE positions_notified_at > notified_at;

-- Файлы заявок становятся общими файлами проекта: отдельной заявки больше нет.
-- До переноса: удаление прежней заявки унесло бы её файлы каскадом.
UPDATE mydb.procurement_project_files SET request_id = NULL WHERE request_id IS NOT NULL;

-- ---------------------------------------------------------------------------
-- Перенос: одна заявка на проект, прежние заявки становятся её позициями
-- ---------------------------------------------------------------------------
DO $$
DECLARE
    proj  record;
    req   record;
    off   record;
    main_id bigint;
    main_offer bigint;
BEGIN
    IF EXISTS (SELECT 1 FROM mydb.procurement_positions) THEN
        RETURN;  -- перенос уже был
    END IF;

    FOR proj IN SELECT id, title, status, deleted_at FROM mydb.procurement_projects ORDER BY id LOOP
        -- Главная заявка: открытая, иначе самая поздняя.
        SELECT r.id INTO main_id FROM mydb.procurement_requests r
        WHERE r.project_id = proj.id
        ORDER BY (r.status = 'open') DESC, r.id DESC LIMIT 1;

        IF main_id IS NULL THEN
            INSERT INTO mydb.procurement_requests (project_id, title, category_source, title_source, status, closed_at)
            VALUES (proj.id, left(proj.title, 120), 'designer', 'designer',
                    CASE WHEN proj.status = 'active' AND proj.deleted_at IS NULL THEN 'open' ELSE 'closed' END,
                    CASE WHEN proj.status = 'active' AND proj.deleted_at IS NULL THEN NULL ELSE now() END);
            CONTINUE;
        END IF;

        FOR req IN SELECT * FROM mydb.procurement_requests WHERE project_id = proj.id ORDER BY id LOOP
            INSERT INTO mydb.procurement_positions
                (request_id, text, category_id, category_source, category_attempts, closed_at, sort_order,
                 created_at, updated_at)
            VALUES (
                main_id,
                left(CASE WHEN COALESCE(btrim(req.description), '') = '' OR req.description = req.title
                          THEN req.title ELSE req.title || '. ' || req.description END, 500),
                req.category_id, req.category_source, req.category_attempts,
                CASE WHEN req.id <> main_id AND req.status <> 'open' THEN COALESCE(req.closed_at, now()) END,
                (SELECT COUNT(*) FROM mydb.procurement_positions p WHERE p.request_id = main_id),
                -- Время правки — время последней правки заявки, а не миграции: иначе просмотры
                -- компаний и прежние ответы читались бы как старше позиций, и все проекты
                -- навсегда остались бы «непрочитанными» и «изменёнными после ответа».
                req.created_at, COALESCE(req.content_updated_at, req.created_at));

            -- Снимок принятого предложения переезжает на само предложение.
            IF req.accepted_offer_id IS NOT NULL THEN
                UPDATE mydb.procurement_offers
                SET accepted_snapshot = req.accepted_snapshot, accepted_at = COALESCE(req.closed_at, updated_at)
                WHERE id = req.accepted_offer_id;
            END IF;

            CONTINUE WHEN req.id = main_id;

            FOR off IN SELECT * FROM mydb.procurement_offers WHERE request_id = req.id ORDER BY id LOOP
                SELECT o.id INTO main_offer FROM mydb.procurement_offers o
                WHERE o.request_id = main_id AND o.company_id = off.company_id;
                IF main_offer IS NULL THEN
                    UPDATE mydb.procurement_offers SET request_id = main_id WHERE id = off.id;
                ELSE
                    -- Компания отвечала на две заявки проекта: товары сходятся в одно предложение.
                    UPDATE mydb.procurement_offer_items i SET offer_id = main_offer
                    WHERE i.offer_id = off.id
                      AND (i.product_id IS NULL OR NOT EXISTS (
                          SELECT 1 FROM mydb.procurement_offer_items m
                          WHERE m.offer_id = main_offer AND m.product_id = i.product_id));
                    IF off.status = 'accepted' THEN
                        UPDATE mydb.procurement_offers
                        SET status = 'accepted', accepted_at = COALESCE(accepted_at, off.updated_at),
                            accepted_snapshot = COALESCE(accepted_snapshot, req.accepted_snapshot)
                        WHERE id = main_offer;
                    END IF;
                    DELETE FROM mydb.procurement_offers WHERE id = off.id;
                END IF;
            END LOOP;

            UPDATE mydb.procurement_offer_revisions SET request_id = main_id WHERE request_id = req.id;
            INSERT INTO mydb.procurement_request_notified
                (request_id, company_id, notified_at, email_status, email_error, email_at, email_message_id)
            SELECT main_id, company_id, notified_at, email_status, email_error, email_at, email_message_id
            FROM mydb.procurement_request_notified WHERE request_id = req.id
            ON CONFLICT DO NOTHING;
            INSERT INTO mydb.procurement_request_views (request_id, company_id, viewed_at, first_viewed_at, first_source)
            SELECT main_id, company_id, viewed_at, first_viewed_at, first_source
            FROM mydb.procurement_request_views WHERE request_id = req.id
            ON CONFLICT DO NOTHING;
            DELETE FROM mydb.procurement_requests WHERE id = req.id;
        END LOOP;

        -- Главная заявка открыта, пока открыт проект; выбранное предложение её больше не закрывает.
        UPDATE mydb.procurement_requests r
        SET accepted_offer_id = NULL, accepted_snapshot = NULL, notified_at = COALESCE(r.notified_at, now())
        WHERE r.id = main_id;
        -- Проект закрыт ровно тогда, когда закрыта его заявка.
        UPDATE mydb.procurement_projects pp SET status = 'archived'
        WHERE pp.id = proj.id AND pp.status = 'active'
          AND EXISTS (SELECT 1 FROM mydb.procurement_requests r WHERE r.id = main_id AND r.status <> 'open');
    END LOOP;
END $$;

CREATE UNIQUE INDEX IF NOT EXISTS uq_procurement_requests_project
    ON mydb.procurement_requests (project_id);
