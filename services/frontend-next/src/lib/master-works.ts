/**
 * Прайс мастера — типы, ручки и приведение ответа к форме.
 *
 * Мастер набирает работы из словаря (подсказки) или своими словами; цена —
 * ориентир «от», необязательная. Работа без цены тоже попадает в поиск: строка
 * значит «делаю такое». Дизайн —
 * `api-server/docs/plans/2026-09-24-master-works-design.md`.
 *
 * Типы держатся в синхроне с `app/models/master_works.py`. Подписи единиц
 * («за м²») приезжают с сервера и здесь не повторяются: вторая раскладка
 * разошлась бы с первой на первой же новой единице.
 */

import { apiFetch, errorFrom } from "./auth-client";

/** `MAX_WORKS` на сервере. */
export const MAX_WORKS = 80;
/** `WORK_NAME_MAX`. */
export const WORK_NAME_MAX = 200;
/** `PRICING_NOTE_MAX`. */
export const PRICING_NOTE_MAX = 300;
/** `PRICE_MAX`: потолок — защита от лишнего нуля. */
export const PRICE_MAX = 10_000_000;
/** Единица для своей формулировки, пока человек не выбрал другую. */
export const DEFAULT_UNIT = "object";

export type UnitOption = { value: string; label: string };

export type WorkItem = {
  work_id: number;
  name: string;
  unit: string;
  unit_label: string;
  price_from: number | null;
  price_to: number | null;
  is_canonical: boolean;
  typical_price_from: number | null;
  typical_price_to: number | null;
};

export type WorkGroup = {
  specialization_id: number;
  specialization_name: string;
  items: WorkItem[];
};

export type WorksResponse = { groups: WorkGroup[]; units: UnitOption[] };

export type WorkSuggestion = {
  work_id: number;
  name: string;
  unit: string;
  unit_label: string;
  typical_price_from: number | null;
  typical_price_to: number | null;
};

/** Строка прайса в форме. `uid` живёт только в браузере. */
export type WorkRow = {
  uid: string;
  /** `null` — своя формулировка, ещё не сохранённая: уедет названием. */
  workId: number | null;
  name: string;
  unit: string;
  canonical: boolean;
  /** Цены строками цифр: пустое поле — «не указана», а не ноль. */
  from: string;
  to: string;
  typicalFrom: number | null;
  typicalTo: number | null;
};

export type GroupForm = { specializationId: number; name: string; rows: WorkRow[] };

export type WorksForm = {
  groups: GroupForm[];
  minOrder: string;
  note: string;
};

const WORKS_URL = "/api/specialists/me/works";
const PROFILE_URL = "/api/specialists/me";

const digits = (value: number | null | undefined) =>
  value === null || value === undefined ? "" : String(value);

export function formFrom(
  works: WorksResponse,
  conditions: { min_order_rub?: number | null; pricing_note?: string | null },
  nextUid: () => string,
): WorksForm {
  return {
    groups: works.groups.map((group) => ({
      specializationId: group.specialization_id,
      name: group.specialization_name,
      rows: group.items.map((item) => ({
        uid: nextUid(),
        workId: item.work_id,
        name: item.name,
        unit: item.unit,
        canonical: item.is_canonical,
        from: digits(item.price_from),
        to: digits(item.price_to),
        typicalFrom: item.typical_price_from,
        typicalTo: item.typical_price_to,
      })),
    })),
    minOrder: digits(conditions.min_order_rub),
    note: conditions.pricing_note ?? "",
  };
}

/** Только цифры: поле цены не принимает ни пробелов, ни «руб». */
export function onlyDigits(value: string): string {
  return value.replace(/\D+/g, "").slice(0, 8);
}

const toNumber = (value: string): number | null => (value ? Number.parseInt(value, 10) : null);

/** Что не примет сервер. `null` — строка в порядке. */
export function rowError(row: WorkRow): string | null {
  const from = toNumber(row.from);
  const to = toNumber(row.to);
  if (to !== null && from === null) return "Укажите цену «от»";
  if (to !== null && from !== null && to < from) return "«До» меньше, чем «от»";
  if ((from ?? 0) > PRICE_MAX || (to ?? 0) > PRICE_MAX) return "Слишком большая цена";
  return null;
}

/** Подпись, по которой сравниваются «на экране» и «на сервере». */
function worksSignature(form: WorksForm): string {
  return JSON.stringify(
    form.groups.map((group) => [
      group.specializationId,
      group.rows.map((row) => [row.workId, row.workId === null ? row.name : "", row.unit, row.from, row.to]),
    ]),
  );
}

export function worksChanged(form: WorksForm, baseline: WorksForm): boolean {
  return worksSignature(form) !== worksSignature(baseline);
}

export function conditionsChanged(form: WorksForm, baseline: WorksForm): boolean {
  return form.minOrder !== baseline.minOrder || form.note.trim() !== baseline.note.trim();
}

export function countRows(form: WorksForm): { total: number; priced: number } {
  let total = 0;
  let priced = 0;
  for (const group of form.groups) {
    for (const row of group.rows) {
      total += 1;
      if (row.from) priced += 1;
    }
  }
  return { total, priced };
}

const RUB = new Intl.NumberFormat("ru-RU");

/** «1 200» с неразрывным пробелом между разрядами. */
export function rub(value: string | number | null): string {
  if (value === null || value === "") return "";
  const number = typeof value === "number" ? value : Number.parseInt(value, 10);
  return Number.isFinite(number) ? RUB.format(number) : "";
}

/** «от 1 200 до 1 800 ₽» — то же правило показа, что в приложении. */
export function priceLabel(row: Pick<WorkRow, "from" | "to">): string {
  if (!row.from) return "";
  return row.to ? `от ${rub(row.from)} до ${rub(row.to)} ₽` : `от ${rub(row.from)} ₽`;
}

/** «обычно 400–800 ₽» — подсказка из словаря, если админ её заполнил. */
export function typicalLabel(from: number | null, to: number | null): string {
  if (from === null) return "";
  return to !== null && to !== from ? `обычно ${rub(from)}–${rub(to)} ₽` : `обычно от ${rub(from)} ₽`;
}

// ─── Запросы ───────────────────────────────────────────────────

export async function loadWorks(): Promise<
  | { ok: true; works: WorksResponse; conditions: { min_order_rub: number | null; pricing_note: string | null } }
  | { ok: false }
> {
  const [worksResponse, profileResponse] = await Promise.all([
    apiFetch(WORKS_URL),
    apiFetch(PROFILE_URL),
  ]);
  if (!worksResponse?.ok || !profileResponse?.ok) return { ok: false };
  const works = (await worksResponse.json().catch(() => null)) as WorksResponse | null;
  const profile = (await profileResponse.json().catch(() => null)) as {
    min_order_rub?: number | null;
    pricing_note?: string | null;
  } | null;
  if (!works || !profile) return { ok: false };
  return {
    ok: true,
    works,
    conditions: {
      min_order_rub: profile.min_order_rub ?? null,
      pricing_note: profile.pricing_note ?? null,
    },
  };
}

export async function saveWorks(
  form: WorksForm,
): Promise<{ ok: true; works: WorksResponse } | { ok: false; error: string }> {
  const items = form.groups.flatMap((group) =>
    group.rows.map((row) => ({
      specialization_id: group.specializationId,
      // Сохранённая строка уезжает ссылкой — и каноническая, и своя: иначе
      // свою формулировку сервер резолвил бы заново при каждом сохранении.
      ...(row.workId !== null ? { work_id: row.workId } : { name: row.name, unit: row.unit }),
      price_from: toNumber(row.from),
      price_to: toNumber(row.to),
    })),
  );
  const response = await apiFetch(WORKS_URL, { method: "PUT", body: { items } });
  if (!response || !response.ok) {
    return { ok: false, error: await errorFrom(response, "Не удалось сохранить работы") };
  }
  const works = (await response.json().catch(() => null)) as WorksResponse | null;
  if (!works) return { ok: false, error: "Не удалось сохранить работы" };
  return { ok: true, works };
}

export async function saveConditions(form: WorksForm): Promise<string | null> {
  const response = await apiFetch(PROFILE_URL, {
    method: "PATCH",
    body: { min_order_rub: toNumber(form.minOrder), pricing_note: form.note.trim() || null },
  });
  if (!response || !response.ok) return errorFrom(response, "Не удалось сохранить условия");
  return null;
}

export async function suggestWorks(
  specializationId: number,
  query: string,
  signal?: AbortSignal,
): Promise<WorkSuggestion[]> {
  const params = new URLSearchParams({
    specialization_id: String(specializationId),
    q: query,
  });
  const response = await apiFetch(`${WORKS_URL}/suggest?${params}`, { signal });
  if (!response || !response.ok) return [];
  const data = await response.json().catch(() => null);
  return Array.isArray(data) ? (data as WorkSuggestion[]) : [];
}
