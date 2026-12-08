/**
 * Отбор ленты заказов живёт в адресе.
 *
 * Причина та же, что у журнала действий: отфильтрованный экран пересылают.
 * «Вот эти семь заказов висят у одной компании вторые сутки» — это ссылка, а
 * не описание словами, какие галочки поставить. Плюс F5 не сбрасывает разбор
 * на середине, а «назад» в браузере возвращает предыдущий отбор.
 *
 * Здесь одно место, где адрес превращается в отбор и обратно.
 */

import type { AdminOrdersQuery, AdminOrdersSort } from "@/lib/admin-orders";
import type { OrderStatus, OrderType } from "@/lib/orders";

export type FilterValue = string | number | boolean | null;

export type ScreenState = {
  q: string;
  status: OrderStatus | null;
  type: OrderType | null;
  companyId: number | null;
  /** `true` — только незавершённые, `false` — только завершённые, `null` — все. */
  active: boolean | null;
  overdueCallback: boolean;
  /** Не принят и не обзвонен дольше суток — отбор плитки «Висят больше суток». */
  stuck: boolean;
  dateFrom: string | null;
  dateTo: string | null;
  includeTest: boolean;
  sort: AdminOrdersSort;
  page: number;
  /** Окно сводки в днях. Ленту не фильтрует: это две разные вещи на одном экране. */
  days: number;
  /** Открытая карточка. В адресе — чтобы F5 не закрывал её и чтобы её можно было переслать. */
  openOrder: number | null;
};

const SORTS: AdminOrdersSort[] = ["updated", "created", "oldest", "amount"];

const STATUSES: OrderStatus[] = [
  "new",
  "awaiting_call",
  "callback_scheduled",
  "confirmed",
  "preparing",
  "ready_for_pickup",
  "in_delivery",
  "completed",
  "cancelled",
];

/**
 * Окна сводки. Живут здесь, а не рядом с запросами: адрес — единственное место,
 * где окно хранится, и список допустимых значений обязан лежать там же, где его
 * разбор. Сервер принял бы любое число до 180, но переключателя с таким
 * делением на экране нет, и подпись «за 5 дней» рядом с ним соврала бы.
 */
export const PERIODS = [
  { value: 7, label: "7 дней" },
  { value: 30, label: "30 дней" },
  { value: 90, label: "90 дней" },
] as const;

export const DEFAULT_PERIOD = 30;

const PERIOD_VALUES: number[] = PERIODS.map((period) => period.value);

function positiveInt(raw: string | null): number | null {
  if (!raw) return null;
  const value = Number(raw);
  return Number.isInteger(value) && value > 0 ? value : null;
}

/** «2026-09-01» и ничего другого: границу вводят календарём. */
function isoDate(raw: string | null): string | null {
  return raw && /^\d{4}-\d{2}-\d{2}$/.test(raw) ? raw : null;
}

export function readState(query: string): ScreenState {
  const params = new URLSearchParams(query);
  const status = params.get("status");
  const type = params.get("type");
  const sort = params.get("sort");
  const active = params.get("active");
  const days = positiveInt(params.get("days"));

  return {
    q: params.get("q") ?? "",
    status: STATUSES.includes(status as OrderStatus) ? (status as OrderStatus) : null,
    type: type === "delivery" || type === "pickup" ? type : null,
    companyId: positiveInt(params.get("company")),
    active: active === "1" ? true : active === "0" ? false : null,
    overdueCallback: params.get("overdue") === "1",
    stuck: params.get("stuck") === "1",
    dateFrom: isoDate(params.get("from")),
    dateTo: isoDate(params.get("to")),
    includeTest: params.get("test") === "1",
    sort: SORTS.includes(sort as AdminOrdersSort) ? (sort as AdminOrdersSort) : "updated",
    page: positiveInt(params.get("page")) ?? 1,
    days: days && PERIOD_VALUES.includes(days) ? days : DEFAULT_PERIOD,
    openOrder: positiveInt(params.get("order")),
  };
}

/** Отбор для ручки: пустое в запрос не кладётся вовсе. */
export function requestQuery(state: ScreenState): AdminOrdersQuery {
  return {
    q: state.q.trim() || null,
    status: state.status,
    type: state.type,
    company_id: state.companyId,
    active: state.active,
    overdue_callback: state.overdueCallback || null,
    stuck: state.stuck || null,
    date_from: state.dateFrom,
    date_to: state.dateTo,
    include_test: state.includeTest,
    sort: state.sort,
    page: state.page,
  };
}

/**
 * Новый адрес: поставить или снять значения, сохранив остальные.
 *
 * Принимает набор, а не одну пару, по той же причине, что и в журнале: два
 * вызова подряд собрали бы адрес из одного снимка, и второй затёр бы первый.
 *
 * Любая правка отбора возвращает на первую страницу. Иначе «показать отменённые»
 * со седьмой страницы открывало бы седьмую страницу списка из трёх строк, то
 * есть пустоту, и это читалось бы как «ничего не нашлось».
 */
export function patchQuery(query: string, patch: Record<string, FilterValue>): string {
  const params = new URLSearchParams(query);
  for (const [key, value] of Object.entries(patch)) {
    if (value === null || value === "" || value === false) params.delete(key);
    else params.set(key, value === true ? "1" : String(value));
  }
  const touchedListOnly = Object.keys(patch).every((key) => key === "page" || key === "order" || key === "days");
  if (!touchedListOnly) params.delete("page");
  return params.toString();
}

/** Есть ли что сбрасывать. Окно сводки и открытая карточка отбором не считаются. */
export function hasFilters(state: ScreenState): boolean {
  return Boolean(
    state.q.trim() ||
      state.status ||
      state.type ||
      state.companyId ||
      state.active !== null ||
      state.overdueCallback ||
      state.stuck ||
      state.dateFrom ||
      state.dateTo ||
      state.includeTest ||
      state.sort !== "updated",
  );
}

/** Ключи отбора — что снимает «Сбросить». Окно сводки и карточка остаются. */
export const FILTER_KEYS = [
  "q",
  "status",
  "type",
  "company",
  "active",
  "overdue",
  "stuck",
  "from",
  "to",
  "test",
  "sort",
  "page",
] as const;
