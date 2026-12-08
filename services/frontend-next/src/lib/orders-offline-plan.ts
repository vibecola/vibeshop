import type { OrderListItem, OrderStatus } from "./orders";

/**
 * Решения офлайн-копии заказов без браузера и без хранилища (NEC-457).
 *
 * Здесь только чистые функции: что докачать, что стереть, как часто спрашивать
 * сервер. Хранит копию `orders-offline.ts`, исполняет решения `OrdersClient`.
 * Импорты только типовые: файл читает Node-тест.
 */

export type StoredDetailMeta = {
  id: number;
  key: string;
  savedAt: number;
  openedAt: number | null;
};

/**
 * Сколько незавершённых заказов держать на телефоне. Забираются одной
 * страницей (`page_size` у api-server ограничен тем же числом), карточки
 * докачиваются все, без порции на проход.
 */
export const ACTIVE_KEEP = 300;
/** Сколько карточек качать одновременно: первая докачка трёхсот не ждёт минуту. */
export const DETAIL_SYNC_PARALLEL = 4;
export const OPENED_KEEP = 30;
export const ACTIVE_DETAIL_TTL_MS = 15 * 60_000;
export const LIST_STAMP_EVERY_MS = 30_000;
export const POLL_DELAYS_MS = [2000, 5000, 10_000, 20_000, 30_000] as const;

/**
 * Ключ свежести карточки. Одного `updated_at` мало: запись звонка без смены
 * статуса его не трогает (`record_call` в api-server), зато перезвон меняет
 * `callback_scheduled_at`. «Не дозвонились» не меняет ничего, его ловит срок.
 */
export function detailKey(
  order: Pick<OrderListItem, "status" | "updated_at" | "callback_scheduled_at">,
): string {
  return `${order.status}|${order.updated_at}|${order.callback_scheduled_at ?? ""}`;
}

/**
 * Активный — всё, что ещё не выполнено и не отменено. Шире вкладок «Действия»
 * и «В работе»: `confirmed` не входит ни в одну, а карточка нужна и ему.
 */
export function isActiveOrder(status: OrderStatus): boolean {
  return status !== "completed" && status !== "cancelled";
}

/**
 * Список для копии: сотня последних и все незавершённые сверх неё. Без
 * добавки заказ, который давно не трогали, пропал бы из списка без связи, хотя
 * его карточка на телефоне лежит.
 */
export function mergeActive<T extends Pick<OrderListItem, "id">>(latest: T[], active: T[]): T[] {
  const seen = new Set(latest.map((order) => order.id));
  return [...latest, ...active.filter((order) => !seen.has(order.id))];
}

/**
 * Пора ли перечитать незавершённые. Любая правка заказа поднимает его в
 * сотню последних и меняет её отпечаток; звонок без смены статуса этого не
 * делает, его ловит срок.
 */
export function activeListDue(
  fetched: { fingerprint: string; at: number } | null,
  fingerprint: string,
  now: number,
): boolean {
  return !fetched || fetched.fingerprint !== fingerprint || now - fetched.at >= ACTIVE_DETAIL_TTL_MS;
}

/** Какие карточки активных заказов докачать, в порядке списка. */
export function planDetailSync(
  active: Pick<OrderListItem, "id" | "status" | "updated_at" | "callback_scheduled_at">[],
  stored: Map<number, StoredDetailMeta>,
  now: number,
): number[] {
  return active
    .slice(0, ACTIVE_KEEP)
    .filter((order) => {
      const meta = stored.get(order.id);
      return !meta || meta.key !== detailKey(order) || now - meta.savedAt >= ACTIVE_DETAIL_TTL_MS;
    })
    .map((order) => order.id);
}

/** Что стереть: всё, кроме активных и тридцати последних открытых неактивных. */
export function planEviction(stored: StoredDetailMeta[], activeIds: Set<number>): number[] {
  const inactive = stored.filter((meta) => !activeIds.has(meta.id));
  const keep = new Set(
    inactive
      .filter((meta) => meta.openedAt !== null)
      .sort((a, b) => (b.openedAt ?? 0) - (a.openedAt ?? 0))
      .slice(0, OPENED_KEEP)
      .map((meta) => meta.id),
  );
  return inactive.filter((meta) => !keep.has(meta.id)).map((meta) => meta.id);
}

/** Через сколько спросить сервер снова, если подряд не ответил `failures` раз. */
export function nextPollDelay(failures: number): number {
  return POLL_DELAYS_MS[Math.min(Math.max(failures, 0), POLL_DELAYS_MS.length - 1)];
}

/** Поиск без сервера: имя, адрес, номер заказа, телефон от трёх цифр. */
export function searchLocal<T extends Pick<OrderListItem, "id" | "customer_name" | "phone" | "delivery_address">>(
  list: T[],
  query: string,
): T[] {
  const q = query.trim().toLowerCase();
  if (!q) return list;
  const digits = q.replace(/\D/g, "");
  const id = q.replace(/^#/, "");
  return list.filter(
    (order) =>
      (order.customer_name ?? "").toLowerCase().includes(q) ||
      (order.delivery_address ?? "").toLowerCase().includes(q) ||
      String(order.id) === id ||
      (digits.length >= 3 && order.phone.replace(/\D/g, "").includes(digits)),
  );
}

/** «Офлайн. Заказы на 14:32», другой день ещё и датой. */
export function offlineStampLabel(syncedAt: number, now: number): string {
  const at = new Date(syncedAt);
  const time = at.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
  if (at.toDateString() === new Date(now).toDateString()) return `Офлайн. Заказы на ${time}`;
  const date = at.toLocaleDateString("ru-RU", { day: "numeric", month: "short" });
  return `Офлайн. Заказы на ${date}, ${time}`;
}

/**
 * До сервера не дошли: обрыв (`apiFetch` вернул `null`, `OrderApiError` без
 * статуса), таймаут (`AbortError`) или 5xx от nginx. 404 и 403 это ответ
 * сервера, а не его отсутствие. Сравнение по имени, а не `instanceof`:
 * рантайм-импорт `orders.ts` утащил бы сюда `auth-client`.
 */
export function isUnreachableError(err: unknown): boolean {
  if (err instanceof DOMException && (err.name === "AbortError" || err.name === "TimeoutError")) {
    return true;
  }
  if (err instanceof Error && err.name === "OrderApiError") {
    const status = (err as { status?: unknown }).status;
    return status === undefined || (typeof status === "number" && status >= 500);
  }
  return false;
}
