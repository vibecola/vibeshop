/**
 * Заказы всей площадки — админский раздел `/admin/orders`.
 *
 * Кабинетный `lib/orders.ts` знает заказ изнутри: статусы, подписи, деньги,
 * телефоны, история. Всё это берётся оттуда и здесь не повторяется — вторая
 * таблица подписей статусов разошлась бы с первой на первом же новом статусе,
 * и один и тот же заказ назывался бы в кабинете и в админке по-разному.
 *
 * Здесь лежит только то, чего в кабинете быть не может: компания в строке,
 * сводка по площадке и отбор, в котором компания — фильтр, а не условие
 * доступа.
 *
 * Источник — `api-server/app/routers/admin_orders.py`. Поля, помеченные там
 * `| None`, обязаны быть `| null` здесь: подставленный вместо них ноль соврал
 * бы ровно в том месте, куда смотрят в первую очередь.
 */

import { apiFetch } from "./auth-client";
import {
  OrderApiError,
  type Decimalish,
  type OrderDetail,
  type OrderListItem,
  type OrderStatus,
  type OrderType,
} from "./orders";

/** Порядок ленты. Значения совпадают с `AdminOrdersSort` на сервере. */
export type AdminOrdersSort = "updated" | "created" | "oldest" | "amount";

export type AdminOrderCompany = {
  id: number;
  name: string;
  logo_thumbnail: string | null;
};

export type AdminOrderRow = OrderListItem & {
  /** `null` — компанию по этому id не нашли. Строку это не прячет: она и есть сигнал. */
  company: AdminOrderCompany | null;
  items_count: number;
  /** Заказ от нагрузочного прогона. По умолчанию такие не приходят вовсе. */
  is_load_test: boolean;
};

export type AdminOrdersPage = {
  items: AdminOrderRow[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
};

export type AdminOrdersCompanyRow = {
  id: number;
  name: string;
  orders: number;
  active: number;
  last_order_at: string | null;
};

export type AdminOrdersTotals = {
  orders: number;
  active: number;
  new: number;
  awaiting_call: number;
  in_work: number;
  completed: number;
  cancelled: number;
  /** Не принят компанией больше суток. */
  stuck: number;
  /** Срок перезвона прошёл, а заказ ещё в работе. */
  overdue_callback: number;
  companies: number;
  customers: number;
  revenue: Decimalish;
  /** `null` — выполненных заказов нет, среднее считать не из чего. */
  avg_check: Decimalish | null;
  /** Доля отмен от завершённых. `null` — ничего ещё не завершилось. */
  cancel_rate: number | null;
};

export type AdminOrdersPeriod = {
  days: number;
  orders: number;
  revenue: Decimalish;
  completed: number;
  cancelled: number;
  companies: number;
  customers: number;
  avg_check: Decimalish | null;
  /**
   * Сколько заказов было в предыдущем таком же окне.
   *
   * Сам процент роста сервер не считает и не присылает: порог, ниже которого
   * изменение не показывают процентом, в проекте один и живёт в
   * `components/analytics/delta.ts`. Экран берёт его оттуда же, что и
   * аналитика.
   */
  orders_prev: number;
};

export type AdminOrdersDay = {
  day: string;
  orders: number;
  amount: Decimalish;
};

export type AdminOrdersTopCompany = {
  id: number;
  name: string;
  orders: number;
  amount: Decimalish;
  active: number;
  completed: number;
  cancelled: number;
};

export type AdminOrdersStats = {
  totals: AdminOrdersTotals;
  period: AdminOrdersPeriod;
  by_status: Partial<Record<OrderStatus, number>>;
  by_type: Partial<Record<OrderType, number>>;
  daily: AdminOrdersDay[];
  top_companies: AdminOrdersTopCompany[];
  generated_at: string;
};

/** Отбор ленты. Пустое поле в запрос не кладётся вовсе. */
export type AdminOrdersQuery = {
  q?: string | null;
  status?: OrderStatus | null;
  type?: OrderType | null;
  company_id?: number | null;
  active?: boolean | null;
  has_callback?: boolean | null;
  overdue_callback?: boolean | null;
  stuck?: boolean | null;
  date_from?: string | null;
  date_to?: string | null;
  include_test?: boolean;
  sort?: AdminOrdersSort;
  page?: number;
  page_size?: number;
};

/** Сколько строк в странице. Админ листает глазами, а не пролистывает. */
export const PAGE_SIZE = 30;

function params(query: AdminOrdersQuery): URLSearchParams {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === null || value === undefined || value === "") continue;
    search.set(key, String(value));
  }
  return search;
}

async function unwrap<T>(res: Response | null, fallback: string): Promise<T> {
  if (!res) throw new OrderApiError("Сервер недоступен.");
  if (!res.ok) {
    const data = (await res.json().catch(() => null)) as { detail?: unknown } | null;
    const raw = data?.detail;
    throw new OrderApiError(typeof raw === "string" && raw ? raw : fallback, res.status);
  }
  return (await res.json()) as T;
}

export async function fetchAdminOrders(
  query: AdminOrdersQuery,
  signal?: AbortSignal,
): Promise<AdminOrdersPage> {
  const search = params({ page_size: PAGE_SIZE, ...query });
  return unwrap<AdminOrdersPage>(
    await apiFetch(`/api/admin/orders?${search}`, { signal }),
    "Не удалось загрузить заказы.",
  );
}

export async function fetchAdminOrdersStats(
  { days, include_test }: { days: number; include_test: boolean },
  signal?: AbortSignal,
): Promise<AdminOrdersStats> {
  const search = params({ days, include_test } as unknown as AdminOrdersQuery);
  return unwrap<AdminOrdersStats>(
    await apiFetch(`/api/admin/orders/stats?${search}`, { signal }),
    "Не удалось загрузить сводку.",
  );
}

export async function fetchAdminOrdersCompanies(
  { q, include_test }: { q: string; include_test: boolean },
  signal?: AbortSignal,
): Promise<AdminOrdersCompanyRow[]> {
  const search = new URLSearchParams({ limit: "50" });
  if (q.trim()) search.set("q", q.trim());
  if (include_test) search.set("include_test", "true");
  const page = await unwrap<{ items: AdminOrdersCompanyRow[]; total: number }>(
    await apiFetch(`/api/admin/orders/companies?${search}`, { signal }),
    "Не удалось загрузить список компаний.",
  );
  return page.items ?? [];
}

/**
 * Карточка заказа. Формат тот же, что у кабинета: `OrderDetail` из
 * `lib/orders.ts`, второй его формы нет.
 */
export async function fetchAdminOrder(id: number, signal?: AbortSignal): Promise<OrderDetail> {
  return unwrap<OrderDetail>(
    await apiFetch(`/api/admin/orders/${id}`, { signal }),
    "Не удалось загрузить заказ.",
  );
}
