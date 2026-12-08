-- Комплектация (NEC-614): проекты дизайнеров, заявки на предметы, предложения
-- компаний и матрица уведомлений по аккаунту.
--
-- Дизайнер заводит проект и заявки, компании с подходящим каталогом отвечают
-- товарами, уже опубликованными на площадке, дизайнер выбирает. Всё приватное и
-- читается из Postgres, Typesense здесь нет.
--
-- Права api_server приходят из ALTER DEFAULT PRIVILEGES миграции 157 (таблицы и
-- последовательности mydb), отдельный GRANT не нужен.

-- ---------------------------------------------------------------------------
-- Проекты
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS mydb.procurement_projects (
    id            bigserial   PRIMARY KEY,
    -- RESTRICT: карточку специалиста не удалить из-под проектов; аккаунт уходит
    -- через мягкое удаление и очистку, а не каскадом.
    specialist_id integer     NOT NULL REFERENCES mydb.specialists(id) ON DELETE RESTRICT,
    title         text        NOT NULL CHECK (char_length(title) BETWEEN 1 AND 120),
    client_note   text        CHECK (char_length(client_note) <= 500),
    city_id       integer     REFERENCES mydb.cities(id) ON DELETE SET NULL,
    contact_mode  text        NOT NULL DEFAULT 'designer' CHECK (contact_mode IN ('designer', 'client')),
    client_name   text,
    client_phone  text,
    status        text        NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    deleted_at    timestamptz
);

CREATE INDEX IF NOT EXISTS ix_procurement_projects_owner
    ON mydb.procurement_projects (specialist_id, status, created_at DESC)
    WHERE deleted_at IS NULL;

COMMENT ON TABLE mydb.procurement_projects IS
    'Проекты дизайнеров для комплектации; название и заметка видны только владельцу';

-- ---------------------------------------------------------------------------
-- Файлы проекта (планы, альбомы, картинки)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS mydb.procurement_project_files (
    id            bigserial   PRIMARY KEY,
    project_id    bigint      NOT NULL REFERENCES mydb.procurement_projects(id) ON DELETE CASCADE,
    url           text        NOT NULL,
    thumbnail_url text,
    kind          text        NOT NULL CHECK (kind IN ('pdf', 'image')),
    -- pending: PDF выдан presigned-формой и ещё не подтверждён; рипер снимает
    -- такие строки старше часа.
    status        text        NOT NULL DEFAULT 'ready' CHECK (status IN ('pending', 'ready')),
    original_name text        NOT NULL CHECK (char_length(original_name) <= 200),
    size_bytes    bigint      NOT NULL DEFAULT 0,
    sort_order    integer     NOT NULL DEFAULT 0,
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_procurement_project_files_project
    ON mydb.procurement_project_files (project_id, sort_order);

CREATE INDEX IF NOT EXISTS ix_procurement_project_files_pending
    ON mydb.procurement_project_files (created_at)
    WHERE status = 'pending';

COMMENT ON TABLE mydb.procurement_project_files IS
    'Файлы проекта комплектации: картинки через обработку, PDF через presigned POST';

-- ---------------------------------------------------------------------------
-- Заявки
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS mydb.procurement_requests (
    id               bigserial   PRIMARY KEY,
    project_id       bigint      NOT NULL REFERENCES mydb.procurement_projects(id) ON DELETE CASCADE,
    title            text        NOT NULL CHECK (char_length(title) BETWEEN 1 AND 120),
    description      text        CHECK (char_length(description) <= 2000),
    -- Свободный ввод («1 шт», «40 м²»), не число.
    quantity         text        CHECK (char_length(quantity) <= 40),
    budget_kopecks   bigint      CHECK (budget_kopecks >= 0),
    deadline         date,
    -- Переопределение контакта проекта для одной заявки; NULL = как в проекте.
    contact_mode     text        CHECK (contact_mode IN ('designer', 'client')),
    client_name      text,
    client_phone     text,
    -- Без внешнего ключа, как company_discount_categories: слияние категорий
    -- удаляет исходную, и FK с SET NULL молча снял бы категорию с заявки.
    -- Читать только через mydb.live_category_id: слитая следует за целью,
    -- исчезнувшая читается как «не определена».
    category_id      integer,
    category_source  text        NOT NULL DEFAULT 'pending'
                                 CHECK (category_source IN ('pending', 'ai', 'designer', 'failed')),
    category_attempts smallint   NOT NULL DEFAULT 0,
    -- Когда компаниям разослана «новая заявка»; повторная категоризация не
    -- рассылает второй раз.
    notified_at      timestamptz,
    status           text        NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed', 'cancelled')),
    -- До какого updated_at дизайнер уже видел предложения; «новые» — обновлённые
    -- позже. Не время открытия: пришедшее между чтением и отметкой считалось бы прочитанным.
    viewed_at        timestamptz,
    closed_at        timestamptz,
    -- Снимок принятого предложения: закрытая заявка — история и не зависит от каталога.
    accepted_snapshot jsonb,
    created_at       timestamptz NOT NULL DEFAULT now(),
    updated_at       timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_procurement_requests_project
    ON mydb.procurement_requests (project_id, created_at);

CREATE INDEX IF NOT EXISTS ix_procurement_requests_open_category
    ON mydb.procurement_requests (category_id)
    WHERE status = 'open';

CREATE INDEX IF NOT EXISTS ix_procurement_requests_pending
    ON mydb.procurement_requests (created_at)
    WHERE category_source = 'pending';

COMMENT ON TABLE mydb.procurement_requests IS
    'Заявки дизайнера на предметы; категорию ставит нейросеть, дизайнер правит';

-- ---------------------------------------------------------------------------
-- Предложения компаний
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS mydb.procurement_offers (
    id             bigserial   PRIMARY KEY,
    request_id     bigint      NOT NULL REFERENCES mydb.procurement_requests(id) ON DELETE CASCADE,
    company_id     integer     NOT NULL REFERENCES mydb.companies(id) ON DELETE RESTRICT,
    -- rejected компания не видит: наружу сервис отдаёт её как sent.
    status         text        NOT NULL DEFAULT 'sent' CHECK (status IN ('sent', 'rejected', 'accepted')),
    delivery_terms text        CHECK (char_length(delivery_terms) <= 300),
    service_terms  text        CHECK (char_length(service_terms) <= 1000),
    comment        text        CHECK (char_length(comment) <= 1000),
    manager_name   text        NOT NULL CHECK (char_length(manager_name) <= 100),
    manager_phone  text        NOT NULL CHECK (char_length(manager_phone) <= 32),
    -- Вознаграждение дизайнеру: видно только ему.
    reward_kind    text        CHECK (reward_kind IN ('percent', 'amount')),
    reward_value   integer,
    rejected_at    timestamptz,
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now(),
    CHECK ((reward_kind IS NULL) = (reward_value IS NULL)),
    -- Те же правила, что OfferInput: процент 1..99, сумма положительная.
    CONSTRAINT procurement_offers_reward_range CHECK (
        reward_value >= 1 AND (reward_kind <> 'percent' OR reward_value <= 99)
    )
);

-- Одно предложение на заявку: редактируется, а не дублируется.
CREATE UNIQUE INDEX IF NOT EXISTS uq_procurement_offers_request_company
    ON mydb.procurement_offers (request_id, company_id);

CREATE INDEX IF NOT EXISTS ix_procurement_offers_company
    ON mydb.procurement_offers (company_id, updated_at DESC);

COMMENT ON TABLE mydb.procurement_offers IS
    'Предложения компаний по заявкам; одно на пару заявка × компания';

CREATE TABLE IF NOT EXISTS mydb.procurement_offer_items (
    id             bigserial   PRIMARY KEY,
    offer_id       bigint      NOT NULL REFERENCES mydb.procurement_offers(id) ON DELETE CASCADE,
    -- RESTRICT: товары удаляются мягко, строка остаётся, название и фото читаются оттуда.
    product_id     integer     NOT NULL REFERENCES mydb.products(id) ON DELETE RESTRICT,
    -- Цена каталога на момент ответа: дизайнер сравнивает днями, названная цена не должна уезжать.
    price_kopecks  bigint,
    discount_kind  text        CHECK (discount_kind IN ('percent', 'amount')),
    discount_value integer,
    sort_order     integer     NOT NULL DEFAULT 0,
    CHECK ((discount_kind IS NULL) = (discount_value IS NULL)),
    -- Те же правила, что OfferInput: процент 1..99, сумма положительная.
    CONSTRAINT procurement_offer_items_discount_range CHECK (
        discount_value >= 1 AND (discount_kind <> 'percent' OR discount_value <= 99)
    )
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_procurement_offer_items_offer_product
    ON mydb.procurement_offer_items (offer_id, product_id);

COMMENT ON TABLE mydb.procurement_offer_items IS
    'Товары предложения с ценой каталога на момент ответа и скидкой заказчику';

-- Победитель заявки. Колонка добавляется после таблицы предложений: заявки и
-- предложения ссылаются друг на друга.
ALTER TABLE mydb.procurement_requests
    ADD COLUMN IF NOT EXISTS accepted_offer_id bigint REFERENCES mydb.procurement_offers(id) ON DELETE SET NULL;

-- ---------------------------------------------------------------------------
-- Матрица уведомлений по аккаунту
-- ---------------------------------------------------------------------------
-- Отсутствие строки читается как значение события по умолчанию
-- (app/models/notification_settings.DEFAULT_ENABLED): new_order включён, как и
-- раньше, события комплектации выключены.
CREATE TABLE IF NOT EXISTS mydb.notification_settings (
    user_id    integer     NOT NULL REFERENCES mydb.users(id) ON DELETE CASCADE,
    event      text        NOT NULL,
    channel    text        NOT NULL CHECK (channel IN ('push', 'email')),
    enabled    boolean     NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, event, channel)
);

COMMENT ON TABLE mydb.notification_settings IS
    'Настройки уведомлений аккаунта: событие × канал; нет строки — значение по умолчанию из кода';

-- Перенос старого переключателя: выключенные письма о заказах становятся ячейкой матрицы.
INSERT INTO mydb.notification_settings (user_id, event, channel, enabled)
SELECT c.user_id, 'new_order', 'email', false
FROM mydb.companies c
WHERE c.order_email_notifications = false
  AND c.user_id IS NOT NULL
ON CONFLICT DO NOTHING;
