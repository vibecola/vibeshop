/**
 * Форматирование чисел страницы аналитики.
 *
 * Прочерк вместо нуля — не косметика, а требование к этому экрану. «Нет
 * данных» и «ноль событий» это разные факты: долю, которую сервер не смог
 * посчитать (мало показов, чтобы она что-то значила), он присылает null, и
 * нарисовать там 0% значит соврать на самом видном месте. Подставлять 0 на
 * место отсутствующего значения здесь нельзя нигде.
 */

export const DASH = "—";

export function num(value: number | null | undefined): string {
  return value === null || value === undefined
    ? DASH
    : value.toLocaleString("ru-RU");
}

/**
 * Доля → «12.3%». null остаётся null: вызывающий сам решает, скрыть или дать
 * прочерк. Настоящая, но крохотная доля (1 из 6 806) не круглится в «0.0%»:
 * от нуля её отличает «<0.1%», а ровный ноль остаётся «0%».
 */
export function pct(value: number | null | undefined): string | null {
  if (value === null || value === undefined) return null;
  if (value > 0 && value < 0.0005) return "<0.1%";
  return `${(value * 100).toFixed(value >= 0.1 ? 0 : 1)}%`;
}

/** То же, но сразу с прочерком — для мест, где пустое место читалось бы как ошибка вёрстки. */
export function pctOrDash(value: number | null | undefined): string {
  return pct(value) ?? DASH;
}

/**
 * Число со склонённым существительным: «1 товар», «2 товара», «5 товаров».
 *
 * Живёт здесь, а не рядом с экраном: такая строка собирается и в списке работ,
 * и в шапке страницы работы, и разъехавшись, они склоняли бы одно и то же
 * слово по-разному. Правило то же, что в `home-stats.ts`, где счётчики главной
 * появились первыми; переносить их сюда — отдельная правка, к аналитике
 * отношения не имеющая.
 */
export function plural(
  count: number,
  one: string,
  few: string,
  many: string,
): string {
  return `${num(count)} ${pluralWord(count, one, few, many)}`;
}

/**
 * То же правило, но без числа: для подписи ПОД большим числом, где число уже
 * напечатано отдельно и крупно. Своя копия правила в таком месте разъехалась бы
 * с этой на первом же исправлении.
 */
export function pluralWord(
  count: number,
  one: string,
  few: string,
  many: string,
): string {
  const mod100 = Math.abs(count) % 100;
  const mod10 = mod100 % 10;
  if (mod100 >= 11 && mod100 <= 14) return many;
  if (mod10 === 1) return one;
  if (mod10 >= 2 && mod10 <= 4) return few;
  return many;
}

export function money(kopecks: number | null | undefined): string {
  return kopecks === null || kopecks === undefined
    ? DASH
    : `${(kopecks / 100).toLocaleString("ru-RU", { maximumFractionDigits: 0 })} ₽`;
}

/**
 * Копейки в рубли без потери копеек — только число, без знака валюты.
 *
 * Отдельно от `money` намеренно. `money` округляет до рубля, и на витринах
 * аналитики это правильно: там сравнивают порядки, а не сверяют платёж.
 * Есть три места, где округлять нельзя: возврат из банка показывает человеку
 * сумму, которую с него списали, а раздел платежей сверяют с кабинетом
 * эквайринга построчно. `money(12050)` дал бы там «121 ₽».
 *
 * Копейки печатаются, только когда они есть: «1 000» читается как сумма,
 * «1 000,00» — как выгрузка из бухгалтерии.
 *
 * `null` возвращается, а не прочерк: вызывающий сам решает, что поставить на
 * это место. Возврат из банка, например, вместо суммы переписывает всю фразу.
 */
export function rublesExact(kopecks: number | null | undefined): string | null {
  if (kopecks === null || kopecks === undefined || !Number.isFinite(kopecks)) {
    return null;
  }
  // Минус, а не дефис: в таблице сумм дефис путается с прочерком отсутствия.
  const sign = kopecks < 0 ? "−" : "";
  const abs = Math.abs(Math.round(kopecks));
  const whole = Math.floor(abs / 100).toLocaleString("ru-RU");
  const rest = abs % 100;
  return rest === 0
    ? `${sign}${whole}`
    : `${sign}${whole},${String(rest).padStart(2, "0")}`;
}

/** То же с рублём и прочерком: «1 500,50 ₽», «1 000 ₽», `—`. */
export function moneyExact(kopecks: number | null | undefined): string {
  const value = rublesExact(kopecks);
  return value === null ? DASH : `${value} ₽`;
}

/** Миллисекунды просмотра → «12 ч 40 мин». Суммарное время смотрят целиком, не в секундах. */
export function watchTime(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return DASH;
  const minutes = Math.round(ms / 60000);
  if (minutes < 60) return `${minutes} мин`;
  return `${Math.floor(minutes / 60)} ч ${minutes % 60} мин`;
}

/**
 * Длина одного ролика — «0:58», «11:42».
 *
 * Отдельно от `watchTime` намеренно: там суммарное время, которое читают
 * часами и минутами, здесь длина клипа, которую читают ровно так, как её
 * пишет плеер. «1 мин» вместо «0:58» на плеере не пишут никогда, а округление
 * до минут у коротких роликов вообще стирает разницу между ними.
 */
export function clipLength(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return DASH;
  const total = Math.max(0, Math.round(ms / 1000));
  const seconds = total % 60;
  return `${Math.floor(total / 60)}:${seconds < 10 ? `0${seconds}` : seconds}`;
}

/**
 * Сутки в аналитике режутся по Москве (services/analytics/internal/aggday), и
 * период обязан считаться в том же поясе. toISOString() даёт день по UTC: у
 * зрителя в Москве между полуночью и тремя ночи это ВЧЕРА, и экран рисовал бы
 * нули поверх уже собранных за сегодня событий. Пояс самого зрителя тоже не
 * годится — из Владивостока страница запрашивала бы день, которого в агрегате
 * ещё нет.
 */
const MSK_DAY = new Intl.DateTimeFormat("en-CA", {
  timeZone: "Europe/Moscow",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
});

const iso = (date: Date) => date.toISOString().slice(0, 10);

/**
 * Полдень UTC московской «сегодня». Полдень, а не полночь: от полуночи любой
 * сдвиг пояса или перевод часов уводил бы арифметику дней на сутки назад.
 */
function mskTodayAnchor(): Date {
  return new Date(`${MSK_DAY.format(new Date())}T12:00:00Z`);
}

export type Range = { from: string; to: string };

/**
 * Границы периода в днях.
 *
 * `shift` сдвигает окно на целое число периодов назад: shift=1 — это «те же
 * N дней перед этими», из чего считается сравнение на главной карточке.
 * Периоды не пересекаются: конец предыдущего — день перед началом текущего.
 */
export function periodRange(days: number, shift = 0): Range {
  const to = mskTodayAnchor();
  to.setUTCDate(to.getUTCDate() - shift * days);
  const from = new Date(to);
  from.setUTCDate(from.getUTCDate() - (days - 1));
  return { from: iso(from), to: iso(to) };
}

export function periodParams(days: number, shift = 0): string {
  const { from, to } = periodRange(days, shift);
  return `date_from=${from}&date_to=${to}`;
}

/** Все дни периода подряд — по ним достраиваются пропуски графика. */
export function periodDays(days: number, shift = 0): string[] {
  const { from } = periodRange(days, shift);
  const cursor = new Date(`${from}T12:00:00Z`);
  const out: string[] = [];
  for (let i = 0; i < days; i += 1) {
    out.push(iso(cursor));
    cursor.setUTCDate(cursor.getUTCDate() + 1);
  }
  return out;
}

const DAY_MONTH = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric",
  month: "long",
  timeZone: "UTC",
});

/** «10 июля — 8 августа 2026» под заголовком страницы. */
export function periodLabel(days: number): string {
  const { from, to } = periodRange(days);
  const start = new Date(`${from}T12:00:00Z`);
  const end = new Date(`${to}T12:00:00Z`);
  return `${DAY_MONTH.format(start)} — ${DAY_MONTH.format(end)} ${end.getUTCFullYear()}`;
}

export function dayLabel(day: string): string {
  return new Date(`${day}T12:00:00Z`).toLocaleDateString("ru-RU", {
    day: "numeric",
    month: "short",
    timeZone: "UTC",
  });
}

/**
 * Дата и время в московском поясе — «05.09.26, 14:31 МСК».
 *
 * Тот же пояс, которым режутся сутки во всей аналитике и в письмах: зритель из
 * другого пояса иначе увидит у события одно время, а в письме о нём — другое.
 *
 * Живёт здесь, а не в модуле раздела, потому что спрашивают об этом уже три
 * экрана админки: обращения из приложения, установки и заявки на разбор. Три
 * копии одной строки формата — три будущих ответа на вопрос «в каком поясе
 * это показано».
 */
const MSK_DATETIME = new Intl.DateTimeFormat("ru-RU", {
  timeZone: "Europe/Moscow",
  day: "2-digit",
  month: "2-digit",
  year: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
});

export function formatMoscow(value: string | null | undefined): string {
  if (!value) return DASH;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return DASH;
  return `${MSK_DATETIME.format(date)} МСК`;
}
