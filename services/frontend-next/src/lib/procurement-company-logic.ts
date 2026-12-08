/**
 * Комплектация, сторона компании: чистая логика без сети и React.
 * Правила цены и текстов держатся вровень с сервером
 * (`api-server/app/utils/procurement_revisions.py`, `services/procurement_company.py`).
 */

import type { ValueKind } from "./procurement";

// Без рантайм-импортов: тесты гоняет голый node, а он не достраивает расширение `.ts`.
const MONTHS = [
  "января", "февраля", "марта", "апреля", "мая", "июня",
  "июля", "августа", "сентября", "октября", "ноября", "декабря",
];

/** Как `deadlineLabel` в procurement-logic: год пишется, только если он не нынешний. */
function dateLabel(iso: string, thisYear: number): string {
  const [year, month, day] = iso.split("-").map(Number);
  const text = `${day} ${MONTHS[month - 1]}`;
  return year === thisYear ? text : `${text} ${year}`;
}

/** Python `round` на ровной половине идёт к чётному, `Math.round` вверх: сравниваем по-серверному. */
function roundHalfEven(numerator: number, denominator: number): number {
  const quotient = Math.floor(numerator / denominator);
  const rest = numerator - quotient * denominator;
  const twice = rest * 2;
  if (twice > denominator) return quotient + 1;
  if (twice < denominator) return quotient;
  return quotient % 2 === 0 ? quotient : quotient + 1;
}

/** Цена заказчику после скидки; скидка `amount` в копейках. Без цены каталога считать нечего. */
export function applyDiscount(
  priceKopecks: number | null,
  kind: ValueKind | null,
  value: number | null,
): number | null {
  if (priceKopecks === null) return null;
  if (kind === "percent" && value !== null) return roundHalfEven(priceKopecks * (100 - value), 100);
  if (kind === "amount" && value !== null) return Math.max(priceKopecks - value, 0);
  return priceKopecks;
}

/** Отказ до отправки: те же слова, что у сервера, чтобы экран не ждал ответа ради очевидного. */
export function discountRefusal(
  items: { name: string; price_kopecks: number | null }[],
  kind: ValueKind | null,
  value: number | null,
): string | null {
  if (!kind || value === null) return null;
  if (kind === "percent") return value >= 0 && value <= 100 ? null : "Процент от 0 до 100";
  for (const item of items) {
    if (item.price_kopecks !== null && value > item.price_kopecks) {
      return `Скидка больше цены товара «${item.name}»`;
    }
  }
  return null;
}

/** Успеваете ли к сроку проекта; обе даты `YYYY-MM-DD`, сравнение строк совпадает с календарным. */
export function deliveryHint(
  date: string | null,
  deadline: string | null,
  thisYear: number = new Date().getFullYear(),
): { tone: "ok" | "late"; text: string } | null {
  if (!date || !deadline) return null;
  const label = dateLabel(deadline, thisYear);
  return date <= deadline
    ? { tone: "ok", text: `Успеваете: нужно к ${label}` }
    : { tone: "late", text: `Позже срока: нужно к ${label}` };
}

/** Как `legacy_terms` сервера: `terms`, иначе непустые поля старой формы через перевод строки. */
export function legacyTerms(offer: {
  terms?: string | null;
  delivery_terms?: string | null;
  service_terms?: string | null;
  comment?: string | null;
}): string {
  const terms = (offer.terms ?? "").trim();
  if (terms) return terms;
  return [offer.delivery_terms, offer.service_terms, offer.comment]
    .map((part) => (part ?? "").trim())
    .filter(Boolean)
    .join("\n");
}

/**
 * Цена товара из индекса (рубли) в копейках. Индексатор пишет `0.0` вместо
 * пустой цены в БД, поэтому «нет цены» и ноль для предложения одно и то же.
 */
export function indexPriceKopecks(price: number | null | undefined): number | null {
  if (typeof price !== "number" || !(price > 0)) return null;
  return Math.round(price * 100);
}

export type Outcome = "won" | "lost" | "cancelled" | "rejected";

export type RowPill = { label: string; tone: "green" | "gray" | "amber" };

export function outcomeView(outcome: Outcome | null | undefined): RowPill | null {
  switch (outcome) {
    case "won":
      return { label: "Выбрано", tone: "green" };
    case "rejected":
      return null;
    case "lost":
      return { label: "Заявка закрыта", tone: "gray" };
    case "cancelled":
      return { label: "Заявка удалена", tone: "gray" };
    default:
      return null;
  }
}

export function requestPill(item: {
  outcome: Outcome | null;
  my_offer_status: string | null;
}): RowPill | null {
  return outcomeView(item.outcome) ??
    (item.my_offer_status ? { label: "Отправлено", tone: "gray" } : null);
}

function plural(count: number, one: string, few: string, many: string): string {
  const tens = count % 100;
  const units = count % 10;
  if (tens >= 11 && tens <= 14) return many;
  if (units === 1) return one;
  if (units >= 2 && units <= 4) return few;
  return many;
}

export function requestMeta(
  item: {
    city_name: string | null;
    deadline: string | null;
    budget_kopecks: number | null;
    files_count: number;
  },
  money: (kopecks: number) => string,
  thisYear: number = new Date().getFullYear(),
): string[] {
  const parts: string[] = [];
  if (item.city_name) parts.push(item.city_name);
  if (item.deadline) parts.push(`к ${dateLabel(item.deadline, thisYear)}`);
  if (item.budget_kopecks) parts.push(`до ${money(item.budget_kopecks)}`);
  if (item.files_count > 0) {
    parts.push(`${item.files_count} ${plural(item.files_count, "файл", "файла", "файлов")}`);
  }
  return parts;
}

/** Строка «Скидка клиенту» появляется, если скидка общая для всех товаров. */
export function commonDiscount(
  items: { discount_kind: ValueKind | null; discount_value: number | null }[],
): { kind: ValueKind; value: number } | null {
  const first = items[0];
  if (!first || !first.discount_kind || first.discount_value === null) return null;
  const same = items.every(
    (item) => item.discount_kind === first.discount_kind && item.discount_value === first.discount_value,
  );
  return same ? { kind: first.discount_kind, value: first.discount_value } : null;
}

/** Ссылка для звонка: в номере остаются цифры и ведущий плюс. */
export function telHref(phone: string): string {
  const plus = phone.trim().startsWith("+") ? "+" : "";
  return `tel:${plus}${phone.replace(/\D/g, "")}`;
}

const MOSCOW_DAY = new Intl.DateTimeFormat("en-CA", {
  timeZone: "Europe/Moscow",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
});

/** «5 ноября» из момента времени: день режется по Москве, как в письмах и кабинете. */
export function closedLabel(
  iso: string | null | undefined,
  thisYear: number = new Date().getFullYear(),
): string | null {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  return dateLabel(MOSCOW_DAY.format(date), thisYear);
}
