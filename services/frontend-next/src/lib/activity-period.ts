/**
 * Журнал действий: период отбора и дни ленты — по Москве.
 *
 * Сервер режет дни в том же поясе, и админ читает ленту московским временем.
 * Граница «сегодня» по UTC в первые три часа ночи показывала бы вчерашнее
 * сегодняшним. У Москвы нет перехода на летнее время с 2014 года, поэтому
 * смещение `+03:00` записано числом.
 *
 * Модуль без рантайм-импортов: `tests/activity-period.test.mjs` берёт его
 * напрямую из Node.
 */

export type PeriodKey = "today" | "7d" | "30d" | "custom";

export const PERIODS: readonly { value: PeriodKey; label: string }[] = [
  { value: "today", label: "Сегодня" },
  { value: "7d", label: "7 дней" },
  { value: "30d", label: "30 дней" },
  { value: "custom", label: "Период" },
];

export const DEFAULT_PERIOD: PeriodKey = "7d";

const OFFSET = "+03:00";

const DATE = new Intl.DateTimeFormat("en-CA", {
  timeZone: "Europe/Moscow",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
});

const TIME = new Intl.DateTimeFormat("ru-RU", {
  timeZone: "Europe/Moscow",
  hour: "2-digit",
  minute: "2-digit",
});

const DAY_MONTH = new Intl.DateTimeFormat("ru-RU", {
  timeZone: "UTC",
  day: "numeric",
  month: "long",
});

export function isPeriod(value: string | null): value is PeriodKey {
  return PERIODS.some((p) => p.value === value);
}

/** Московская дата `YYYY-MM-DD`. */
export function moscowDate(date: Date): string {
  return DATE.format(date);
}

/** Сдвиг дня `YYYY-MM-DD`. Полдень UTC: от полуночи сдвиг уводил бы на сутки. */
export function shiftDay(day: string, days: number): string {
  const anchor = new Date(`${day}T12:00:00Z`);
  anchor.setUTCDate(anchor.getUTCDate() + days);
  return anchor.toISOString().slice(0, 10);
}

/** Границы отбора для ручки журнала. `null` — граница не задана. */
export function periodRange(
  period: PeriodKey,
  from: string | null,
  to: string | null,
  now: Date = new Date(),
): { date_from: string | null; date_to: string | null } {
  const today = moscowDate(now);
  if (period === "today") return { date_from: `${today}T00:00:00${OFFSET}`, date_to: null };
  if (period === "7d") {
    return { date_from: `${shiftDay(today, -6)}T00:00:00${OFFSET}`, date_to: null };
  }
  if (period === "30d") {
    return { date_from: `${shiftDay(today, -29)}T00:00:00${OFFSET}`, date_to: null };
  }
  // Перепутанные границы — опечатка, а не просьба о пустой ленте.
  const [start, end] = from && to && from > to ? [to, from] : [from, to];
  return {
    date_from: start ? `${start}T00:00:00${OFFSET}` : null,
    date_to: end ? `${end}T23:59:59.999${OFFSET}` : null,
  };
}

export function dayKey(iso: string): string {
  return moscowDate(new Date(iso));
}

export function timeLabel(iso: string): string {
  return TIME.format(new Date(iso));
}

/** «Сегодня, 16 сентября», «Вчера, 15 сентября», «12 сентября», «31 декабря 2025». */
export function dayLabel(key: string, now: Date = new Date()): string {
  const today = moscowDate(now);
  const text = DAY_MONTH.format(new Date(`${key}T12:00:00Z`));
  if (key === today) return `Сегодня, ${text}`;
  if (key === shiftDay(today, -1)) return `Вчера, ${text}`;
  return key.slice(0, 4) === today.slice(0, 4) ? text : `${text} ${key.slice(0, 4)}`;
}

/** Лента по дням в том же порядке, в каком пришла. */
export function groupByDay<T extends { created_at: string }>(
  items: readonly T[],
): { key: string; items: T[] }[] {
  const groups: { key: string; items: T[] }[] = [];
  for (const item of items) {
    const key = dayKey(item.created_at);
    const last = groups[groups.length - 1];
    if (last && last.key === key) last.items.push(item);
    else groups.push({ key, items: [item] });
  }
  return groups;
}
