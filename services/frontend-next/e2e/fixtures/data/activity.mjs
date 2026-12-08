/**
 * Журнал действий: события для ленты и сводка по авторам.
 *
 * Формы взяты из `ActivityEventResponse` и `ActivityActorSummary`
 * (`app/models/activity.py` в api-server), а не написаны по виду экрана. Поэтому
 * здесь есть и то, что экран рисует по-особому: машинный актор без строки в
 * `users`, удалённый владелец без имени, объект без подписи.
 *
 * `action_title` и `type_title` лежат в ответе, потому что их отдаёт сервер:
 * своих формулировок у экрана нет, и фикстура, которая их придумала бы,
 * сторожила бы выдумку.
 */

/** Компания-владелец. Тот же id, что у `COMPANY_ID` в identity.mjs. */
const COMPANY = { id: 7, name: "Мебельный дом" };

const ADMIN_ACTOR = { id: 1, kind: "admin", label: null, name: "admin@example.test" };
const COMPANY_ACTOR = { id: 42, kind: "company", label: null, name: "shop@example.test" };

/** Машинный актор: строки в users нет, подписывается меткой сервиса. */
const IMPORTER_ACTOR = {
  id: null,
  kind: "service",
  label: "catalog-importer",
  name: null,
};

export const firstPage = {
  items: [
    {
      id: 1004,
      created_at: "2026-09-12T10:30:00Z",
      actor: ADMIN_ACTOR,
      source: "admin",
      action: "unverified",
      action_title: "Снята проверка",
      entity: { type: "company", type_title: "Компания", id: 7, title: "Мебельный дом" },
      company: COMPANY,
      specialist: null,
      metadata: { changes: { is_verified: [true, false] } },
      ip: "203.0.113.9",
      user_agent: "Mozilla/5.0 (pytest)",
    },
    {
      id: 1003,
      created_at: "2026-09-12T10:05:00Z",
      actor: COMPANY_ACTOR,
      source: "company",
      action: "updated",
      action_title: "Изменено",
      entity: { type: "product", type_title: "Товар", id: 48123, title: "Диван угловой" },
      company: COMPANY,
      specialist: null,
      // Цена в белом списке, название — нет: оно есть в fields и отсутствует в
      // changes. Экран обязан показать и то и другое правильно.
      metadata: { fields: ["name", "price"], changes: { price: [10000, 12000] } },
      ip: null,
      user_agent: null,
    },
    {
      id: 1002,
      created_at: "2026-09-12T09:58:00Z",
      actor: IMPORTER_ACTOR,
      source: "import",
      action: "import_finished",
      action_title: "Импорт завершён",
      // Объект без подписи: у импорта нет своей строки, подписывать нечем.
      entity: { type: "import", type_title: "Импорт", id: null, title: null },
      company: COMPANY,
      specialist: null,
      metadata: { delete_missing: true, deleted_products: 12, skus: 3037 },
      ip: null,
      user_agent: null,
    },
    {
      id: 1001,
      created_at: "2026-09-12T09:40:00Z",
      actor: { id: 99, kind: "anonymous", label: null, name: null },
      source: "web",
      action: "login_failed",
      action_title: "Неудачный вход",
      entity: { type: "account", type_title: "Аккаунт", id: 99, title: null },
      // Владелец удалён: имени нет, номер остаётся.
      company: { id: 61, name: null },
      specialist: null,
      metadata: { account_exists: true },
      ip: "198.51.100.4",
      user_agent: "curl/8.5.0",
    },
  ],
  next_cursor: "Y3Vyc29yLXBhZ2UtMg",
};

export const secondPage = {
  items: [
    {
      id: 1000,
      created_at: "2026-09-12T09:00:00Z",
      actor: ADMIN_ACTOR,
      source: "admin",
      action: "purged",
      action_title: "Удалено безвозвратно",
      entity: { type: "user", type_title: "Пользователь", id: 512, title: "gone@example.test" },
      company: null,
      specialist: null,
      metadata: { user_type: "company", email: "gone@example.test" },
      ip: "203.0.113.9",
      user_agent: null,
    },
  ],
  next_cursor: null,
};

export const emptyPage = { items: [], next_cursor: null };

/**
 * Поиск «кого смотреть» — форма `ActivitySubjectsResponse`. Одна компания, один
 * администратор; специалистов нет, чтобы пустая группа не рисовалась.
 */
export const subjects = {
  companies: [
    {
      kind: "company",
      id: 7,
      name: "Мебельный дом",
      deleted: false,
      events_30d: 148,
      last_event_at: "2026-09-12T10:30:00Z",
    },
  ],
  specialists: [],
  admins: [
    {
      kind: "admin",
      id: 1,
      name: "admin@example.test",
      deleted: false,
      events_30d: 413,
      last_event_at: "2026-09-12T10:30:00Z",
    },
  ],
};

/** Сводка к отбору — форма `ActivitySummaryResponse`, без владельца. */
export const summary = {
  total: 5,
  last_event_at: "2026-09-12T10:30:00Z",
  actions: [
    { action: "created", title: "Создано", group: "Объект", count: 0 },
    { action: "updated", title: "Изменено", group: "Объект", count: 1 },
    { action: "unverified", title: "Снята проверка", group: "Публикация и проверка", count: 1 },
    { action: "import_finished", title: "Импорт завершён", group: "Импорт", count: 1 },
    { action: "login_failed", title: "Неудачный вход", group: "Аккаунт и вход", count: 1 },
  ],
  actors: [
    { actor: ADMIN_ACTOR, events: 2, last_event_at: "2026-09-12T10:30:00Z" },
    { actor: IMPORTER_ACTOR, events: 1, last_event_at: "2026-09-12T09:58:00Z" },
  ],
  entities: [
    { type: "company", title: "Компания", count: 1 },
    { type: "product", title: "Товар", count: 1 },
  ],
  owner: null,
};

export const OWNERS = {
  company: { kind: "company", id: COMPANY.id, name: COMPANY.name },
  actor: { kind: "actor", id: ADMIN_ACTOR.id, name: ADMIN_ACTOR.name },
};

export const actors = {
  items: [
    { actor: ADMIN_ACTOR, events: 413, last_event_at: "2026-09-12T10:30:00Z" },
    { actor: IMPORTER_ACTOR, events: 64, last_event_at: "2026-09-12T09:58:00Z" },
  ],
};
