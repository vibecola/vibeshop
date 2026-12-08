/**
 * Заказы кабинета компании: типы ответов, обёртки над API и форматирование.
 *
 * Порт «шапки» static/js/orders.js — того, что там лежало до первой функции
 * рендера. Разделение то же, что у остальных разделов: типы и запросы здесь,
 * разметка в компонентах.
 *
 * Заказов у компании немного, и списка в Typesense для них нет — он приходит
 * из PostgreSQL через REST. Typesense нужен ровно в одном месте: пикер товаров
 * при правке состава (`searchPickerProducts`).
 *
 * Денежные и количественные поля api-server отдаёт из Decimal, и приезжают они
 * строками, а не числами. Оригинал поэтому везде звал `parseFloat`; здесь то же
 * самое делает `toNum`, и типы честно объявлены `Decimalish`.
 */

import type { IconName } from "@/components/icons";

import { apiFetch } from "./auth-client";
import { typesenseSearch } from "./typesense";

/** Decimal из api-server: JSON-строка, но иногда и число. */
export type Decimalish = string | number;

export type OrderStatus =
  | "new"
  | "awaiting_call"
  | "callback_scheduled"
  | "confirmed"
  | "preparing"
  | "ready_for_pickup"
  | "in_delivery"
  | "completed"
  | "cancelled";

export type OrderType = "delivery" | "pickup";

export type CallResult = "no_answer" | "callback_requested" | "confirmed" | "cancelled";

export type ItemChangeType = "item_added" | "item_removed" | "item_quantity_changed";

/**
 * Подписи статусов.
 *
 * `confirmed` живым заказам больше не присваивают — звонок-подтверждение сразу
 * переводит в `preparing`. Строка остаётся ради истории: старые записи
 * order_status_history на неё ссылаются, и без подписи таймлайн показал бы
 * сырой идентификатор.
 */
export const STATUS: Record<OrderStatus, { label: string; icon: IconName; cls: string }> = {
  new: { label: "Новый", icon: "fiber_new", cls: "s-new" },
  awaiting_call: { label: "Ждёт звонка", icon: "phone_callback", cls: "s-awaiting_call" },
  callback_scheduled: {
    label: "Перезвон назначен",
    icon: "phone_callback",
    cls: "s-callback_scheduled",
  },
  confirmed: { label: "Подтверждён", icon: "check_circle", cls: "s-confirmed" },
  preparing: { label: "В сборке", icon: "inventory", cls: "s-preparing" },
  ready_for_pickup: {
    label: "Готов к выдаче",
    icon: "storefront",
    cls: "s-ready_for_pickup",
  },
  in_delivery: { label: "В доставке", icon: "local_shipping", cls: "s-in_delivery" },
  completed: { label: "Выполнен", icon: "task_alt", cls: "s-completed" },
  cancelled: { label: "Отменён", icon: "cancel", cls: "s-cancelled" },
};

export function statusLabel(status: string): string {
  return STATUS[status as OrderStatus]?.label ?? status;
}

export function statusCls(status: string): string {
  return STATUS[status as OrderStatus]?.cls ?? "s-outline";
}

/**
 * Статусы, в которых состав заказа ещё можно править.
 *
 * Откат на `awaiting_call` из последующих статусов запрещён намеренно: состав
 * редактируется на месте, а статусные качели ломают аудит и засоряют историю.
 */
export const EDITABLE_ITEMS_STATUSES: OrderStatus[] = [
  "awaiting_call",
  "callback_scheduled",
  "preparing",
  "ready_for_pickup",
  "in_delivery",
];

/** Срок доставки/самовывоза правится только в сборке. */
export const DELIVERY_EDITABLE_STATUSES: OrderStatus[] = ["preparing"];
/** До звонка сроков ещё нет — карточка показывает подсказку вместо даты. */
export const PRE_CALL_STATUSES: OrderStatus[] = ["awaiting_call", "callback_scheduled"];

// ── Ответы api-server ──────────────────────────────────────────────
// Держатся в согласии с app/models/orders.py вручную: поле, помеченное там
// `| None`, обязано быть `| null` здесь.

export type OrderListItem = {
  id: number;
  /**
   * Номер заказа внутри компании: у первого заказа новой компании — 1.
   *
   * `id` сквозной на всю платформу, и первый заказ новичка приходил с номером
   * вроде 41287. Человеку показывают этот номер, а адресуют заказ по-прежнему
   * `id`: на нём построены ссылки, `?order=`, копия на телефоне и все ручки.
   *
   * `null` — заказ записан до миграции 181 api-server: показываем `id`,
   * другого имени у такого заказа нет. Форматирует `orderNumber`.
   */
  company_order_number: number | null;
  customer_id: number;
  /**
   * Код покупателя ровно в том виде, в каком он лежит в QR у него в
   * приложении: `customer_id`, закодированный `account_qr_code` в api-server.
   * Пустая строка: у аккаунта кода нет, и сканом такой заказ не найти.
   */
  customer_qr_code: string;
  company_id: number;
  status: OrderStatus;
  type: OrderType;
  customer_name: string | null;
  delivery_address: string | null;
  delivery_geo: string | null;
  delivery_date: string | null;
  phone: string;
  customer_comment: string | null;
  manager_comment: string | null;
  total_amount: Decimalish | null;
  /**
   * Промокод, с которым оформлен заказ («БЛАГО»), и сколько рублей он снял.
   * Код ложится на заказ и тогда, когда ни одна позиция компании не
   * подешевела: `promo_discount` у такого заказа `null`. Строку над итогом
   * собирает `orderPromoLine` из `lib/order-promo.ts`.
   */
  promo_code: string | null;
  promo_discount: Decimalish | null;
  callback_scheduled_at: string | null;
  created_at: string;
  updated_at: string;
};

export type ProductSnapshot = {
  name?: string | null;
  sku?: string | null;
  unit?: string | null;
  avatar_url?: string | null;
  /** Процент промокода, запечённый при оформлении; у позиции без скидки ключа нет. */
  promo_percent?: number | null;
};

export type OrderItem = {
  id: number;
  product_id: number | null;
  quantity: Decimalish;
  unit_price: Decimalish | null;
  line_total: Decimalish | null;
  product_snapshot: ProductSnapshot;
  created_at: string;
  /** Цена за единицу до промокода; `null` у позиции без скидки. Зачёркивается. */
  price_before_promo: Decimalish | null;
  promo_code: string | null;
};

export type OrderCall = {
  id: number;
  order_id: number;
  company_user_id: number | null;
  called_at: string;
  result: CallResult;
  callback_at: string | null;
  note: string | null;
  created_at: string;
};

export type OrderHistoryEntry = {
  id: number;
  order_id: number;
  from_status: OrderStatus | null;
  to_status: OrderStatus;
  changed_by_role: string;
  changed_by_company_user_id: number | null;
  changed_by_customer_id: number | null;
  comment: string | null;
  call_id: number | null;
  created_at: string;
};

export type OrderItemChange = {
  id: number;
  order_id: number;
  change_type: ItemChangeType;
  product_id: number | null;
  product_name_snapshot: string | null;
  old_quantity: Decimalish | null;
  new_quantity: Decimalish | null;
  changed_by_company_user_id: number;
  comment: string | null;
  created_at: string;
};

export type OrderItemBrief = {
  name: string | null;
  quantity: Decimalish | null;
  unit: string | null;
  line_total: Decimalish | null;
  avatar_url: string | null;
  price_before_promo: Decimalish | null;
};

export type OtherOrderPreview = {
  id: number;
  company_order_number: number | null;
  status: OrderStatus;
  created_at: string;
  total_amount: Decimalish | null;
  items_count: number;
  preview_image: string | null;
  sequence_number: number | null;
  top_items: OrderItemBrief[];
  /** Только в выдаче поиска по заказам клиента. */
  matched_items?: string[];
};

/** Компания-владелец заказа: `CompanyBrief` из app/models/orders.py. */
export type OrderCompanyBrief = {
  id: number;
  name: string;
  logo_thumbnail: string | null;
};

export type OrderDetail = OrderListItem & {
  /**
   * Чей это заказ. Кабинету не нужно — он и так знает свою компанию, — но
   * сервер отдаёт поле всем (`OrderDetailResponse.company`), и админской
   * карточке оно и есть ответ на главный вопрос. `null` означает «компанию по
   * этому id не нашли».
   */
  company: OrderCompanyBrief | null;
  items: OrderItem[];
  history: OrderHistoryEntry[];
  history_count: number;
  calls: OrderCall[];
  calls_count: number;
  item_changes: OrderItemChange[];
  item_changes_count: number;
  other_orders: OtherOrderPreview[];
  other_orders_count: number;
};

export type OrdersStats = {
  new: number;
  awaiting_call: number;
  callback: number;
  in_work: number;
  completed: number;
  total_active: number;
};

export type OrdersListResponse = {
  items: OrderListItem[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
  stats: OrdersStats;
};

export type CustomerOrdersResponse = {
  orders: OtherOrderPreview[];
  total_count: number;
};

// ── Запросы ────────────────────────────────────────────────────────

/**
 * Ошибка запроса с осмысленным текстом от бэкенда.
 *
 * FastAPI кладёт причину в `detail`, и показать её человеку важнее, чем номер
 * статуса: «нельзя удалить последнюю позицию» объясняет отказ, «HTTP 400» — нет.
 * `status` хранится отдельно: 404 и 403 на детали заказа означают не сбой, а
 * чужой или удалённый заказ, и говорить об этом надо иначе.
 */
export class OrderApiError extends Error {
  status?: number;

  constructor(message: string, status?: number) {
    super(message);
    this.name = "OrderApiError";
    this.status = status;
  }
}

async function unwrap<T>(res: Response | null): Promise<T> {
  if (!res) throw new OrderApiError("Сеть недоступна");
  if (!res.ok) {
    const data = (await res.json().catch(() => null)) as {
      detail?: unknown;
      message?: unknown;
    } | null;
    const raw = data?.detail ?? data?.message;
    let msg = `HTTP ${res.status}`;
    if (typeof raw === "string" && raw) {
      msg = raw;
    } else if (Array.isArray(raw)) {
      const joined = raw
        .map((item) => (item as { msg?: string })?.msg)
        .filter(Boolean)
        .join("; ");
      if (joined) msg = joined;
    }
    throw new OrderApiError(msg, res.status);
  }
  if (res.status === 204) return null as T;
  return (await res.json()) as T;
}

/** Сколько заказов приезжает одной страницей: первая — «последние сто». */
export const ORDERS_PAGE_SIZE = 100;

export async function fetchOrders(
  query: string,
  signal?: AbortSignal,
  page = 1,
): Promise<OrdersListResponse> {
  const params = new URLSearchParams({ page_size: String(ORDERS_PAGE_SIZE), page: String(page) });
  if (query) params.set("q", query);
  return unwrap<OrdersListResponse>(await apiFetch(`/api/company/orders?${params}`, { signal }));
}

/** Незавершённые заказы одной страницей, свежие первыми: их держит копия без связи. */
export async function fetchActiveOrders(limit: number, signal?: AbortSignal): Promise<OrdersListResponse> {
  const params = new URLSearchParams({ active: "true", page_size: String(limit), page: "1" });
  return unwrap<OrdersListResponse>(await apiFetch(`/api/company/orders?${params}`, { signal }));
}

export async function fetchOrder(id: number, signal?: AbortSignal): Promise<OrderDetail> {
  return unwrap<OrderDetail>(await apiFetch(`/api/company/orders/${id}`, { signal }));
}

export async function patchOrder(
  id: number,
  body: { delivery_date?: string | null; manager_comment?: string | null },
): Promise<OrderDetail> {
  return unwrap<OrderDetail>(
    await apiFetch(`/api/company/orders/${id}`, { method: "PATCH", body }),
  );
}

export async function patchOrderStatus(
  id: number,
  body: { current_status: OrderStatus; status: OrderStatus; comment?: string | null },
): Promise<unknown> {
  return unwrap(
    await apiFetch(`/api/company/orders/${id}/status`, { method: "PATCH", body }),
  );
}

export async function acceptOrder(id: number): Promise<OrderDetail> {
  return unwrap<OrderDetail>(
    await apiFetch(`/api/company/orders/${id}/accept`, { method: "POST" }),
  );
}

export async function postOrderCall(
  id: number,
  body: { result: CallResult; callback_at?: string; note?: string | null },
): Promise<OrderCall> {
  return unwrap<OrderCall>(
    await apiFetch(`/api/company/orders/${id}/calls`, { method: "POST", body }),
  );
}

export async function addOrderItem(
  id: number,
  body: { product_id: number; quantity: string },
): Promise<OrderItem> {
  return unwrap<OrderItem>(
    await apiFetch(`/api/company/orders/${id}/items`, { method: "POST", body }),
  );
}

export async function patchOrderItem(
  id: number,
  itemId: number,
  body: { quantity: string },
): Promise<OrderItem> {
  return unwrap<OrderItem>(
    await apiFetch(`/api/company/orders/${id}/items/${itemId}`, {
      method: "PATCH",
      body,
    }),
  );
}

/**
 * Удаление позиции. Тело у DELETE необязательное, но оно есть: комментарий
 * попадает в историю заказа и объясняет, почему позиции не стало.
 */
export async function deleteOrderItem(
  id: number,
  itemId: number,
  body?: { comment: string } | null,
): Promise<void> {
  await unwrap(
    await apiFetch(`/api/company/orders/${id}/items/${itemId}`, {
      method: "DELETE",
      ...(body ? { body } : {}),
    }),
  );
}

export async function searchCustomerOrders(
  orderId: number,
  query: string,
): Promise<CustomerOrdersResponse> {
  const params = new URLSearchParams({ limit: "100" });
  if (query) params.set("q", query);
  return unwrap<CustomerOrdersResponse>(
    await apiFetch(`/api/company/orders/${orderId}/customer-orders?${params}`),
  );
}

// ── Пикер товаров ──────────────────────────────────────────────────

export type PickerProduct = {
  /**
   * Номер товара числом, как в `OrderItem.product_id`.
   *
   * В документе Typesense `id` — всегда строка (поле служебное, коллекция
   * хранит его только так), и пикер сравнивал `"123" === 123`: строка заказа
   * для этого товара не находилась никогда. Значит «в заказе» не загоралось,
   * ноль не удалял позицию, а каждое нажатие плюса уходило новым POST — товар
   * не складывался, а вставал в столбец отдельными строками. Приведение
   * делается здесь, на границе, а не в каждом сравнении.
   */
  id: number;
  name?: string | null;
  sku?: string | null;
  brand?: string | null;
  price?: number | null;
  image_thumbnail?: string | null;
  /** Подсветка совпадений от Typesense: готовый экранированный HTML с <mark>. */
  hlName: string | null;
  hlSku: string | null;
};

type PickerDoc = Omit<PickerProduct, "hlName" | "hlSku" | "id"> & { id: string };

type PickerHit = {
  document: PickerDoc;
  highlight?: { name?: { value?: string }; sku?: { value?: string } };
};

/**
 * Поиск товаров компании для пикера.
 *
 * `search_text` в коллекции появился позже самой коллекции: пока реиндекс не
 * прошёл, Typesense отвечает ошибкой про неизвестное поле. Оригинал в этом
 * случае повторял запрос по `name,sku`, и запасной путь остаётся — иначе на
 * несвежем индексе пикер просто не открывается.
 */
export async function searchPickerProducts(query: string): Promise<PickerProduct[]> {
  const base = {
    collection: "products",
    q: query || "*",
    filter_by: "is_published:=true",
    per_page: 30,
    page: 1,
    highlight_full_fields: "name,sku",
  };

  let result = await typesenseSearch<PickerDoc>({
    ...base,
    query_by: "name,sku,search_text",
    query_by_weights: "4,2,1",
  });

  if (result.error?.includes("search_text")) {
    result = await typesenseSearch<PickerDoc>({ ...base, query_by: "name,sku" });
  }
  if (result.error) throw new OrderApiError(result.error);

  return ((result.hits ?? []) as PickerHit[])
    .map((hit) => ({
      ...hit.document,
      id: Number(hit.document.id),
      hlName: hit.highlight?.name?.value ?? null,
      hlSku: hit.highlight?.sku?.value ?? null,
    }))
    .filter((product) => Number.isFinite(product.id));
}

// ── Форматирование ─────────────────────────────────────────────────

/**
 * Номер заказа так, как его называют вслух: «№7» — седьмой заказ этой компании.
 *
 * Пустой номер (заказ старше миграции 181 или записанный в окно деплоя) — это
 * «#id»: показать нечего, кроме ключа, и решётка отличает его от номера, чтобы
 * два заказа с разными числами нельзя было принять за соседей по нумерации.
 */
export function orderNumber(order: {
  id: number;
  company_order_number?: number | null;
}): string {
  return order.company_order_number ? `№${order.company_order_number}` : `#${order.id}`;
}

/** Decimal-строка или число → число; всё остальное → null. */
export function toNum(value: Decimalish | null | undefined): number | null {
  if (value === null || value === undefined) return null;
  const n = typeof value === "number" ? value : Number.parseFloat(value);
  return Number.isFinite(n) ? n : null;
}

export function fmtMoney(value: Decimalish | null | undefined): string {
  const n = toNum(value);
  if (n === null) return "—";
  return `${n.toLocaleString("ru-RU", { maximumFractionDigits: 0 })} ₽`;
}

export function fmtQty(value: Decimalish | null | undefined): string {
  const n = toNum(value);
  if (n === null) return value === null || value === undefined ? "—" : String(value);
  return n.toLocaleString("ru-RU", { maximumFractionDigits: 3 });
}

/**
 * Момент времени из ответа сервера. Секундные эпохи оттуда не приходят, но
 * оригинал их допускал, и запас стоит одной проверки.
 */
export function tsToDate(ts: string | number | null | undefined): Date | null {
  if (!ts) return null;
  const d = new Date(typeof ts === "number" && ts < 1e12 ? ts * 1000 : ts);
  return Number.isNaN(d.getTime()) ? null : d;
}

export function fmtRelative(date: Date | null): string {
  if (!date) return "";
  const now = new Date();
  const diff = (now.getTime() - date.getTime()) / 1000;
  if (diff < 60) return "только что";
  if (diff < 3600) return `${Math.floor(diff / 60)} мин`;
  const time = date.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
  if (date.toDateString() === now.toDateString()) return time;
  const yesterday = new Date(now);
  yesterday.setDate(now.getDate() - 1);
  if (date.toDateString() === yesterday.toDateString()) return `вчера ${time}`;
  return date.toLocaleDateString("ru-RU", { day: "numeric", month: "short" });
}

export function fmtDateTime(date: Date | null): string {
  if (!date) return "";
  return date.toLocaleString("ru-RU", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** Телефон открывается принятием заказа, поэтому у нового его ещё не видно. */
export function canShowPhone(status: OrderStatus): boolean {
  return status !== "new";
}

export function phonePretty(phone: string | null | undefined): string {
  const d = (phone || "").replace(/\D/g, "");
  if (d.length === 11) {
    return `+${d[0]} ${d.slice(1, 4)} ${d.slice(4, 7)}-${d.slice(7, 9)}-${d.slice(9, 11)}`;
  }
  return phone || "";
}

export function pluralize(n: number, one: string, few: string, many: string): string {
  const mod10 = n % 10;
  const mod100 = n % 100;
  if (mod10 === 1 && mod100 !== 11) return one;
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return few;
  return many;
}

export function roleLabel(role: string): string {
  const map: Record<string, string> = {
    customer: "клиент",
    company_user: "менеджер",
    company: "менеджер",
    system: "система",
  };
  return map[role] ?? role;
}

/** Значение для `<input type="date">` — локальная дата, не UTC. */
export function dateInputValue(d: Date | null): string {
  if (!d) return "";
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${d.getFullYear()}-${m}-${day}`;
}

export function timeInputValue(d: Date | null): string {
  if (!d) return "";
  const h = String(d.getHours()).padStart(2, "0");
  const m = String(d.getMinutes()).padStart(2, "0");
  return `${h}:${m}`;
}

// ── Списочная логика: вкладки, сортировка, счётчики ────────────────

export const ACTION_FILTER = "awaiting_call,callback_scheduled";
export const WORK_FILTER = "preparing,ready_for_pickup,in_delivery";

/**
 * Какие статусы попадают на вкладку. Ключ вкладки — не то же самое, что список
 * статусов: «Действия» ловит ещё и `new`, которого в её ключе нет.
 */
const TAB_GROUPS: Record<string, OrderStatus[]> = {
  [ACTION_FILTER]: ["new", "awaiting_call", "callback_scheduled"],
  [WORK_FILTER]: ["preparing", "ready_for_pickup", "in_delivery"],
  completed: ["completed"],
};

export const TABS = [
  { filter: ACTION_FILTER, label: "Действия" },
  { filter: WORK_FILTER, label: "В работе" },
  { filter: "completed", label: "Готово" },
  { filter: "all", label: "Все" },
];

export function filterOrders(list: OrderListItem[], filter: string): OrderListItem[] {
  if (filter === "all") return list;
  const statuses = TAB_GROUPS[filter] ?? (filter.split(",") as OrderStatus[]);
  return list.filter((o) => statuses.includes(o.status));
}

export function countForTab(filter: string, stats: OrdersStats | null): number {
  if (!stats) return 0;
  if (filter === "all") return stats.total_active || 0;
  if (filter === ACTION_FILTER) {
    return (stats.new || 0) + (stats.awaiting_call || 0) + (stats.callback || 0);
  }
  if (filter === WORK_FILTER) return stats.in_work || 0;
  if (filter === "completed") return stats.completed || 0;
  return 0;
}

/**
 * Порядок списка: просроченный перезвон → очередь звонков → новые → в работе →
 * закрытые. Внутри групп старое сверху, и только у закрытых наоборот: очередь
 * работы читается сверху вниз, а архив — от свежего.
 */
export function sortOrders(list: OrderListItem[]): OrderListItem[] {
  const now = Date.now();
  const group = (o: OrderListItem): number => {
    const cbAt = o.callback_scheduled_at
      ? new Date(o.callback_scheduled_at).getTime()
      : null;
    if (cbAt && cbAt < now) return 0;
    if (o.status === "awaiting_call" || o.status === "callback_scheduled") return 1;
    if (o.status === "new") return 2;
    if (["preparing", "ready_for_pickup", "in_delivery"].includes(o.status)) return 3;
    return 4;
  };
  return [...list].sort((a, b) => {
    const ga = group(a);
    const gb = group(b);
    if (ga !== gb) return ga - gb;
    if (ga === 0) {
      return (
        new Date(a.callback_scheduled_at ?? 0).getTime() -
        new Date(b.callback_scheduled_at ?? 0).getTime()
      );
    }
    const aT = new Date(a.created_at).getTime();
    const bT = new Date(b.created_at).getTime();
    return ga === 4 ? bT - aT : aT - bT;
  });
}

/**
 * Отпечаток списка для фонового обновления: перерисовывать имеет смысл только
 * когда изменилось видимое. Без этого таймер раз в две секунды дёргал бы
 * список на ровном месте.
 */
export function listFingerprint(list: OrderListItem[]): string {
  return list
    .map((o) => `${o.id}:${o.status}:${o.callback_scheduled_at || ""}:${o.updated_at || ""}`)
    .join("|");
}

// ── QR покупателя ──────────────────────────────────────────────────

/**
 * Код покупателя: семь латинских букв, `CODE_LENGTH` и алфавит из
 * api-server/app/utils/short_code.py. Формат там заморожен (коды уже на руках
 * у людей), поэтому записать его здесь второй раз безопасно: разойтись ему не с
 * чем. Нужен он ради одного вопроса — отличить «это вообще не наш QR» от «у
 * этого покупателя нет заказов», а ответы на них разные.
 */
const CUSTOMER_CODE = /^[a-z]{7}$/;

/**
 * Русская раскладка поверх латинских клавиш.
 *
 * Ручной сканер штрихкодов — это клавиатура: он шлёт коды клавиш, а букву
 * выбирает раскладка системы. На кассе с включённым русским `abcdefg`
 * приезжает как `фисвуап`, и без обратного перевода код не нашёлся бы никогда,
 * хотя сканер отработал верно. Буквы кода только латинские, поэтому перевод
 * однозначен.
 */
const RU_TO_LAT: Record<string, string> = {
  ф: "a", и: "b", с: "c", в: "d", у: "e", а: "f", п: "g", р: "h", ш: "i",
  о: "j", л: "k", д: "l", ь: "m", т: "n", щ: "o", з: "p", й: "q", к: "r",
  ы: "s", е: "t", г: "u", м: "v", ц: "w", ч: "x", н: "y", я: "z",
};

/** Текст скана → код покупателя, или `null`, если это не он. */
export function parseCustomerCode(raw: string): string | null {
  const code = Array.from(raw.trim().toLowerCase(), (ch) => RU_TO_LAT[ch] ?? ch).join("");
  return CUSTOMER_CODE.test(code) ? code : null;
}

/**
 * Заказы покупателя, показавшего QR, — из уже загруженного списка, без запроса.
 *
 * Готовые к выдаче стоят первыми: за ними человек и подошёл к стойке. Дальше
 * обычный порядок списка (`sortOrders`), включая закрытые: «а прошлый заказ
 * где?» спрашивают у той же стойки.
 */
export function customerOrders(list: OrderListItem[], code: string): OrderListItem[] {
  const mine = list.filter((o) => o.customer_qr_code === code);
  const ready = mine.filter((o) => o.status === "ready_for_pickup");
  const rest = mine.filter((o) => o.status !== "ready_for_pickup");
  return [...sortOrders(ready), ...sortOrders(rest)];
}

/**
 * Прогресс по циклу: Новый → Принят → Звонок → Сборка → Выдача/Доставка.
 * `null` — трекер не рисуем: отменённый заказ цикл не прошёл, и показывать его
 * шаги наполовину пройденными значит врать про исход.
 */
export function stepIndex(status: OrderStatus): number | null {
  if (status === "cancelled") return null;
  if (status === "completed") return 5;
  if (status === "ready_for_pickup" || status === "in_delivery") return 4;
  if (status === "preparing") return 3;
  if (status === "new") return 0;
  return 2;
}

/** Пресеты времени перезвона в форме звонка. */
export function callbackPreset(kind: "+1h" | "evening" | "tomorrow-morning"): Date {
  const d = new Date();
  if (kind === "+1h") {
    d.setHours(d.getHours() + 1);
    d.setMinutes(0, 0, 0);
  } else if (kind === "evening") {
    if (d.getHours() < 18) {
      d.setHours(18, 0, 0, 0);
    } else {
      d.setDate(d.getDate() + 1);
      d.setHours(18, 0, 0, 0);
    }
  } else {
    d.setDate(d.getDate() + 1);
    d.setHours(10, 0, 0, 0);
  }
  return d;
}

/** Время перезвона по умолчанию — ближайший круглый час через два часа. */
export function suggestedCallbackAt(): Date {
  const d = new Date();
  d.setHours(d.getHours() + 2);
  d.setMinutes(0, 0, 0);
  return d;
}

/**
 * Срок доставки: «2 марта, пн» плюс отношение к сегодня. Относительная подпись
 * важнее абсолютной — «Завтра» менеджер читает без счёта в уме.
 */
export function fmtDeliveryDate(
  iso: string | null,
): { pretty: string; rel: string; diffDays: number } | null {
  if (!iso) return null;
  const [y, m, d] = iso.split("-").map(Number);
  if (!y || !m || !d) return null;
  const date = new Date(y, m - 1, d);
  if (Number.isNaN(date.getTime())) return null;
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const diffDays = Math.round((date.getTime() - today.getTime()) / 86400000);
  let rel: string;
  if (diffDays === 0) rel = "Сегодня";
  else if (diffDays === 1) rel = "Завтра";
  else if (diffDays === 2) rel = "Послезавтра";
  else if (diffDays === -1) rel = "Вчера";
  else if (diffDays > 0) rel = `Через ${diffDays} дн.`;
  else rel = `${-diffDays} дн. назад`;
  return {
    pretty: date.toLocaleDateString("ru-RU", {
      day: "numeric",
      month: "long",
      weekday: "short",
    }),
    rel,
    diffDays,
  };
}

/**
 * Срок отгрузки для строки списка: короткая подпись и её тон.
 *
 * Отдельно от `fmtDeliveryDate`, потому что вопрос другой. В карточке заказа
 * дата стоит целиком («14 марта, сб»), а в строке списка на неё есть угол
 * шириной в слово: там важно не какое число, а успеваем ли. Поэтому ближние
 * дни названы словом, дальние — датой, а прошедший срок покрашен: он и есть
 * повод открыть заказ.
 *
 * Пустой срок — не ошибка и не ноль: на предзвонковых статусах его ещё не
 * назначали. Так и написано словами, потому что пустое место в этой колонке
 * читалось бы как «не загрузилось».
 */
export function deliveryDueBadge(
  iso: string | null,
): { label: string; tone: "none" | "past" | "soon" | "later" } | null {
  const due = fmtDeliveryDate(iso);
  if (!due) return { label: "срок не задан", tone: "none" };
  if (due.diffDays < 0) return { label: due.rel, tone: "past" };
  if (due.diffDays === 0) return { label: due.rel, tone: "soon" };
  if (due.diffDays <= 2) return { label: due.rel, tone: "later" };
  const [y, m, d] = iso!.split("-").map(Number);
  return {
    label: new Date(y, m - 1, d).toLocaleDateString("ru-RU", {
      day: "numeric",
      month: "short",
    }),
    tone: "later",
  };
}

export function deliveryPresets(): { iso: string; label: string }[] {
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const mk = (days: number, label: string) => {
    const d = new Date(today);
    d.setDate(today.getDate() + days);
    return { iso: dateInputValue(d), label };
  };
  return [mk(0, "Сегодня"), mk(1, "Завтра"), mk(3, "+3 дня"), mk(7, "+1 нед")];
}

/**
 * Показывать ли карточку сроков.
 *
 * У нового заказа её нет — сроки назначают после звонка. На предзвонковых
 * статусах карточка есть даже без даты: она объясняет, что срок появится после
 * разговора, и это ответ на вопрос «а где дата», который иначе задают в
 * поддержку.
 */
export function shouldShowDeliveryCard(order: OrderDetail): boolean {
  if (order.status === "new") return false;
  if (DELIVERY_EDITABLE_STATUSES.includes(order.status)) return true;
  if (PRE_CALL_STATUSES.includes(order.status)) return true;
  const hasDate = !!order.delivery_date;
  if (order.type === "pickup") return hasDate;
  return !!order.delivery_address || hasDate;
}

/** Что предлагать нажать в карточке действий на статусах «в работе». */
export function nextActionsFor(
  order: OrderListItem,
): { status: OrderStatus; label: string; icon: IconName }[] {
  if (order.status === "preparing") {
    return order.type === "delivery"
      ? [{ status: "in_delivery", label: "Передать в доставку", icon: "local_shipping" }]
      : [{ status: "ready_for_pickup", label: "Готов к выдаче", icon: "storefront" }];
  }
  if (order.status === "ready_for_pickup" || order.status === "in_delivery") {
    return [{ status: "completed", label: "Отметить выполненным", icon: "task_alt" }];
  }
  return [];
}
