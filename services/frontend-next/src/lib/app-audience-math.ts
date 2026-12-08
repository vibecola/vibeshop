/**
 * Арифметика экрана аудитории — без рантайм-импортов, чтобы Node гонял её в
 * `tests/app-audience.test.mjs` напрямую (как `activity-period.ts`).
 *
 * Правило файла то же, что у всего экрана: `null` — «не считали», и из него
 * нельзя получить ноль. Сутки до миграции 028 сервиса аналитики не несут ни
 * активных минут, ни сессий, и среднее по периоду берётся только по тем дням,
 * у которых число есть; если таких нет — `null`, а не 0.
 */

export type DayMetrics = {
  devices: number;
  active_minutes: number | null;
  sessions: number | null;
  session_seconds: number | null;
  session_median_seconds: number | null;
  devices_28d: number | null;
  peak_concurrent: number | null;
};

export const MINUTES_PER_DAY = 1440;
export const MINUTES_PER_HOUR = 60;
export const ACTIVITY_WINDOW_DAYS = 28;

/** Средний дневной охват как доля уникальных устройств за те же 28 суток. */
export function averageDailyActiveShare(
  days: readonly (Pick<DayMetrics, "devices" | "devices_28d"> & { day: string })[],
  from: string,
  to: string,
): number | null {
  const reach = days.find((day) => day.day.slice(0, 10) === to)?.devices_28d;
  if (!reach) return null;

  // Агрегат пропускает дни без активности, но они входят в среднее с нулём.
  const deviceDays = days.reduce((sum, day) => {
    const date = day.day.slice(0, 10);
    return date >= from && date <= to ? sum + day.devices : sum;
  }, 0);
  return deviceDays / ACTIVITY_WINDOW_DAYS / reach;
}

/** Средний онлайн: человеко-минуты, делённые на минуты периода. */
export function avgConcurrent(activeMinutes: number | null | undefined, periodMinutes: number): number | null {
  if (activeMinutes === null || activeMinutes === undefined || periodMinutes <= 0) return null;
  return activeMinutes / periodMinutes;
}

/** «2.4» для среднего онлайна: один знак, пока число маленькое, иначе целое. */
export function avgLabel(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  if (value >= 100) return Math.round(value).toLocaleString("ru-RU");
  return value.toLocaleString("ru-RU", { maximumFractionDigits: 1 });
}

/** Секунды → «меньше минуты», «7 мин», «1 ч 05 мин». */
export function durationLabel(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  if (seconds < 60) return "меньше минуты";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} мин`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return `${hours} ч ${String(rest).padStart(2, "0")} мин`;
}

/** Человеко-минуты → «3 ч 20 мин» / «12 мин». Суммарное время читают часами. */
export function minutesLabel(minutes: number | null | undefined): string {
  if (minutes === null || minutes === undefined) return "—";
  if (minutes < 60) return `${Math.round(minutes).toLocaleString("ru-RU")} мин`;
  const hours = Math.floor(minutes / 60);
  return `${hours.toLocaleString("ru-RU")} ч ${Math.round(minutes % 60)} мин`;
}

export type PeriodSummary = {
  /** Суток со строкой агрегата. */
  days: number;
  /** Среднее устройств в сутки (DAU) по дням со строкой. */
  avgDevices: number | null;
  /** Средний онлайн периода: сумма активных минут / (сутки с минутами × 1440). */
  avgConcurrent: number | null;
  totalActiveMinutes: number | null;
  sessionsPerDay: number | null;
  /** Средняя сессия: сумма длительностей / число сессий — по всему периоду. */
  avgSessionSeconds: number | null;
  /** Сессий на устройство в сутки, в среднем. */
  sessionsPerDevice: number | null;
  /** MAU на последние сутки периода, у которых он посчитан. */
  lastMau: number | null;
  peakMax: number | null;
};

/**
 * Сводка периода из дневных строк. Каждое число берётся только по дням, у
 * которых оно есть: день без сессий в агрегате — не ноль сессий, а «не
 * считали», и усреднять его как ноль значило бы занижать всё, что было до
 * миграции.
 */
export function periodSummary(days: DayMetrics[]): PeriodSummary {
  const out: PeriodSummary = {
    days: days.length,
    avgDevices: null,
    avgConcurrent: null,
    totalActiveMinutes: null,
    sessionsPerDay: null,
    avgSessionSeconds: null,
    sessionsPerDevice: null,
    lastMau: null,
    peakMax: null,
  };
  if (!days.length) return out;

  out.avgDevices = days.reduce((acc, d) => acc + d.devices, 0) / days.length;

  const withMinutes = days.filter((d) => d.active_minutes !== null);
  if (withMinutes.length) {
    const total = withMinutes.reduce((acc, d) => acc + (d.active_minutes ?? 0), 0);
    out.totalActiveMinutes = total;
    out.avgConcurrent = total / (withMinutes.length * MINUTES_PER_DAY);
  }

  const withSessions = days.filter((d) => d.sessions !== null);
  if (withSessions.length) {
    const sessions = withSessions.reduce((acc, d) => acc + (d.sessions ?? 0), 0);
    out.sessionsPerDay = sessions / withSessions.length;
    const devices = withSessions.reduce((acc, d) => acc + d.devices, 0);
    out.sessionsPerDevice = devices > 0 ? sessions / devices : null;
    const seconds = withSessions.reduce((acc, d) => acc + (d.session_seconds ?? 0), 0);
    out.avgSessionSeconds = sessions > 0 ? seconds / sessions : null;
  }

  for (let i = days.length - 1; i >= 0; i -= 1) {
    if (days[i].devices_28d !== null) {
      out.lastMau = days[i].devices_28d;
      break;
    }
  }

  for (const d of days) {
    if (d.peak_concurrent !== null && (out.peakMax === null || d.peak_concurrent > out.peakMax)) {
      out.peakMax = d.peak_concurrent;
    }
  }
  return out;
}

/**
 * Изменение к прошлому периоду, доля. `null`, когда сравнивать не с чем:
 * прошлого числа нет или оно ноль (рост «в бесконечность» не бывает).
 *
 * Порога по базе, как у событий в `components/analytics/delta.ts`, здесь нет
 * намеренно: сравниваются средние (онлайн 5 → 50), а не счётчики, и именно
 * маленькие числа в начале — то, ради чего экран существует. Прошлое число
 * показывается рядом всегда, чтобы «+900%» читался вместе с «было 0.5».
 */
export function change(current: number | null | undefined, previous: number | null | undefined): number | null {
  if (current === null || current === undefined) return null;
  if (previous === null || previous === undefined || previous <= 0) return null;
  return (current - previous) / previous;
}

export function changeLabel(share: number | null): string {
  if (share === null) return "—";
  const percent = Math.round(share * 100);
  if (percent === 0) return "0%";
  return `${percent > 0 ? "+" : "−"}${Math.abs(percent)}%`;
}

/* ─── Подписи закрытых списков ─────────────────────────────────────────── */

/** Корзины длительности сессий — ключи `rollup.SessionBuckets` сервиса аналитики. */
export const SESSION_BUCKET_LABELS: Record<string, string> = {
  m1: "1 минута",
  m2_3: "2–3 минуты",
  m4_10: "4–10 минут",
  m11_30: "11–30 минут",
  m31_plus: "дольше 30 минут",
};

export const PROVIDER_LABELS: Record<string, string> = {
  vk: "ВКонтакте",
  yandex: "Яндекс",
  local: "По почте",
};

export const ACCOUNT_PLATFORM_LABELS: Record<string, string> = {
  ios: "iOS",
  android: "Android",
  local: "Вход по почте",
};

export function labelOf(map: Record<string, string>, value: string): string {
  return map[value] ?? value;
}
