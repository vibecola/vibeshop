/**
 * Арифметика календаря для `components/ui/DateField`.
 *
 * День — строка `YYYY-MM-DD`, та же, что уходит на сервер и приходит с него.
 * Пояса у даты без времени нет, поэтому всё считается в UTC: `new Date(y, m, d)`
 * в браузере за Уралом и у полуночи давало бы соседний день. Строки такого вида
 * сравниваются как строки, отдельной функции «раньше/позже» не нужно.
 *
 * Названия месяцев и дней лежат списками, а не берутся из `Intl`: у короткого
 * месяца `ru-RU` ставит точку и в разных движках пишет его по-разному, а
 * календарь рисуется и на сервере, и в браузере.
 */

export const MONTHS = [
  "Январь",
  "Февраль",
  "Март",
  "Апрель",
  "Май",
  "Июнь",
  "Июль",
  "Август",
  "Сентябрь",
  "Октябрь",
  "Ноябрь",
  "Декабрь",
] as const;

const MONTHS_GENITIVE = [
  "января",
  "февраля",
  "марта",
  "апреля",
  "мая",
  "июня",
  "июля",
  "августа",
  "сентября",
  "октября",
  "ноября",
  "декабря",
] as const;

export const MONTHS_SHORT = [
  "янв",
  "фев",
  "мар",
  "апр",
  "май",
  "июн",
  "июл",
  "авг",
  "сен",
  "окт",
  "ноя",
  "дек",
] as const;

/** Неделя с понедельника. */
export const WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"] as const;

const WEEKDAYS_FULL = [
  "понедельник",
  "вторник",
  "среда",
  "четверг",
  "пятница",
  "суббота",
  "воскресенье",
] as const;

export type DayParts = { year: number; month: number; day: number };

/** Настоящий ли это день: `2026-02-30` по виду подходит, а дня такого нет. */
export function isIsoDay(value: string | null | undefined): value is string {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const date = new Date(`${value}T00:00:00Z`);
  return !Number.isNaN(date.getTime()) && date.toISOString().slice(0, 10) === value;
}

/** Месяц с нуля, как у `Date`. */
export function dayParts(day: string): DayParts {
  return {
    year: Number(day.slice(0, 4)),
    month: Number(day.slice(5, 7)) - 1,
    day: Number(day.slice(8, 10)),
  };
}

/** Собрать день; выход за месяц переносится сам: 32 января — это 1 февраля. */
export function isoDay(year: number, month: number, day: number): string {
  return new Date(Date.UTC(year, month, day)).toISOString().slice(0, 10);
}

export function addDays(day: string, days: number): string {
  const { year, month, day: number } = dayParts(day);
  return isoDay(year, month, number + days);
}

export function daysInMonth(year: number, month: number): number {
  return new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
}

/**
 * Тот же день через `months` месяцев.
 *
 * 31 января плюс месяц — последний день февраля, а не 3 марта: стрелка
 * «следующий месяц» не должна перескакивать через месяц.
 */
export function addMonths(day: string, months: number): string {
  const { year, month, day: number } = dayParts(day);
  const first = new Date(Date.UTC(year, month + months, 1));
  const targetYear = first.getUTCFullYear();
  const targetMonth = first.getUTCMonth();
  return isoDay(targetYear, targetMonth, Math.min(number, daysInMonth(targetYear, targetMonth)));
}

/** Номер дня недели с понедельника: 0 — понедельник, 6 — воскресенье. */
export function weekdayIndex(day: string): number {
  return (new Date(`${day}T00:00:00Z`).getUTCDay() + 6) % 7;
}

/**
 * Сетка месяца: шесть недель с понедельника, 42 дня.
 *
 * Недель всегда шесть, хотя месяцу бывает достаточно четырёх: иначе окно
 * меняло бы высоту при листании и кнопки уезжали бы из-под курсора.
 */
export function monthGrid(year: number, month: number): string[] {
  const first = isoDay(year, month, 1);
  const start = addDays(first, -weekdayIndex(first));
  return Array.from({ length: 42 }, (_, index) => addDays(start, index));
}

export function isDayAllowed(day: string, min?: string | null, max?: string | null): boolean {
  if (min && day < min) return false;
  if (max && day > max) return false;
  return true;
}

export function clampDay(day: string, min?: string | null, max?: string | null): string {
  if (min && day < min) return min;
  if (max && day > max) return max;
  return day;
}

/** Есть ли в месяце хоть один разрешённый день. */
export function isMonthAllowed(
  year: number,
  month: number,
  min?: string | null,
  max?: string | null,
): boolean {
  if (min && isoDay(year, month, daysInMonth(year, month)) < min) return false;
  if (max && isoDay(year, month, 1) > max) return false;
  return true;
}

/** Сегодня по часам браузера. Экран со своим поясом передаёт своё «сегодня». */
export function localToday(now: Date = new Date()): string {
  return isoDay(now.getFullYear(), now.getMonth(), now.getDate());
}

export type DayFormat = "long" | "short" | "numeric";

/** «20 октября 2026», «20 окт 2026» или «20.10.2026». */
export function formatDay(day: string, format: DayFormat): string {
  const { year, month, day: number } = dayParts(day);
  if (format === "numeric") return `${day.slice(8, 10)}.${day.slice(5, 7)}.${year}`;
  const name = format === "long" ? MONTHS_GENITIVE[month] : MONTHS_SHORT[month];
  return `${number} ${name} ${year}`;
}

/** Что слышит диктор на дне сетки: «вторник, 20 октября 2026». */
export function dayLabel(day: string): string {
  return `${WEEKDAYS_FULL[weekdayIndex(day)]}, ${formatDay(day, "long")}`;
}

export function monthTitle(year: number, month: number): string {
  return `${MONTHS[month]} ${year}`;
}
