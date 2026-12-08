/**
 * Аудитория приложения — типы, запросы и подписи экрана `/admin/app-audience`.
 *
 * Источников два, и это видно прямо в этом файле:
 *
 *  * `GET /api/admin/analytics/online` — сколько устройств в приложении СЕЙЧАС.
 *    Читает сырую таблицу событий за окно в минуты (как живой поток), поэтому
 *    окно короткое и с потолком в час;
 *  * `GET /api/admin/analytics/online/history` — дни и часы из агрегата
 *    (`online_hourly`/`online_daily`, миграция 026 сервиса аналитики). Сюда
 *    можно спрашивать квартал.
 *
 * Обе ручки админские: у отчёта нет фильтра по владельцу, он про весь поток
 * сразу, включая чужие устройства.
 *
 * **Что число означает, и что нет.** «Онлайн» здесь — ПРИСУТСТВИЕ: устройство
 * за окно прислало событие аналитики или любой запрос к api-server с
 * заголовком X-Device-Id (пинг присутствия, миграция 028 сервиса аналитики и
 * services/app_activity.py в api-server). Человек, листающий экран без
 * карточек, виден по запросам ленты и профиля. Чего по-прежнему нет — экрана,
 * открытого без единого запроса: статичный экран ничего не шлёт. И это только
 * приложение: веб ни событий, ни X-Device-Id не шлёт вовсе. Оба факта написаны
 * на самом экране, рядом с числами.
 *
 * **Сессии и время в приложении** считает сервис аналитики из тех же минут:
 * сессия — ряд активных минут устройства с паузами короче получаса, её
 * длительность — от первой минуты до последней плюс одна. Экран показывает
 * число сессий, среднюю и медианную длительность, распределение по корзинам и
 * средний онлайн (человеко-минуты / минуты периода) — то, по чему видно
 * «сегодня в среднем 5, через месяц 50».
 *
 * **Окно по умолчанию 15 минут, а не одна-две.** Показы карточек, видео и
 * чтения статей клиент копит и шлёт пачкой, так что устройство видно с
 * опозданием. Более короткое окно показывало бы ноль при живом трафике.
 *
 * **Аккаунты — второй источник.** `GET /api/admin/analytics/accounts` читает
 * `customer.oauth_accounts` и `customer.sessions` в api-server: сколько людей
 * зарегистрировалось, через кого вошли, с каких платформ. Пол и возраст из
 * профилей провайдеров не хранятся и здесь не показываются. Устройства и
 * аккаунты сходиться не обязаны.
 *
 * **Пустое и ноль — разные вещи.** Всё, чего сервер мог не посчитать
 * (`peak_concurrent`, `peak_at`, `devices_7d`, `devices_28d`), объявлено
 * `| null` и рисуется прочерком: ноль значит «никого не было», прочерк — «не
 * считали». Правило то же, что на дашборде компаний.
 *
 * Клиентский модуль: `next/headers` сюда не импортируется.
 */

import { apiFetch } from "@/lib/auth-client";

export * from "@/lib/app-audience-math";

/** Потолки — копия тех, что стоят в api-server и в сервисе аналитики. */
export const MAX_WINDOW_SECONDS = 3600;
export const MIN_WINDOW_SECONDS = 60;

/** Окна переключателя «сейчас». */
export const WINDOW_CHOICES = [
  { seconds: 300, label: "5 минут" },
  { seconds: 900, label: "15 минут" },
  { seconds: 1800, label: "30 минут" },
] as const;

export const DEFAULT_WINDOW_SECONDS = 900;

/** Периоды графика по дням. */
export const PERIOD_CHOICES = [7, 30, 90] as const;

export type DimensionRow = {
  value: string;
  devices: number;
  events: number;
  /** Название города; ставит api-server, у аналитики справочника нет. */
  city_name?: string | null;
};

export type OnlineMinute = {
  minute: string;
  devices: number;
  events: number;
};

export type OnlineNow = {
  /** Время БАЗЫ: часы браузера расходятся с сервером, и лаг иначе не объяснить. */
  now: string;
  window_seconds: number;
  devices: number;
  /** Веб-кабинеты (mydb) — в потоке приложения почти всегда ноль. */
  users: number;
  /** Мобильные аккаунты: сколько из устройств ходили с токеном. */
  accounts: number;
  anonymous: number;
  events: number;
  /** Человеко-минуты за окно: сумма активных минут всех устройств. */
  active_minutes: number;
  /** Сколько из этих устройств сопоставимы с отчётом установок. Справочно. */
  matched_appmetrica: number;
  by_platform: DimensionRow[];
  by_city: DimensionRow[];
  by_version: DimensionRow[];
  minutes: OnlineMinute[];
};

export type OnlineDay = {
  day: string;
  devices: number;
  users: number;
  events: number;
  peak_concurrent: number | null;
  peak_at: string | null;
  devices_7d: number | null;
  devices_28d: number | null;
  /** Миграция 028: у суток до неё — null, «не считали». */
  accounts: number | null;
  active_minutes: number | null;
  sessions: number | null;
  session_seconds: number | null;
  session_median_seconds: number | null;
  computed_at: string;
};

export type OnlineHour = {
  hour: string;
  devices: number;
  users: number;
  events: number;
  peak_concurrent: number | null;
  peak_at: string | null;
  accounts: number | null;
  active_minutes: number | null;
};

export type SessionBucket = {
  /** Ключ из `SESSION_BUCKET_LABELS`. */
  bucket: string;
  sessions: number;
};

export type PeriodRow = {
  dimension: "platform" | "city" | "app_version" | string;
  value: string;
  /** Уникальных устройств за весь период; null если сырьё ушло по сроку хранения. */
  devices?: number | null;
  events: number;
  devices_per_day_avg: number;
  devices_per_day_max: number;
  city_name?: string | null;
};

export type OnlineHistory = {
  days: OnlineDay[];
  hours: OnlineHour[];
  by: PeriodRow[];
  /** Сессии периода по длительности, суммой по дням. Пусто — не считали. */
  session_buckets: SessionBucket[];
  /** NULL значит «за период не посчитано ничего» — экран говорит это словами. */
  updated_at: string | null;
};

export class AudienceRequestError extends Error {
  status?: number;

  constructor(message: string, status?: number) {
    super(message);
    this.name = "AudienceRequestError";
    this.status = status;
  }
}

/** Сервис аналитики лежит — экран рисует оболочку и кнопку «повторить». */
export function isServiceDown(error: unknown): boolean {
  const status = (error as AudienceRequestError)?.status;
  return status === undefined || status >= 500;
}

async function get<T>(url: string, fallbackMessage: string): Promise<T> {
  const response = await apiFetch(url);
  if (!response) {
    throw new AudienceRequestError("Не удалось связаться с сервером.");
  }
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    const detail = typeof body?.detail === "string" ? body.detail : "";
    throw new AudienceRequestError(detail || fallbackMessage, response.status);
  }
  const data = (await response.json().catch(() => null)) as T | null;
  if (!data) {
    throw new AudienceRequestError(fallbackMessage, response.status);
  }
  return data;
}

export async function fetchOnlineNow(windowSeconds: number, top = 10): Promise<OnlineNow> {
  const params = new URLSearchParams({
    window_seconds: String(Math.min(Math.max(windowSeconds, MIN_WINDOW_SECONDS), MAX_WINDOW_SECONDS)),
    top: String(top),
  });
  const data = await get<Partial<OnlineNow>>(
    `/api/admin/analytics/online?${params}`,
    "Не удалось прочитать, кто сейчас в приложении.",
  );
  return {
    now: String(data.now ?? ""),
    window_seconds: Number(data.window_seconds ?? windowSeconds),
    devices: Number(data.devices ?? 0),
    users: Number(data.users ?? 0),
    accounts: Number(data.accounts ?? 0),
    anonymous: Number(data.anonymous ?? 0),
    events: Number(data.events ?? 0),
    active_minutes: Number(data.active_minutes ?? 0),
    matched_appmetrica: Number(data.matched_appmetrica ?? 0),
    by_platform: Array.isArray(data.by_platform) ? data.by_platform : [],
    by_city: Array.isArray(data.by_city) ? data.by_city : [],
    by_version: Array.isArray(data.by_version) ? data.by_version : [],
    minutes: Array.isArray(data.minutes) ? data.minutes : [],
  };
}

export async function fetchOnlineHistory(
  from: string,
  to: string,
  withHours = true,
): Promise<OnlineHistory> {
  const params = new URLSearchParams({
    date_from: from,
    date_to: to,
    with_hours: String(withHours),
  });
  const data = await get<Partial<OnlineHistory>>(
    `/api/admin/analytics/online/history?${params}`,
    "Не удалось прочитать историю аудитории.",
  );
  return {
    days: Array.isArray(data.days) ? data.days : [],
    hours: Array.isArray(data.hours) ? data.hours : [],
    by: Array.isArray(data.by) ? data.by : [],
    session_buckets: Array.isArray(data.session_buckets) ? data.session_buckets : [],
    updated_at: data.updated_at ?? null,
  };
}

/* ─── Аккаунты (api-server, customer.*) ────────────────────────────────── */

export type AccountsBucket = { value: string; accounts: number };

export type AccountsReport = {
  date_from: string;
  date_to: string;
  totals: {
    accounts: number;
    deleted: number;
    new_period: number;
    new_previous_period: number;
    /** Заходили за период: есть строка customer.sessions (вход или обновление токена). */
    active_period: number;
    active_previous_period: number;
  };
  by_provider: AccountsBucket[];
  /** Платформа последнего входа. */
  by_platform: AccountsBucket[];
  new_per_day: { day: string; accounts: number }[];
};

export async function fetchAccounts(from: string, to: string): Promise<AccountsReport> {
  const params = new URLSearchParams({ date_from: from, date_to: to });
  const data = await get<Partial<AccountsReport>>(
    `/api/admin/analytics/accounts?${params}`,
    "Не удалось прочитать сводку по аккаунтам.",
  );
  const totals = data.totals ?? ({} as Partial<AccountsReport["totals"]>);
  return {
    date_from: String(data.date_from ?? from),
    date_to: String(data.date_to ?? to),
    totals: {
      accounts: Number(totals.accounts ?? 0),
      deleted: Number(totals.deleted ?? 0),
      new_period: Number(totals.new_period ?? 0),
      new_previous_period: Number(totals.new_previous_period ?? 0),
      active_period: Number(totals.active_period ?? 0),
      active_previous_period: Number(totals.active_previous_period ?? 0),
    },
    by_provider: Array.isArray(data.by_provider) ? data.by_provider : [],
    by_platform: Array.isArray(data.by_platform) ? data.by_platform : [],
    new_per_day: Array.isArray(data.new_per_day) ? data.new_per_day : [],
  };
}

/* ─── Подписи и разбор ──────────────────────────────────────────────────── */

const PLATFORM_LABELS: Record<string, string> = {
  ios: "iOS",
  android: "Android",
  web: "Веб",
  other: "Не определилась",
};

export function platformLabel(value: string): string {
  return PLATFORM_LABELS[value] ?? value;
}

/**
 * Подпись города. `other` — не id, а «города у события не было»; остальное
 * подписывает api-server, а если он не смог, остаётся голый id: выдуманное
 * название хуже номера, по которому можно найти город в справочнике.
 */
export function cityLabel(row: { value: string; city_name?: string | null }): string {
  if (row.value === "other") return "Город не передан";
  return row.city_name || `Город №${row.value}`;
}

export function versionLabel(value: string): string {
  return value === "other" ? "Версия не передана" : value;
}

/** Часовой пояс отчёта. Тот же, которым режет сутки агрегат. */
export const MSK_TIME = new Intl.DateTimeFormat("ru-RU", {
  hour: "2-digit",
  minute: "2-digit",
  timeZone: "Europe/Moscow",
});

export const MSK_DATE_TIME = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  timeZone: "Europe/Moscow",
});

/** Час суток по Москве (0-23) — по нему раскладывается тепловая карта. */
export function moscowHour(iso: string): number {
  const parts = new Intl.DateTimeFormat("ru-RU", {
    hour: "2-digit",
    hour12: false,
    timeZone: "Europe/Moscow",
  }).format(new Date(iso));
  return Number(parts);
}

/** Дата по Москве в формате ГГГГ-ММ-ДД — ключ строки тепловой карты. */
export function moscowDay(iso: string): string {
  return new Intl.DateTimeFormat("en-CA", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    timeZone: "Europe/Moscow",
  }).format(new Date(iso));
}
