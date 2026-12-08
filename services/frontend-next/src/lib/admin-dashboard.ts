/**
 * Дашборд админки — порт admin_static/js/admin-dashboard.js.
 *
 * Два независимых запроса, и это не случайность: регистрации не зависят от
 * выбранного периода, а воронка зависит. Оригинал загружал их так же, но
 * сваливал в один `loadAll` при первом заходе, из-за чего смена дат
 * перезапрашивала и то, что от дат не зависит.
 */

import { fetchFeedback } from "./app-feedback";
import { fetchAdminOrdersStats } from "./admin-orders";
import { EMPTY_QUERY as MODERATION_QUERY, searchModerationVideos } from "./admin-video-moderation";
import { apiFetch } from "./auth-client";
import { fetchUnread } from "./support";

/** `GET /api/admin/stats/registrations` — `AdminRegistrationStatsResponse`. */
export type RegistrationStats = {
  /** Оба поля в api-server объявлены `int` без `| None`. */
  today: number;
  week: number;
};

export type RegistrationsResponse = {
  specialists: RegistrationStats;
  companies: RegistrationStats;
};

/**
 * Шаг воронки — `OnboardingStepStats` в api-server/app/models/onboarding.py.
 *
 * Все четыре счётчика там `int`, поэтому `null` в ответе означать нечего:
 * `null` на этом экране появляется только когда запрос не дошёл, и это
 * состояние страницы целиком, а не отдельного числа.
 */
export type FunnelStep = {
  step: number;
  started: number;
  completed: number;
  skipped: number;
  abandoned: number;
};

export type FunnelResponse = {
  role: string;
  steps: FunnelStep[];
};

export type FunnelRole = "company" | "specialist";

/**
 * Подписи шагов.
 *
 * Сервер отдаёт только номер: `OnboardingEventCreate.step` — это `int` от 1 до
 * 6, названий у него нет нигде. Список поэтому живёт здесь и обязан совпадать с
 * порядком шагов в мастерах — `src/lib/company-setup.ts` и
 * `src/lib/expert-setup.ts`. Номер, для которого подписи нет, печатается
 * номером: выдумывать название шагу, которого мы не знаем, хуже, чем признать
 * это.
 */
export const STEP_NAMES: Record<FunnelRole, string[]> = {
  company: ["Название", "Логотип", "О компании", "Локация", "Время работы"],
  specialist: ["Имя", "Фото", "Профессия", "Локация", "Контакты", "О себе"],
};

export function stepName(role: FunnelRole, index: number, step: number): string {
  return STEP_NAMES[role][index] ?? `Шаг ${step}`;
}

/** Период воронки. Пустая строка — «с начала» или «по сегодня». */
export type Period = { from: string; to: string };

export const EMPTY_PERIOD: Period = { from: "", to: "" };

/**
 * Регистрации. `null` — не дошли до сервера, и это единственная причина.
 */
export async function fetchRegistrations(): Promise<RegistrationsResponse | null> {
  const res = await apiFetch("/api/admin/stats/registrations");
  if (!res || !res.ok) return null;
  return (await res.json().catch(() => null)) as RegistrationsResponse | null;
}

/**
 * Расход дневного лимита DaData — `DadataUsageResponse` api-server.
 *
 * `used`, `left` и `date` — `null`, когда расход спросить не удалось, и тогда
 * причину несёт `reason`. Ноль рисовать на этом месте нельзя: «адресов сегодня
 * не спрашивали» и «мы не знаем, сколько спрашивали» — разные вещи, и вторая не
 * повод успокоиться.
 *
 * `warn_at` приезжает с сервера, а не считается здесь: порог принадлежит
 * настройке api-server (`DADATA_QUOTA_WARN_RATIO`), и своё число в вёрстке было
 * бы его второй записью.
 */
export type DadataUsage = {
  date: string | null;
  used: number | null;
  left: number | null;
  limit: number;
  warn_at: number;
  services: Record<string, number>;
  reason: string | null;
};

/** `null` — до сервера не дошли; у самого расхода «не знаю» выражено `used: null`. */
export async function fetchDadataUsage(): Promise<DadataUsage | null> {
  const res = await apiFetch("/api/admin/stats/dadata");
  if (!res || !res.ok) return null;
  return (await res.json().catch(() => null)) as DadataUsage | null;
}

/**
 * Баланс платёжного аккаунта Yandex Cloud — `YandexCloudBalanceResponse`
 * api-server. На этом аккаунте лежат фото и видео.
 *
 * `balance` — `null`, когда баланс спросить не удалось, и тогда причину несёт
 * `reason`. Ноль на этом месте читался бы как «деньги кончились».
 *
 * `low` и `warn_below` приезжают с сервера: ниже того же порога api-server
 * шлёт push, и своё число в вёрстке было бы его второй записью.
 */
export type YandexCloudBalance = {
  balance: number | null;
  currency: string;
  warn_below: number;
  low: boolean;
  account_name: string | null;
  active: boolean | null;
  reason: string | null;
};

/** `null` — до сервера не дошли; у самого баланса «не знаю» выражено `balance: null`. */
export async function fetchYandexCloudBalance(): Promise<YandexCloudBalance | null> {
  const res = await apiFetch("/api/admin/stats/yandex-cloud");
  if (!res || !res.ok) return null;
  return (await res.json().catch(() => null)) as YandexCloudBalance | null;
}

export async function fetchFunnel(
  role: FunnelRole,
  period: Period,
): Promise<FunnelResponse | null> {
  const params = new URLSearchParams({ role });
  if (period.from) params.set("date_from", period.from);
  if (period.to) params.set("date_to", period.to);

  const res = await apiFetch(`/api/admin/onboarding/funnel?${params}`);
  if (!res || !res.ok) return null;
  return (await res.json().catch(() => null)) as FunnelResponse | null;
}

/**
 * Доля от базы или `null`, когда базы нет.
 *
 * Оригинал писал в этом месте `0%`: `step.started ? ... : 0`. Ноль процентов
 * означает «дошли нисколько из скольких-то», а пустой шаг означает «делить не
 * на что» — на воронке онбординга это разница между «шаг убивает людей» и «до
 * шага никто не добрался». Правило то же, что у аналитики: `null` это не ноль.
 */
export function share(value: number, base: number): number | null {
  if (!base) return null;
  return value / base;
}

/* -------------------------------------------------------------------------- */
/* Что требует внимания                                                       */
/* -------------------------------------------------------------------------- */

/**
 * Очереди, в которых кто-то ждёт админа. Каждое число — `null`, если его
 * ручка не ответила: нарисовать ноль на месте «не знаем» значило бы сказать,
 * что очередь пуста, и человек не пошёл бы туда весь день.
 *
 * Ручки те же, что у самих разделов: счётчик модерации — тот, что стоит на
 * вкладке «Ждут решения»; новые обращения и непрочитанные ответы — тот же
 * `unread-count`, что у бейджа в меню; обращения из приложения — `total`
 * списка со статусом `new`; заказы — сводка `/admin/orders/stats`, из которой
 * плитки внимания на экране заказов. Второй способ посчитать «сколько ждёт»
 * разошёлся бы с первым на первой же правке условия.
 *
 * Платежи сюда не входят: их раздел закрыт пин-кодом, и проблемы считаются
 * только под ним.
 */
export type Attention = {
  moderation: number | null;
  newTickets: number | null;
  unreadMessages: number | null;
  feedback: number | null;
  ordersNew: number | null;
  ordersStuck: number | null;
  ordersOverdue: number | null;
};

async function quiet<T>(promise: Promise<T>): Promise<T | null> {
  try {
    return await promise;
  } catch {
    return null;
  }
}

export async function fetchAttention(): Promise<Attention> {
  const [moderation, unread, feedback, orders] = await Promise.all([
    quiet(searchModerationVideos({ ...MODERATION_QUERY, page: 1 }, { withPending: true })),
    quiet(fetchUnread("/api/admin/support")),
    quiet(fetchFeedback({ status: "new", limit: 1 })),
    quiet(fetchAdminOrdersStats({ days: 7, include_test: false })),
  ]);
  return {
    moderation: moderation?.pending ?? null,
    newTickets: unread?.new_tickets ?? null,
    unreadMessages: unread?.unread_messages ?? null,
    feedback: feedback ? feedback.total : null,
    ordersNew: orders?.totals.new ?? null,
    ordersStuck: orders?.totals.stuck ?? null,
    ordersOverdue: orders?.totals.overdue_callback ?? null,
  };
}
