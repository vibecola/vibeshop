/**
 * Живой поток событий аналитики — типы, запрос и подписи.
 *
 * Источник один: `GET /api/admin/analytics/live` в api-server
 * (services/api-server/app/routers/admin_analytics_live.py), тонкая обёртка над
 * внутренним отчётом сервиса аналитики
 * (services/analytics/internal/reports/live.go). Читается там САМА таблица
 * `events`, а не дневные агрегаты, и это единственное место во всей аналитике,
 * где так делается.
 *
 * **Чем эта страница отличается от кабинета — коротко и навсегда.** Кабинет
 * отвечает «сколько было за период» по дневным агрегатам, которые режут сутки
 * по Москве и складываются раз в день. Здесь вопрос другой: «доехало ли
 * событие, которое приложение отправило только что, и с чем именно». Поэтому:
 *
 *  * числа отсюда НЕ сходятся с кабинетом и не должны. Тут видны нагрузочные
 *    события (`is_load_test`) и незачтённые антинакруткой (`counted: false`) —
 *    агрегат оба вида выбрасывает, а отладке нужны как раз они;
 *  * `devices`/`users` — простой `count(distinct)` за окно, а не охват из
 *    `unique_daily`. За пять минут разница невелика, но это разные величины, и
 *    подписывать их одинаково нельзя;
 *  * окно короткое и с потолком в час. «Покажи за неделю» здесь не бывает —
 *    для этого есть /analytics поверх агрегатов.
 *
 * **Задержка конвейера — часть картины, а не помеха.** Событие попадает в
 * таблицу не в момент отправки, а когда его заберёт воркер аналитики из Redis
 * Stream (XREADGROUP с BLOCK 5000 мс). Поэтому в ответе три времени:
 * `occurred_at` — когда произошло у клиента, `created_at` — когда записано у
 * нас, `now` — время БД на момент запроса. Их разности — `deliveryLag` и
 * `feedAge` — на экран выводятся обе: первая объясняет, почему только что
 * нажатая кнопка появилась не сразу, вторая — что поток вообще остановился.
 *
 * `now` берётся у БД, а не у браузера, намеренно: часы на стенде расходятся с
 * сервером на что угодно, и лаг «−3 секунды» иначе не объяснить.
 *
 * Клиентский модуль: `next/headers` сюда не импортируется.
 */

import type { IconName } from "@/components/icons";

import { apiFetch } from "./auth-client";

/** Потолок окна на стороне аналитики (MaxLiveWindow в live.go). */
export const MAX_WINDOW_SECONDS = 3600;

/** Потолок длины ленты в одном ответе (MaxLiveRecent там же). */
export const MAX_RECENT = 500;

/** Сколько строк ленты держать на экране. Больше просто не читается. */
export const FEED_CAPACITY = 300;

/** Период опроса. Секунда — то, ради чего страница заведена. */
export const POLL_INTERVAL_MS = 1000;

/**
 * Одна клетка разреза «тип объекта × действие».
 *
 * `not_counted` и `test` — подмножества `events`, а не слагаемые рядом с ними:
 * событие может быть и тем, и другим одновременно. Вычитать их из `events`
 * нельзя.
 */
export type LiveGroup = {
  entity_type: string;
  action: string;
  events: number;
  devices: number;
  users: number;
  not_counted: number;
  test: number;
  /** Самое свежее `occurred_at` в клетке — по нему видно затихший поток. */
  last_at: string;
};

/**
 * Объект, по которому за окно было больше всего событий.
 *
 * `entity_label` приходит НЕ из аналитики: та о `mydb` не знает вовсе. Его
 * дописывает api-server join'ом по типу и id. `null` означает ровно «объект по
 * этому id не нашли» — его удалили или id чужой; подписью тогда служит сам id,
 * и придумывать название вместо него нельзя.
 */
export type LiveTopEntity = {
  entity_type: string;
  entity_id: number;
  events: number;
  devices: number;
  last_at: string;
  entity_label?: string | null;
};

/** Разрез по одному строковому измерению: source, платформа. */
export type LiveDimension = {
  /** Пустая строка — значение не прислали. Это факт о продюсере, не пропуск. */
  value: string;
  events: number;
};

/** Деление посекундной гистограммы. Пустые секунды не приезжают. */
export type LiveSecond = {
  second: string;
  events: number;
};

/**
 * Сырое событие как оно лежит в таблице.
 *
 * `device_id: null` — событие не из приложения; `user_id: null` —
 * неавторизованный зритель. Разные вещи, и ни одну нельзя показать нулём.
 *
 * `attributes` — строка JSON как есть, без разбора: страница показывает её
 * содержимое сырым, потому что смысл экрана в том, чтобы увидеть, что
 * приложение реально прислало, а не то, как это поняли по дороге.
 */
export type LiveEvent = {
  id: number;
  entity_type: string;
  entity_id: number;
  action: string;
  occurred_at: string;
  created_at: string;
  source: string | null;
  device_id: string | null;
  user_id: number | null;
  counted: boolean;
  weight: number;
  engagement: number;
  attributes: string | null;
  entity_label?: string | null;
};

export type LiveReport = {
  now: string;
  window_seconds: number;
  events: number;
  devices: number;
  users: number;
  test_events: number;
  not_counted: number;
  /** Курсор для следующего опроса. 0 — за окно не было ни одного события. */
  last_event_id: number;
  last_occurred_at: string | null;
  last_created_at: string | null;
  groups: LiveGroup[];
  top_entities: LiveTopEntity[];
  sources: LiveDimension[];
  platforms: LiveDimension[];
  seconds: LiveSecond[];
  recent: LiveEvent[];
};

export class LiveRequestError extends Error {
  status?: number;
  constructor(message: string, status?: number) {
    super(message);
    this.name = "LiveRequestError";
    this.status = status;
  }
}

/**
 * Сбой сервиса, а не отказ по существу.
 *
 * Отсутствие статуса — оборванная сеть; 5xx — упавшая аналитика (её клиент в
 * api-server превращает любой свой сбой в 503). При опросе раз в секунду это
 * не повод гасить экран: цифры на нём остаются последними известными, а рядом
 * встаёт признак, что поток не читается.
 */
export function isServiceDown(error: unknown): boolean {
  const status = (error as LiveRequestError)?.status;
  return status === undefined || status >= 500;
}

export type LiveParams = {
  windowSeconds: number;
  entityType?: string;
  action?: string;
  /** id последнего показанного события; 0 — отдать хвост окна. */
  afterId?: number;
  recent?: number;
};

export async function fetchLive({
  windowSeconds,
  entityType = "",
  action = "",
  afterId = 0,
  recent = 100,
}: LiveParams): Promise<LiveReport> {
  const params = new URLSearchParams({
    window_seconds: String(Math.min(windowSeconds, MAX_WINDOW_SECONDS)),
    after_id: String(afterId),
    recent: String(Math.min(recent, MAX_RECENT)),
  });
  if (entityType) params.set("entity_type", entityType);
  if (action) params.set("action", action);

  const response = await apiFetch(`/api/admin/analytics/live?${params}`);
  if (!response) {
    throw new LiveRequestError("Не удалось связаться с сервером.");
  }
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    const detail = typeof body?.detail === "string" ? body.detail : "";
    throw new LiveRequestError(detail || "Не удалось прочитать поток событий.", response.status);
  }
  const data = (await response.json().catch(() => null)) as Partial<LiveReport> | null;
  return {
    now: String(data?.now ?? ""),
    window_seconds: Number(data?.window_seconds ?? windowSeconds),
    events: Number(data?.events ?? 0),
    devices: Number(data?.devices ?? 0),
    users: Number(data?.users ?? 0),
    test_events: Number(data?.test_events ?? 0),
    not_counted: Number(data?.not_counted ?? 0),
    last_event_id: Number(data?.last_event_id ?? 0),
    last_occurred_at: data?.last_occurred_at ?? null,
    last_created_at: data?.last_created_at ?? null,
    groups: Array.isArray(data?.groups) ? data.groups : [],
    top_entities: Array.isArray(data?.top_entities) ? data.top_entities : [],
    sources: Array.isArray(data?.sources) ? data.sources : [],
    platforms: Array.isArray(data?.platforms) ? data.platforms : [],
    seconds: Array.isArray(data?.seconds) ? data.seconds : [],
    recent: Array.isArray(data?.recent) ? data.recent : [],
  };
}

/**
 * Окна опроса. Все короткие: сырьё читается по индексу occurred_at, и окно —
 * это то, что пересчитывается каждую секунду.
 */
export const WINDOWS = [
  { value: 60, label: "1 мин" },
  { value: 300, label: "5 мин" },
  { value: 900, label: "15 мин" },
  { value: 3600, label: "1 час" },
] as const;

/**
 * Русские подписи типов объектов.
 *
 * `app` и `screen` — не сущности каталога, а уровень приложения: у первого
 * `entity_id` всегда 0 (объект ровно один), у второго — код экрана из словаря
 * продюсера. Поэтому у них не бывает ни ссылки, ни названия из `mydb`.
 */
export const ENTITY_LABELS: Record<string, string> = {
  product: "Товары",
  company: "Компании",
  specialist: "Специалисты",
  project: "Проекты",
  video_post: "Видео",
  article: "Статьи",
  order: "Заказы",
  app: "Приложение",
  screen: "Экраны",
};

/**
 * Значки типов. Имена — только из сгенерированной карты контуров
 * (`src/components/icons/paths.generated.ts`): значок вне её не «не
 * нарисуется», а не пройдёт типизацию, потому что `IconName` выводится из неё.
 */
export const ENTITY_ICONS: Record<string, IconName> = {
  product: "inventory_2",
  company: "storefront",
  specialist: "person",
  project: "photo_library",
  video_post: "play_circle",
  article: "article",
  order: "shopping_bag",
  app: "mobile",
  screen: "monitoring",
};

/** Значок неизвестного типа: продюсер прислал то, чего нет в словаре. */
export const FALLBACK_ENTITY_ICON: IconName = "help";

/**
 * Русские подписи действий.
 *
 * `impression` и `view` стоят рядом и означают разное: показ карточки — это
 * знаменатель, открытие — числитель, и смысл ровно в их отношении. Подписи
 * выбраны так, чтобы их нельзя было перепутать в списке.
 */
export const ACTION_LABELS: Record<string, string> = {
  view: "Открытия",
  impression: "Показы карточки",
  video_view: "Просмотры видео",
  article_read: "Дочитывания",
  contacts_click: "Клики по контактам",
  favorite_added: "В избранное",
  favorite_removed: "Из избранного",
  add_to_cart: "В корзину",
  remove_from_cart: "Из корзины",
  share: "Поделились",
  checkout_started: "Начало оформления",
  order_created: "Заказы созданы",
  app_open: "Запуски приложения",
  session_end: "Конец сессии",
  screen_view: "Открытия экранов",
};

export function entityLabel(type: string): string {
  return ENTITY_LABELS[type] ?? type;
}

export function actionLabel(action: string): string {
  return ACTION_LABELS[action] ?? action;
}

/**
 * Названия типов в единственном числе — для подписи ОДНОГО объекта.
 *
 * Отдельный словарь, а не отрезанное окончание у множественного: «Компании» →
 * «Компани», «Видео» → «Виде», и на экране это было видно («Компании №1»).
 * Русские окончания правилом из одной строки не выводятся, и притворяться, что
 * выводятся, дороже, чем девять строк словаря.
 */
export const ENTITY_LABELS_ONE: Record<string, string> = {
  product: "Товар",
  company: "Компания",
  specialist: "Специалист",
  project: "Проект",
  video_post: "Видео",
  article: "Статья",
  order: "Заказ",
  app: "Приложение",
  screen: "Экран",
};

/**
 * Подпись объекта в ленте и в топе.
 *
 * Порядок жёсткий: настоящее название, если api-server его нашёл; иначе тип с
 * id. Выдумывать «Товар» без номера нельзя — по этой строке человек идёт
 * искать объект в базе.
 */
export function entityTitle(row: { entity_type: string; entity_id: number; entity_label?: string | null }): string {
  if (row.entity_label) return row.entity_label;
  // У приложения объект ровно один, номер ему не нужен.
  if (row.entity_type === "app") return "Приложение";
  const one = ENTITY_LABELS_ONE[row.entity_type] ?? row.entity_type;
  return `${one} №${row.entity_id}`;
}

/**
 * Адрес объекта в админке — только там, где такая страница действительно есть.
 *
 * `null` означает «ссылки нет», и рисовать вместо неё мёртвую ссылку хуже, чем
 * не рисовать никакой: у товаров, статей и видео своих экранов в этой половине
 * ещё нет, а у экранов приложения не будет никогда.
 */
export function entityHref(row: { entity_type: string; entity_id: number }): string | null {
  if (row.entity_type === "company" && row.entity_id) return `/admin/companies/${row.entity_id}`;
  return null;
}

/** Секунды между двумя метками времени; отрицательные значения зажимаются в 0. */
export function secondsBetween(from: string | null, to: string | null): number | null {
  if (!from || !to) return null;
  const a = Date.parse(from);
  const b = Date.parse(to);
  if (Number.isNaN(a) || Number.isNaN(b)) return null;
  return Math.max(0, (b - a) / 1000);
}

/**
 * Возраст самого свежего события по часам БД: «поток идёт» или «остановился».
 *
 * Считается от `now` ответа, а не от `Date.now()` браузера: часы на стенде
 * расходятся, и возраст «−4 секунды» объяснить было бы нечем.
 */
export function feedAge(report: LiveReport | null): number | null {
  if (!report) return null;
  return secondsBetween(report.last_occurred_at, report.now);
}

/**
 * Лаг конвейера: сколько событие ехало от клиента до записи в таблицу.
 *
 * Величина ожидаемо ненулевая — воркер читает стрим пачками с BLOCK 5000 мс.
 * Смысл её на экране в том, чтобы «событие не появилось сразу» читалось как
 * нормальная работа очереди, а не как потерянное событие.
 */
export function deliveryLag(report: LiveReport | null): number | null {
  if (!report) return null;
  return secondsBetween(report.last_occurred_at, report.last_created_at);
}

/** Время в московском поясе — тем же, которым режутся сутки в аналитике. */
const MSK_TIME = new Intl.DateTimeFormat("ru-RU", {
  timeZone: "Europe/Moscow",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
});

export function formatMoscowTime(value: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return MSK_TIME.format(date);
}

/** «3 с», «1,5 с», «2 мин» — короткая длительность для подписи под числом. */
export function formatSeconds(value: number | null): string | null {
  if (value === null) return null;
  if (value < 10) return `${value.toFixed(1).replace(".", ",").replace(",0", "")} с`;
  if (value < 90) return `${Math.round(value)} с`;
  return `${Math.round(value / 60)} мин`;
}
