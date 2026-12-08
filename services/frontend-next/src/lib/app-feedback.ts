/**
 * Обращения «сообщить о проблеме» из мобильного приложения — типы и запросы.
 *
 * Источник: `GET /api/admin/app-feedback` и `PATCH /api/admin/app-feedback/{id}`
 * в api-server (`app/routers/admin_app_feedback.py`), таблицы
 * `support.app_feedback` и `support.app_feedback_media`, миграция 158.
 * Контракт целиком — `services/api-server/docs/mobile-app-feedback-api.md`.
 *
 * **Это не тикеты поддержки с сайта.** У тех тред, статусы, назначение админа и
 * непрочитанное, и автор там из `mydb.users`. Здесь переписки нет вовсе: пришёл
 * текст с фотографиями, ответили почтой, закрыли. Автор — мобильный аккаунт из
 * `customer.oauth_accounts`, другая последовательность id, и смешивать две
 * очереди нельзя даже на экране.
 *
 * Два `null`, которые значат разное и оба нормальны:
 *
 *  * `account_id: null` — человек писал без входа. Так и задумано: жалоба
 *    «не могу войти» приходит ровно тогда, когда войти нельзя;
 *  * `email: null` — отвечать некуда. Именно поэтому статус называется
 *    `resolved`, а не `answered`: ответить можно не на всякое обращение, а
 *    закрыть — на всякое.
 *
 * Клиентский модуль: `next/headers` сюда не импортируется, всё ходит через
 * `apiFetch` браузера.
 */

import { apiFetch } from "./auth-client";

export const PAGE_SIZE = 25;

/** Потолок страницы на стороне api-server (`MAX_PAGE_SIZE` в сервисе). */
export const MAX_PAGE_SIZE = 100;

export type FeedbackStatus = "new" | "resolved";

export type FeedbackMedia = {
  url: string;
  /**
   * Превью 512px. `null` — превью не сделалось (не картинка или сбой
   * обработки); тогда показываем сам файл, а не пустое место.
   */
  thumbnail_url: string | null;
};

export type FeedbackItem = {
  id: number;
  status: FeedbackStatus;
  body: string;
  email: string | null;
  account_id: number | null;
  /** Нормализованная платформа: `ios` | `android` | `web` | `other`. */
  platform: string | null;
  os_version: string | null;
  app_version: string | null;
  build_number: string | null;
  device_model: string | null;
  /** Наш device_id — тот же, что в событиях аналитики этого устройства. */
  device_id: string | null;
  city_id: number | null;
  resolved_at: string | null;
  resolved_by: number | null;
  created_at: string;
  media: FeedbackMedia[];
};

export type FeedbackPage = {
  items: FeedbackItem[];
  total: number;
  limit: number;
  offset: number;
};

export class FeedbackRequestError extends Error {
  status?: number;

  constructor(message: string, status?: number) {
    super(message);
    this.name = "FeedbackRequestError";
    this.status = status;
  }
}

async function detail(response: Response, fallback: string): Promise<string> {
  const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
  return typeof body?.detail === "string" ? body.detail : fallback;
}

export async function fetchFeedback({
  status,
  limit = PAGE_SIZE,
  offset = 0,
}: {
  /** `null` — все: фильтр выражается наличием параметра, третьего статуса нет. */
  status: FeedbackStatus | null;
  limit?: number;
  offset?: number;
}): Promise<FeedbackPage> {
  const params = new URLSearchParams({
    limit: String(Math.min(limit, MAX_PAGE_SIZE)),
    offset: String(offset),
  });
  if (status) params.set("status", status);

  const response = await apiFetch(`/api/admin/app-feedback?${params}`);
  if (!response) throw new FeedbackRequestError("Не удалось связаться с сервером.");
  if (!response.ok) {
    throw new FeedbackRequestError(
      await detail(response, "Не удалось загрузить обращения."),
      response.status,
    );
  }
  const data = (await response.json().catch(() => null)) as Partial<FeedbackPage> | null;
  return {
    items: Array.isArray(data?.items) ? data.items : [],
    total: Number(data?.total ?? 0),
    limit: Number(data?.limit ?? limit),
    offset: Number(data?.offset ?? offset),
  };
}

/** Сменить статус. Возвращает обращение целиком — им и правится строка списка. */
export async function setFeedbackStatus(
  id: number,
  status: FeedbackStatus,
): Promise<FeedbackItem> {
  const response = await apiFetch(`/api/admin/app-feedback/${id}`, {
    method: "PATCH",
    body: { status },
  });
  if (!response) throw new FeedbackRequestError("Не удалось связаться с сервером.");
  if (!response.ok) {
    throw new FeedbackRequestError(
      await detail(response, "Не удалось изменить статус."),
      response.status,
    );
  }
  return (await response.json()) as FeedbackItem;
}

const PLATFORMS: Record<string, string> = {
  ios: "iOS",
  android: "Android",
  web: "Веб",
};

/**
 * Техданные обращения парами «подпись — значение», пустые выброшены.
 *
 * Не «не указано» напротив каждой пустой строки: старая сборка приложения их
 * просто не шлёт, и восемь прочерков подряд занимают место, ничего не сообщая.
 * Тот же список и в том же порядке собирает письмо админам
 * (`_feedback_tech_lines` в api-server), и расходиться им незачем.
 */
export function techLines(item: FeedbackItem): { label: string; value: string }[] {
  const pairs: [string, string | number | null][] = [
    ["Платформа", item.platform ? PLATFORMS[item.platform] || item.platform : null],
    ["Версия ОС", item.os_version],
    ["Версия приложения", item.app_version],
    ["Сборка", item.build_number],
    ["Устройство", item.device_model],
    ["Город", item.city_id],
  ];
  return pairs
    .filter(([, value]) => value !== null && value !== "")
    .map(([label, value]) => ({ label, value: String(value) }));
}

/**
 * Дата и время по Москве — общий `formatMoscow` (`lib/format.ts`).
 *
 * Пояс здесь не косметика: в письме админам об обращении стоит московское
 * время, и зритель из другого пояса увидел бы у одного обращения два времени.
 */
export { formatMoscow } from "./format";
