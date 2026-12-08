-- Возвращаем самостоятельные заявки и сохраняем исходную историю смешанных предложений.
BEGIN;

DROP INDEX mydb.uq_procurement_requests_project;

ALTER TABLE mydb.procurement_projects
    ADD COLUMN budget_kopecks bigint CHECK (budget_kopecks >= 0),
    ADD COLUMN deadline date,
    ADD COLUMN designer_phone text CHECK (char_length(designer_phone) <= 32),
    ADD COLUMN source_text text,
    ADD COLUMN initial_requests jsonb;

ALTER TABLE mydb.procurement_requests
    ADD COLUMN text text,
    ADD COLUMN sort_order integer NOT NULL DEFAULT 0,
    ADD COLUMN replaced_at timestamptz,
    ADD COLUMN closed_by_project boolean NOT NULL DEFAULT false;

UPDATE mydb.procurement_projects p
SET budget_kopecks = r.budget_kopecks, deadline = r.deadline,
    source_text = r.source_text, initial_requests = r.initial_positions
FROM mydb.procurement_requests r
WHERE r.project_id = p.id;

CREATE TEMP TABLE procurement_request_backfill ON COMMIT DROP AS
SELECT pos.id AS legacy_id, r.id AS parent_request_id,
       count(*) OVER (PARTITION BY r.id) AS legacy_count,
       NULL::bigint AS request_id
FROM mydb.procurement_positions pos
JOIN mydb.procurement_requests r ON r.id = pos.request_id;

UPDATE procurement_request_backfill
SET request_id = CASE WHEN legacy_count = 1 THEN parent_request_id
                      ELSE nextval('mydb.procurement_requests_id_seq') END;

INSERT INTO mydb.procurement_requests (
    id, project_id, title, text, category_id, category_source, category_attempts,
    status, closed_at, closed_by_project, replaced_at, sort_order, notified_at, viewed_at,
    created_at, updated_at, content_updated_at
)
SELECT b.request_id, r.project_id, left(pos.text, 120), pos.text,
       pos.category_id, pos.category_source, pos.category_attempts,
       CASE WHEN pos.replaced_at IS NOT NULL THEN 'cancelled'
            WHEN pos.closed_at IS NOT NULL OR r.status <> 'open' THEN 'closed' ELSE 'open' END,
       COALESCE(pos.closed_at, pos.replaced_at,
                CASE WHEN r.status <> 'open' THEN COALESCE(r.closed_at, r.updated_at) END),
       r.status <> 'open' AND p.status = 'archived'
           AND pos.closed_at IS NULL AND pos.replaced_at IS NULL,
       pos.replaced_at, pos.sort_order, r.notified_at, r.viewed_at,
       pos.created_at, pos.updated_at, pos.updated_at
FROM procurement_request_backfill b
JOIN mydb.procurement_positions pos ON pos.id = b.legacy_id
JOIN mydb.procurement_requests r ON r.id = b.parent_request_id
JOIN mydb.procurement_projects p ON p.id = r.project_id
WHERE b.legacy_count > 1;

UPDATE mydb.procurement_requests r
SET title = left(pos.text, 120), text = pos.text, description = NULL,
    category_id = pos.category_id, category_source = pos.category_source,
    category_attempts = pos.category_attempts, replaced_at = pos.replaced_at, sort_order = pos.sort_order,
    status = CASE WHEN pos.replaced_at IS NOT NULL THEN 'cancelled'
                  WHEN pos.closed_at IS NOT NULL THEN 'closed' ELSE r.status END,
    closed_at = COALESCE(pos.closed_at, pos.replaced_at, r.closed_at),
    closed_by_project = p.status = 'archived' AND r.status <> 'open'
        AND pos.closed_at IS NULL AND pos.replaced_at IS NULL,
    content_updated_at = pos.updated_at
FROM procurement_request_backfill b
JOIN mydb.procurement_positions pos ON pos.id = b.legacy_id
JOIN mydb.procurement_requests original ON original.id = b.parent_request_id
JOIN mydb.procurement_projects p ON p.id = original.project_id
WHERE r.id = b.parent_request_id AND b.legacy_count = 1;

-- Переносим исходное предложение целиком, когда каждый товар относится к одной заявке.
-- Если выбор предшествует изменению предложения, он относился к другой редакции.
CREATE TEMP TABLE procurement_offer_moves ON COMMIT DROP AS
SELECT o.id, o.request_id AS old_request_id, o.company_id, min(b.request_id) AS request_id
FROM mydb.procurement_offers o
JOIN mydb.procurement_offer_items i ON i.offer_id = o.id
LEFT JOIN procurement_request_backfill b
  ON b.legacy_id = i.position_id AND b.parent_request_id = o.request_id
WHERE o.status <> 'accepted' OR o.accepted_at >= o.updated_at
GROUP BY o.id
HAVING count(i.id) = count(b.request_id) AND count(DISTINCT b.request_id) = 1
   AND max(b.legacy_count) > 1;

UPDATE mydb.procurement_offers o SET request_id = m.request_id
FROM procurement_offer_moves m WHERE o.id = m.id;

UPDATE mydb.procurement_offer_revisions r SET request_id = m.request_id
FROM procurement_offer_moves m
WHERE r.request_id = m.old_request_id AND r.company_id = m.company_id;

-- Для смешанных ответов создаём отдельные предложения из явно привязанных товаров.
-- Прежний выбор охватывал весь ответ, поэтому новая карточка ждёт выбора.
CREATE TEMP TABLE procurement_offer_backfill ON COMMIT DROP AS
SELECT DISTINCT o.id AS old_offer_id, b.request_id
FROM mydb.procurement_offers o
JOIN mydb.procurement_offer_items i ON i.offer_id = o.id
JOIN procurement_request_backfill b
  ON b.legacy_id = i.position_id AND b.parent_request_id = o.request_id
WHERE b.legacy_count > 1;

ALTER TABLE procurement_offer_backfill ADD COLUMN new_offer_id bigint;
UPDATE procurement_offer_backfill SET new_offer_id = nextval('mydb.procurement_offers_id_seq');

INSERT INTO mydb.procurement_offers (
    id, request_id, company_id, status, delivery_terms, service_terms, comment, terms,
    delivery_date, manager_name, manager_phone, reward_kind, reward_value,
    rejected_at, created_at, updated_at
)
SELECT b.new_offer_id, b.request_id, o.company_id,
       CASE WHEN o.status = 'accepted' THEN 'sent' ELSE o.status END,
       o.delivery_terms, o.service_terms, o.comment, o.terms, o.delivery_date,
       o.manager_name, o.manager_phone,
       CASE WHEN o.reward_kind = 'percent' THEN o.reward_kind END,
       CASE WHEN o.reward_kind = 'percent' THEN o.reward_value END,
       o.rejected_at, o.created_at, o.updated_at
FROM procurement_offer_backfill b JOIN mydb.procurement_offers o ON o.id = b.old_offer_id;

INSERT INTO mydb.procurement_offer_items (
    offer_id, product_id, price_kopecks, discount_kind, discount_value, sort_order,
    custom_name, custom_description, custom_files, price_from
)
SELECT b.new_offer_id, i.product_id, i.price_kopecks, i.discount_kind, i.discount_value, i.sort_order,
       i.custom_name, i.custom_description, i.custom_files, i.price_from
FROM procurement_offer_backfill b
JOIN mydb.procurement_offer_items i ON i.offer_id = b.old_offer_id
JOIN procurement_request_backfill m ON m.legacy_id = i.position_id AND m.request_id = b.request_id;

-- Общий запрос остаётся в истории. Его прежний заголовок мог совпадать с названием проекта.
UPDATE mydb.procurement_requests
SET title = 'Предложения до обновления комплектации',
    text = 'Предложения до обновления комплектации', description = NULL, category_id = NULL,
    category_source = 'failed', status = 'cancelled', closed_at = COALESCE(closed_at, now()),
    replaced_at = now()
WHERE text IS NULL;

UPDATE mydb.procurement_project_files SET request_id = NULL WHERE request_id IS NOT NULL;

ALTER TABLE mydb.procurement_requests
    ALTER COLUMN text SET NOT NULL,
    ADD CONSTRAINT procurement_requests_text_length CHECK (char_length(text) BETWEEN 1 AND 500),
    DROP COLUMN initial_positions,
    DROP COLUMN source_text,
    DROP COLUMN accepted_offer_id,
    DROP COLUMN accepted_snapshot;

CREATE INDEX ix_procurement_requests_project_order
    ON mydb.procurement_requests (project_id, sort_order, id);

ALTER TABLE mydb.procurement_request_notified DROP COLUMN positions_notified_at;
ALTER TABLE mydb.procurement_offer_items DROP COLUMN position_id;
-- Удаляем таблицу незавершённой переписки на локальных базах, где применили черновик.
DROP TABLE IF EXISTS mydb.procurement_position_messages;
DROP TABLE mydb.procurement_positions;

COMMENT ON TABLE mydb.procurement_requests IS
    'Самостоятельные заявки проекта комплектации, каждая со своей категорией и предложениями';

COMMIT;
