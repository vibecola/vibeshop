/**
 * Раздел «Платежи» админки: доступ, лента операций, карточка, проверки.
 *
 * Источник — `app/routers/admin_payments.py`, `app/models/admin_payments.py` и
 * `app/services/admin_payments.py` в api-server. Типы здесь держатся в
 * синхроне с моделями руками: поле, помеченное там `| None`, обязано остаться
 * `| null` тут, иначе отсутствующее значение молча превратится в ноль — а в
 * разделе про деньги ноль это утверждение.
 *
 * ДОСТУП ДВУХСТУПЕНЧАТЫЙ. Мало admin-куки: у каждого запроса раздела есть
 * второй ключ — токен, который выдаётся в обмен на пин-код и живёт в Redis
 * 30 минут (`app/utils/payments_admin_auth.py`). Токен хранится в
 * `sessionStorage` вкладки и уходит заголовком `X-Payments-Token`. 403 значит
 * «доступ протух»: показываем экран пин-кода и НЕ выкидываем админа из
 * панели — его собственная сессия жива.
 *
 * СУММЫ. Сервер отдаёт целые копейки и намеренно ничего не округляет
 * (заголовок `app/models/admin_payments.py`). Округлять их здесь нельзя:
 * раздел существует ради сверки с кабинетом эквайринга, а там сумма стоит с
 * копейками. Поэтому суммы печатает `moneyExact` из `lib/format.ts`, а не
 * общий `money`: тот печатает `maximumFractionDigits: 0`, и 120,50 ₽
 * превратились бы в «121 ₽» ровно в том месте, из-за которого спор и начался.
 */

import { authedFetch, errorFrom, extractRateLimitMsg } from "./auth-client";
import { DASH } from "./format";

const BASE = "/api/admin/payments";
const TOKEN_KEY = "payments_admin_token";

/** Размер страницы ленты. Тот же, что по умолчанию у `page_size` на сервере. */
export const PAGE_SIZE = 20;

/** Границы порога «зависших» — из `Query(24, ge=1, le=168)` у `/problems`. */
export const HUNG_MIN_HOURS = 1;
export const HUNG_MAX_HOURS = 168;
export const HUNG_STEP_HOURS = 6;
export const HUNG_DEFAULT_HOURS = 24;

// --- Типы ответов -----------------------------------------------------------

export type OperationKind = "payment" | "transaction";
export type OperationStatus = "pending" | "succeeded" | "failed" | "expired";
export type Direction = "credit" | "debit";

export type AdminAccountInfo = {
  id: number;
  /** Есть у локальной регистрации. */
  email: string | null;
  /** Есть у входов через сторонние сервисы (VK, Яндекс). Пустыми бывают оба. */
  full_name: string | null;
  provider: string | null;
  balance: number;
  reserved_balance: number;
  deleted: boolean;
};

export type AdminOperationItem = {
  kind: OperationKind;
  id: number;
  direction: Direction;
  /** Всегда положительная: знак несёт `direction`. */
  amount: number;
  status: OperationStatus;
  /** Исходный статус таблицы: `reversed` тут отличается от обычного отказа. */
  raw_status: string;
  created_at: string;
  updated_at: string;
  provider: string | null;
  provider_payment_id: string | null;
  /** OrderId последней попытки регистрации. У транзакций пусто. */
  order_number: string | null;
  /** Все OrderId, под которыми платёж мог уйти в банк, от первого к последнему. */
  order_numbers: string[];
  register_attempt: number | null;
  error_message: string | null;
  transaction_id: number | null;
  description: string | null;
  /** `null` — аккаунт удалён, а запись операции осталась. */
  account: AdminAccountInfo | null;
};

export type AdminOperationsResponse = {
  items: AdminOperationItem[];
  total: number;
  page: number;
  page_size: number;
};

export type AdminLinkedTransaction = {
  id: number;
  amount: number;
  type: string;
  status: string;
  description: string | null;
  created_at: string;
};

export type AdminGenerationJob = {
  id: number;
  status: string;
  mode: string | null;
  generation_type: string | null;
  provider: string | null;
  provider_status: string | null;
  provider_request_id: string | null;
  cost_amount: number | null;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  /** Короткая выжимка из `error_message`. */
  error_reason: string | null;
  /** Полный ответ провайдера: repr словаря вместе с промптом на несколько экранов. */
  error_message: string | null;
};

export type AdminManualAdjustment = {
  admin_user_id: number | null;
  reason: string | null;
  previous_balance: number | null;
  target_balance: number | null;
};

export type AdminOperationDetail = AdminOperationItem & {
  purpose: string | null;
  idempotency_key: string | null;
  last_polled_at: string | null;
  transaction: AdminLinkedTransaction | null;
  generation: AdminGenerationJob | null;
  manual_adjustment: AdminManualAdjustment | null;
  /** Сумма проведённых транзакций аккаунта: расходится с балансом — значит книга и баланс разъехались. */
  ledger_total: number;
};

export type ProblemRow = {
  kind: OperationKind | null;
  id: number | null;
  order_number: string | null;
  account_id: number | null;
  title: string;
  subtitle: string;
  metric: string;
  tone: "danger" | "warning";
};

export type ProblemCheck = {
  key: string;
  title: string;
  description: string;
  count: number;
  rows: ProblemRow[];
  /** Сколько строк не поместилось: проверка может найти тысячи. */
  more: number;
};

export type ProblemGroup = {
  key: string;
  title: string;
  checks: ProblemCheck[];
  count: number;
};

export type ProblemsResponse = {
  groups: ProblemGroup[];
  total: number;
  hung_threshold_hours: number;
};

export type BalanceSyncResponse = {
  account_id: number;
  previous_balance: number;
  new_balance: number;
  ledger_total: number;
  /** `false` — расхождения уже не было. Это нормальный исход, а не отказ. */
  changed: boolean;
};

export type PollOutcome =
  | "credited"
  | "already_done"
  | "still_pending"
  | "declined"
  | "expired"
  | "not_found"
  | "gateway_error"
  | "amount_mismatch"
  | "nothing_to_ask"
  | "no_bank_response";

export type PollResponse = {
  outcome: PollOutcome;
  status: OperationStatus;
  error: string | null;
  /** Сколько банк реально провёл. `null` — не спрашивали или не ответил. */
  paid_amount: number | null;
  order_numbers: string[];
};

export type PaymentsSession = {
  unlocked: boolean;
  expires_in: number;
  /** Сколько цифр ждёт форма. Настройка сервера, а не число на экране. */
  code_length: number;
};

// --- Токен раздела ----------------------------------------------------------

/**
 * Токен живёт в `sessionStorage`, то есть во вкладке.
 *
 * Не в `localStorage`: доступ к чужим деньгам не должен переживать закрытие
 * вкладки. В приватном режиме доступ может быть закрыт вовсе — тогда токен
 * живёт до перезагрузки в памяти модуля, и это лучше, чем отказ открыть раздел.
 */
let memoryToken = "";

export function getToken(): string {
  try {
    return sessionStorage.getItem(TOKEN_KEY) || memoryToken;
  } catch {
    return memoryToken;
  }
}

export function setToken(token: string): void {
  memoryToken = token;
  try {
    if (token) sessionStorage.setItem(TOKEN_KEY, token);
    else sessionStorage.removeItem(TOKEN_KEY);
  } catch {
    /* приватный режим: доступ проживёт до перезагрузки */
  }
}

/**
 * Доступ к разделу протух.
 *
 * Отдельный класс, а не текст ошибки: это единственный отказ, на который экран
 * обязан ответить не сообщением, а сменой состояния — вернуться к пин-коду.
 */
export class PaymentsLocked extends Error {
  constructor(message = "Доступ к разделу истёк. Введите пин-код заново.") {
    super(message);
    this.name = "PaymentsLocked";
  }
}

type Init = { method?: "GET" | "POST"; json?: unknown };

/**
 * Запрос раздела: обычный клиент кабинета плюс токен заголовком.
 *
 * Через `authedFetch`, а не сырым `fetch`: свой `fetch` мимо клиента не умеет
 * обновлять access-токен и не знает про общий Web Lock, а на этом экране
 * вкладку держат открытой часами.
 */
async function payFetch(path: string, init: Init = {}): Promise<Response | null> {
  return authedFetch(`${BASE}${path}`, {
    method: init.method ?? "GET",
    headers: { "X-Payments-Token": getToken() },
    ...(init.json === undefined ? {} : { json: init.json }),
  });
}

/**
 * Разбор ответа раздела. 403 — протухший доступ, всё остальное — обычная ошибка.
 *
 * 429 разбирается отдельно: у опроса банка и синхронизации баланса стоят лимиты
 * (`30/minute` и `20/minute`), а slowapi отвечает не `detail`, а `text` — общий
 * разбор ошибки прочитал бы там пусто и сказал бы «не удалось», умолчав, что
 * надо просто подождать.
 */
async function payJson<T>(path: string, init: Init, fallback: string): Promise<T> {
  const response = await payFetch(path, init);
  if (!response) throw new Error("Нет связи с сервером. Проверьте соединение.");
  if (response.status === 403) throw new PaymentsLocked();
  if (response.status === 429) throw new Error(await extractRateLimitMsg(response));
  if (!response.ok) throw new Error(await errorFrom(response, fallback));
  return (await response.json()) as T;
}

// --- Доступ -----------------------------------------------------------------

/**
 * Жив ли доступ. Отвечает 200 и в закрытом состоянии: «доступа нет» здесь не
 * ошибка, а нормальный ответ, по которому рисуется экран пин-кода.
 */
export async function fetchSession(): Promise<PaymentsSession> {
  const response = await payFetch("/session");
  if (!response || !response.ok) {
    throw new Error(await errorFrom(response, "Не удалось проверить доступ к разделу."));
  }
  const data = (await response.json().catch(() => null)) as Partial<PaymentsSession> | null;
  return {
    unlocked: Boolean(data?.unlocked),
    expires_in: Number(data?.expires_in ?? 0),
    code_length: Number(data?.code_length ?? 6),
  };
}

export async function unlock(code: string): Promise<{ token: string; expires_in: number }> {
  // Без токена раздела: он этим запросом и выдаётся.
  const response = await authedFetch(`${BASE}/unlock`, { method: "POST", json: { code } });
  if (!response) throw new Error("Нет связи с сервером. Проверьте соединение.");
  // Пин короткий, поэтому перебор режется лимитом `10/minute` по IP. Ответ у
  // slowapi свой, и без отдельного разбора человек увидел бы «неверный пин»
  // там, где пин он ещё не вводил.
  if (response.status === 429) throw new Error(await extractRateLimitMsg(response));
  if (!response.ok) throw new Error(await errorFrom(response, "Не удалось открыть раздел."));
  const data = (await response.json()) as { token: string; expires_in: number };
  return data;
}

/** Закрыть раздел досрочно. Отказ здесь ничего не меняет: токен всё равно стирается. */
export async function lock(): Promise<void> {
  await payFetch("/lock", { method: "POST" });
}

// --- Лента ------------------------------------------------------------------

export type OperationsFilters = {
  search: string;
  direction: "" | Direction;
  status: "" | OperationStatus;
  errorsOnly: boolean;
  /** `YYYY-MM-DD` из полей даты. */
  dateFrom: string;
  dateTo: string;
  page: number;
};

export const EMPTY_FILTERS: OperationsFilters = {
  search: "",
  direction: "",
  status: "",
  errorsOnly: false,
  dateFrom: "",
  dateTo: "",
  page: 1,
};

/**
 * Разбирает «TXN-754», «ACC 1», «topup-dev-7», «txn754» в точные параметры.
 *
 * Таких полей в БД нет: номер на экране собирается из id и таблицы, поэтому
 * префикс превращается в фильтр, а наружу уходит голое число. Разделитель
 * необязателен и может быть пробелом: номер копируют по-разному, а промах
 * читается как «ничего не найдено».
 *
 * Хвост `topup-7-2` — номер попытки регистрации (NEC-437). К нумерации
 * платежей он отношения не имеет и отбрасывается: строка платежа всё та же.
 */
export function parseSearchLabel(raw: string): Record<string, string> | null {
  const q = raw.trim();
  if (!q) return null;

  const acc = q.match(/^acc[\s-]*(\d+)$/i);
  if (acc) return { account_id: acc[1] };

  const txn = q.match(/^txn[\s-]*(\d+)$/i);
  if (txn) return { kind: "transaction", op_id: txn[1] };

  const topup = q.match(/^topup[\s-]*(?:[a-z]+[\s-]*)?(\d+)(?:[\s-]+\d+)?$/i);
  if (topup) return { kind: "payment", op_id: topup[1] };

  const bare = q.match(/^(topup|txn)$/i);
  if (bare) return { kind: bare[1].toLowerCase() === "topup" ? "payment" : "transaction" };

  return null;
}

export function buildQuery(filters: OperationsFilters): string {
  const params = new URLSearchParams();
  params.set("page", String(filters.page));
  params.set("page_size", String(PAGE_SIZE));

  const label = parseSearchLabel(filters.search);
  if (label) {
    for (const [key, value] of Object.entries(label)) params.set(key, value);
  } else if (filters.search.trim()) {
    params.set("search", filters.search.trim());
  }
  if (filters.status) params.set("status", filters.status);
  if (filters.direction) params.set("direction", filters.direction);
  if (filters.errorsOnly) params.set("errors_only", "true");
  // Границы суток целиком: иначе «с 1 по 1 число» не находит ничего.
  if (filters.dateFrom) params.set("date_from", `${filters.dateFrom}T00:00:00`);
  if (filters.dateTo) params.set("date_to", `${filters.dateTo}T23:59:59`);
  return params.toString();
}

export async function fetchOperations(
  filters: OperationsFilters,
): Promise<AdminOperationsResponse> {
  return payJson<AdminOperationsResponse>(
    `/operations?${buildQuery(filters)}`,
    {},
    "Не удалось загрузить операции.",
  );
}

export async function fetchOperation(
  kind: OperationKind,
  id: number,
): Promise<AdminOperationDetail> {
  return payJson<AdminOperationDetail>(
    `/operations/${kind}/${id}`,
    {},
    "Не удалось загрузить карточку операции.",
  );
}

export async function pollPayment(id: number): Promise<PollResponse> {
  return payJson<PollResponse>(
    `/operations/payment/${id}/poll`,
    { method: "POST" },
    "Не удалось опросить банк.",
  );
}

export async function syncBalance(accountId: number): Promise<BalanceSyncResponse> {
  return payJson<BalanceSyncResponse>(
    `/accounts/${accountId}/sync-balance`,
    { method: "POST" },
    "Не удалось синхронизировать баланс.",
  );
}

export async function fetchProblems(thresholdHours: number): Promise<ProblemsResponse> {
  return payJson<ProblemsResponse>(
    `/problems?hung_threshold_hours=${thresholdHours}`,
    {},
    "Не удалось выполнить проверки.",
  );
}

// --- Форматирование и подписи ------------------------------------------------

/** «5 мин назад». Нужна рядом с точным временем: залежавшееся видно глазами. */
export function relativeTime(iso: string | null | undefined): string {
  if (!iso) return "";
  const diff = Date.now() - new Date(iso).getTime();
  if (Number.isNaN(diff) || diff < 0) return "";
  const minutes = Math.round(diff / 60000);
  if (minutes < 60) return `${Math.max(1, minutes)} мин назад`;
  const hours = Math.round(diff / 3600000);
  if (hours < 24) return `${hours} ч назад`;
  return `${Math.round(diff / 86400000)} дн назад`;
}

const STATUS_META: Record<OperationStatus, { label: string; chip: string }> = {
  pending: { label: "В ожидании", chip: "bg-blue-50 text-blue-700" },
  succeeded: { label: "Оплачен", chip: "bg-emerald-50 text-emerald-700" },
  failed: { label: "Отказ", chip: "bg-red-50 text-red-700" },
  expired: { label: "Истёк", chip: "bg-gray-100 text-gray-500" },
};

/**
 * У списания те же статусы, но другие слова: успешное списание никто не
 * «оплачивал», оно проведено по балансу, а неуспешное отклонил не банк, а мы
 * сами — не хватило денег.
 */
const DEBIT_LABELS: Record<OperationStatus, string> = {
  pending: "В обработке",
  succeeded: "Проведено",
  failed: "Ошибка",
  expired: "Истёк",
};

/** `raw_status` точнее «отказа»: возврат по книге это не отклонение банком. */
export function statusLabel(op: Pick<AdminOperationItem, "raw_status" | "direction" | "status">): string {
  if (op.raw_status === "reversed") return "Возврат";
  if (op.direction === "debit") return DEBIT_LABELS[op.status] ?? DEBIT_LABELS.pending;
  return (STATUS_META[op.status] ?? STATUS_META.pending).label;
}

export function statusChip(op: Pick<AdminOperationItem, "status">): string {
  return (STATUS_META[op.status] ?? STATUS_META.pending).chip;
}

export const PROVIDER_LABELS: Record<string, string> = {
  tbank: "Т-Банк",
  alfabank: "Альфа-Банк",
};

export const JOB_STATUS_LABELS: Record<string, string> = {
  pending: "в очереди",
  processing: "считается",
  completed: "готова",
  failed: "не удалась",
};

/**
 * Номер операции на экране.
 *
 * Нумерация у двух таблиц независимая, и в ленте они идут вперемешку: без
 * префикса #7 не отличить платёж от транзакции. У платежа берём его настоящий
 * номер заказа в банке (topup-7, вне прода topup-dev-7) — по нему платёж и
 * ищут в кабинете эквайринга.
 */
export function opLabel(op: { kind: OperationKind | null; id: number | null; order_number?: string | null }): string {
  if (op.kind === "payment") return op.order_number || `topup-${op.id}`;
  return `TXN-${op.id}`;
}

/** Все номера заказа, под которыми платёж мог уйти в банк. Список считает сервер. */
export function orderNumbers(op: Pick<AdminOperationItem, "order_numbers" | "order_number">): string[] {
  if (Array.isArray(op.order_numbers) && op.order_numbers.length) return op.order_numbers;
  return op.order_number ? [op.order_number] : [];
}

/**
 * Кого показывать в строке. ФИО есть у входов через сторонние сервисы, email —
 * у локальной регистрации, и пустым бывает то и другое.
 */
export function accountName(account: AdminAccountInfo | null): string {
  if (!account) return "Аккаунт удалён";
  return account.full_name || account.email || `Аккаунт ACC-${account.id}`;
}

export type PollMeta = {
  tone: "success" | "neutral" | "info" | "warning" | "danger";
  icon: string;
  label: string;
  description: string;
};

export const POLL_OUTCOMES: Record<PollOutcome, PollMeta> = {
  credited: {
    tone: "success",
    icon: "check_circle",
    label: "Банк: оплачено",
    description: "Банк подтвердил оплату. Статус синхронизирован, баланс зачислен.",
  },
  already_done: {
    tone: "neutral",
    icon: "done_all",
    label: "Совпадает с банком",
    description: "Статус уже финальный. Опрашивать нечего.",
  },
  still_pending: {
    tone: "info",
    icon: "hourglass_top",
    label: "Банк: ещё в ожидании",
    description: "Оплата пока не завершена: клиент ещё не заплатил либо форма открыта.",
  },
  declined: {
    tone: "warning",
    icon: "do_not_disturb_on",
    label: "Банк отклонил",
    description: "Оплата не прошла. Платёж закрыт как отказ.",
  },
  expired: {
    tone: "neutral",
    icon: "schedule",
    label: "Срок формы вышел",
    description: "Форма оплаты протухла. Платёж закрыт как истёкший.",
  },
  not_found: {
    tone: "warning",
    icon: "search_off",
    label: "Банк не знает платёж",
    description: "Заказ по нашему номеру не найден. Сам опрос не сойдётся, нужен ручной разбор.",
  },
  gateway_error: {
    tone: "danger",
    icon: "cloud_off",
    label: "Банк не ответил",
    description: "Прочитать статус не удалось. Часто это поломка на нашей стороне.",
  },
  amount_mismatch: {
    tone: "danger",
    icon: "price_change",
    label: "Сумма у банка другая",
    description: "Банк провёл не ту сумму. Зачислять нельзя, только ручной разбор.",
  },
  nothing_to_ask: {
    tone: "danger",
    icon: "help_center",
    label: "Платежа нет в банке",
    description: "Заказ в банк не отправляли. Платёж брошен на полпути, читать нечего.",
  },
  no_bank_response: {
    tone: "danger",
    icon: "sync_problem",
    label: "Банк не ответил на регистрацию",
    description:
      "Заказ отправляли, ответа не было. Он мог создаться у банка: найдите его в кабинете эквайринга по номеру заказа.",
  },
};

export const TONE_CLASSES: Record<PollMeta["tone"], string> = {
  success: "bg-emerald-50 border-emerald-200 text-emerald-700",
  neutral: "bg-gray-50 border-gray-200 text-gray-600",
  info: "bg-blue-50 border-blue-200 text-blue-700",
  warning: "bg-amber-50 border-amber-200 text-amber-700",
  danger: "bg-red-50 border-red-200 text-red-700",
};

/** «29:57» на плашке доступа. Секунды нужны: последняя минута видна. */
export function countdownLabel(msLeft: number): string {
  const left = Math.max(0, msLeft);
  const mm = String(Math.floor(left / 60000)).padStart(2, "0");
  const ss = String(Math.floor((left % 60000) / 1000)).padStart(2, "0");
  return `${mm}:${ss}`;
}
