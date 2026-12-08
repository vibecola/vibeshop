/**
 * Журнал действий пользователей и админов — типы и запросы.
 *
 * Источник: `GET /api/admin/activity` и `GET /api/admin/activity/actors`
 * в api-server (`app/routers/admin_activity.py`), таблица
 * `mydb.activity_events`, миграции 143 и 172. Контракт целиком —
 * `services/api-server/docs/admin-activity-api.md`.
 *
 * Два разных вопроса, которые экран не должен путать:
 *
 *  * `actor_user_id` — **кто сделал**. «Что делал вот этот администратор»;
 *  * `company_id` / `specialist_id` — **чей объект трогали**. Правка товара
 *    админом «за компанию» попадает в историю этой компании, а не в его
 *    собственную. Из этого и собирается история изменений по компании.
 *
 * Подписи действий (`action_title`, `entity.type_title`) приходят с сервера и
 * здесь НЕ дублируются: второй набор формулировок разъехался бы с серверным при
 * первом же новом действии, и «что сделал админ» читалось бы по-разному в ленте
 * и в истории компании.
 *
 * Пагинация курсором, а не страницами: таблица append-only и растёт вечно.
 * Курсор непрозрачный — внутри пара `(created_at, id)`, но собирать его здесь
 * нельзя, формат keyset'а не часть контракта.
 *
 * Клиентский модуль: `next/headers` сюда не импортируется, всё ходит через
 * `apiFetch` браузера.
 */

import { apiFetch } from "./auth-client";

export const PAGE_SIZE = 50;

/** Потолок страницы на стороне api-server. */
export const MAX_PAGE_SIZE = 100;

export type ActivityActor = {
  /** `null` — машинный актор: строки в `mydb.users` у него нет. */
  id: number | null;
  kind: string;
  /** Имя сервиса или цикла для машинного актора: `catalog-importer`. */
  label: string | null;
  /** E-mail или логин человека, подставленный сервером. */
  name: string | null;
};

export type ActivityOwner = {
  id: number;
  /** `null` — профиль удалён; номер всё равно показываем. */
  name: string | null;
};

export type ActivityEntityRef = {
  type: string;
  type_title: string;
  id: number | null;
  /**
   * Подпись объекта. `null` — у настроек и аккаунта её нет вовсе (объект там
   * синглтон или сам актор), а не «не нашли».
   */
  title: string | null;
};

export type ActivityEvent = {
  id: number;
  created_at: string;
  actor: ActivityActor;
  source: string;
  action: string;
  action_title: string;
  entity: ActivityEntityRef;
  company: ActivityOwner | null;
  specialist: ActivityOwner | null;
  /**
   * `fields` — какие поля трогали, есть почти всегда. `changes` — старое и новое
   * значение, только по белому списку полей на стороне сервера.
   */
  metadata: Record<string, unknown>;
  ip: string | null;
  user_agent: string | null;
};

export type ActivityPage = {
  items: ActivityEvent[];
  /** `null` — это последняя страница. */
  next_cursor: string | null;
};

export type ActivityActorSummary = {
  actor: ActivityActor;
  events: number;
  last_event_at: string;
};

export type ActivityFilters = {
  actor_user_id?: number | null;
  company_id?: number | null;
  specialist_id?: number | null;
  entity_type?: string | null;
  entity_id?: number | null;
  /** Одно или несколько действий; в запрос уходят через запятую. */
  action?: string[] | null;
  actor_kind?: string | null;
  source?: string | null;
  /** Задача импорта (UUID): всё, что сделал один прогон catalog-importer. */
  job_id?: string | null;
  date_from?: string | null;
  date_to?: string | null;
};

export class ActivityRequestError extends Error {
  status?: number;

  constructor(message: string, status?: number) {
    super(message);
    this.name = "ActivityRequestError";
    this.status = status;
  }
}

async function detail(response: Response, fallback: string): Promise<string> {
  const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
  return typeof body?.detail === "string" ? body.detail : fallback;
}

function filterParams(filters: ActivityFilters): URLSearchParams {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    // Пустая строка — это «фильтр не выбран», и отправлять её нельзя: сервер
    // принял бы её как значение и отдал пустую выдачу.
    if (value === null || value === undefined || value === "") continue;
    if (Array.isArray(value)) {
      if (value.length) params.set(key, value.join(","));
      continue;
    }
    params.set(key, String(value));
  }
  return params;
}

export type ActivitySubjectKind = "company" | "specialist" | "admin";

/** Кого смотреть: результат поиска. `last_event_at` пуст — действий не было. */
export type ActivitySubject = {
  kind: ActivitySubjectKind;
  id: number;
  name: string;
  deleted: boolean;
  events_30d: number;
  last_event_at: string | null;
};

export type ActivitySubjects = {
  companies: ActivitySubject[];
  specialists: ActivitySubject[];
  admins: ActivitySubject[];
};

export type ActivityActionCount = {
  action: string;
  title: string;
  group: string;
  count: number;
};

export type ActivitySummary = {
  total: number;
  last_event_at: string | null;
  /** Считаются без фильтра по действию: видно, что ещё есть в отборе. */
  actions: ActivityActionCount[];
  actors: ActivityActorSummary[];
  entities: { type: string; title: string; count: number }[];
  /** Про кого отбор: имя для карточки над лентой. */
  owner: { kind: "company" | "specialist" | "actor"; id: number; name: string | null } | null;
};

export async function fetchActivitySubjects(
  query: string,
  signal?: AbortSignal,
): Promise<ActivitySubjects> {
  const params = new URLSearchParams({ q: query });
  const response = await apiFetch(`/api/admin/activity/subjects?${params}`, { signal });
  if (!response) throw new ActivityRequestError("Не удалось связаться с сервером.");
  if (!response.ok) {
    throw new ActivityRequestError(
      await detail(response, "Поиск сейчас не работает."),
      response.status,
    );
  }
  const data = (await response.json().catch(() => null)) as Partial<ActivitySubjects> | null;
  return {
    companies: data?.companies ?? [],
    specialists: data?.specialists ?? [],
    admins: data?.admins ?? [],
  };
}

export async function fetchActivitySummary(
  filters: ActivityFilters,
  signal?: AbortSignal,
): Promise<ActivitySummary> {
  const response = await apiFetch(
    `/api/admin/activity/summary?${filterParams(filters)}`,
    { signal },
  );
  if (!response) throw new ActivityRequestError("Не удалось связаться с сервером.");
  if (!response.ok) {
    throw new ActivityRequestError(
      await detail(response, "Не удалось посчитать отбор."),
      response.status,
    );
  }
  const data = (await response.json().catch(() => null)) as Partial<ActivitySummary> | null;
  return {
    total: data?.total ?? 0,
    last_event_at: data?.last_event_at ?? null,
    actions: data?.actions ?? [],
    actors: data?.actors ?? [],
    entities: data?.entities ?? [],
    owner: data?.owner ?? null,
  };
}

export async function fetchActivity({
  filters = {},
  cursor = null,
  limit = PAGE_SIZE,
  signal,
}: {
  filters?: ActivityFilters;
  cursor?: string | null;
  limit?: number;
  signal?: AbortSignal;
} = {}): Promise<ActivityPage> {
  const params = filterParams(filters);
  params.set("limit", String(Math.min(limit, MAX_PAGE_SIZE)));
  if (cursor) params.set("cursor", cursor);

  const response = await apiFetch(`/api/admin/activity?${params}`, { signal });
  if (!response) throw new ActivityRequestError("Не удалось связаться с сервером.");
  if (!response.ok) {
    throw new ActivityRequestError(
      await detail(response, "Не удалось загрузить журнал."),
      response.status,
    );
  }
  const data = (await response.json().catch(() => null)) as Partial<ActivityPage> | null;
  return {
    items: Array.isArray(data?.items) ? data.items : [],
    next_cursor: typeof data?.next_cursor === "string" ? data.next_cursor : null,
  };
}

export async function fetchActivityActors({
  dateFrom = null,
  dateTo = null,
  signal,
}: {
  dateFrom?: string | null;
  dateTo?: string | null;
  signal?: AbortSignal;
} = {}): Promise<ActivityActorSummary[]> {
  const params = filterParams({ date_from: dateFrom, date_to: dateTo });
  const response = await apiFetch(`/api/admin/activity/actors?${params}`, { signal });
  if (!response) throw new ActivityRequestError("Не удалось связаться с сервером.");
  if (!response.ok) {
    throw new ActivityRequestError(
      await detail(response, "Не удалось загрузить авторов действий."),
      response.status,
    );
  }
  const data = (await response.json().catch(() => null)) as
    | { items?: ActivityActorSummary[] }
    | null;
  return Array.isArray(data?.items) ? data.items : [];
}

/** Роли актора — для фильтра. Значения серверные, подписи наши. */
export const ACTOR_KINDS: { value: string; label: string }[] = [
  { value: "admin", label: "Администратор" },
  { value: "company", label: "Компания" },
  { value: "specialist", label: "Специалист" },
  { value: "service", label: "Сервис" },
  { value: "internal", label: "Внутренний вызов" },
  { value: "system", label: "Фоновый процесс" },
  { value: "anonymous", label: "Без сессии" },
];

/**
 * Типы объектов — для фильтра. Список ручной и намеренно неполный: это частые
 * случаи, а не копия серверного перечисления. Лишний тип в нём не сломает
 * ничего (сервер вернёт пустую выдачу), но держать здесь второй полный словарь
 * значило бы обновлять его при каждом новом действии.
 */
export const ENTITY_TYPES: { value: string; label: string }[] = [
  { value: "product", label: "Товары" },
  { value: "article", label: "Статьи" },
  { value: "project", label: "Проекты" },
  { value: "video_post", label: "Видео" },
  { value: "company", label: "Компании" },
  { value: "specialist", label: "Специалисты" },
  { value: "category", label: "Категории" },
  { value: "order", label: "Заказы" },
  { value: "user", label: "Пользователи" },
  { value: "account", label: "Аккаунты и входы" },
  { value: "settings", label: "Настройки" },
  { value: "import", label: "Импорт" },
  { value: "invite_code", label: "Инвайт-коды" },
];

/** Откуда пришло действие: подписи для бейджа источника. */
export const SOURCE_LABELS: Record<string, string> = {
  web: "Сайт",
  company: "Кабинет компании",
  specialist: "Кабинет специалиста",
  admin: "Админка",
  import: "Импорт",
  internal: "Сервис",
  system: "Фон",
  email: "Регистрация по почте",
  invite: "Регистрация по инвайту",
};

/**
 * Куда ведёт объект из ленты — только там, где в админке есть экран карточки по
 * id. Для товаров, проектов, видео и категорий такого экрана нет (их правят
 * списком), и ссылка не рисуется вовсе: ведущая в никуда хуже её отсутствия.
 * Зато у объекта любого типа есть ссылка «вся история» — фильтр по
 * `entity_type` + `entity_id` в этой же ленте.
 */
export function entityHref(entity: ActivityEntityRef): string | null {
  if (!entity.id) return null;
  switch (entity.type) {
    case "company":
      return `/admin/companies/${entity.id}`;
    case "specialist":
      return `/admin/specialists/${entity.id}`;
    case "article":
      return `/admin/articles/${entity.id}`;
    default:
      return null;
  }
}

/** Человеческое имя актора: человек по e-mail, машина по метке. */
export function actorName(actor: ActivityActor): string {
  if (actor.name) return actor.name;
  if (actor.label) return actor.label;
  if (actor.id) return `id ${actor.id}`;
  const kind = ACTOR_KINDS.find((row) => row.value === actor.kind);
  return kind ? kind.label : actor.kind;
}

export { formatMoscow } from "./format";
