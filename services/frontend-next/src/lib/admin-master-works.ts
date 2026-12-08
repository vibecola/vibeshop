/**
 * Словарь работ мастеров — типы и ручки экрана `/admin/master-works`.
 *
 * В словаре лежат и работы (канон), и формулировки, которые мастера вписали в
 * прайс своими словами (`is_canonical: false`). Формулировка видна на профиле
 * мастера и находится поиском сразу; здесь решают, что с ней делать дальше:
 * принять в словарь, свести к уже существующей работе или удалить.
 *
 * Типы держатся в синхроне с `app/models/master_works.py` (`AdminMasterWork*`).
 * Подписи единиц приезжают с сервера.
 *
 * Клиентский модуль.
 */

import { apiFetch, errorFrom } from "./auth-client";

export type AdminWork = {
  id: number;
  specialization_id: number;
  name: string;
  unit: string;
  unit_label: string;
  aliases: string[];
  is_canonical: boolean;
  typical_price_from: number | null;
  typical_price_to: number | null;
  sort_order: number;
  /** Сколько мастеров держат работу в прайсе. */
  masters_count: number;
  /** Кто написал формулировку. */
  suggested_by_name: string | null;
};

export type AdminWorksData = {
  works: AdminWork[];
  specializations: { id: number; name: string }[];
  units: { value: string; label: string }[];
};

/** `WORK_NAME_MAX`, `ALIAS_MAX`, `MAX_ALIASES`, `PRICE_MAX` на сервере. */
export const WORK_NAME_MAX = 200;
export const ALIAS_MAX = 200;
export const MAX_ALIASES = 40;
export const PRICE_MAX = 10_000_000;

const BASE = "/api/admin/master-works";

export async function fetchAdminWorks(): Promise<AdminWorksData> {
  const res = await apiFetch(BASE);
  if (!res || !res.ok) throw new Error(await errorFrom(res, "Не удалось загрузить словарь работ."));
  return (await res.json()) as AdminWorksData;
}

export type WorkPayload = {
  specialization_id: number;
  name: string;
  unit: string;
  aliases: string[];
  typical_price_from: number | null;
  typical_price_to: number | null;
  sort_order: number;
};

export async function createAdminWork(payload: WorkPayload): Promise<AdminWork> {
  const res = await apiFetch(BASE, { method: "POST", body: payload });
  if (!res || !res.ok) throw new Error(await errorFrom(res, "Не удалось добавить работу."));
  return (await res.json()) as AdminWork;
}

export async function updateAdminWork(
  id: number,
  payload: WorkPayload & { is_canonical?: true },
): Promise<AdminWork> {
  const res = await apiFetch(`${BASE}/${id}`, { method: "PATCH", body: payload });
  if (!res || !res.ok) throw new Error(await errorFrom(res, "Не удалось сохранить работу."));
  return (await res.json()) as AdminWork;
}

type Change = { ok: boolean; affected_masters: number };

export async function deleteAdminWork(id: number): Promise<Change> {
  const res = await apiFetch(`${BASE}/${id}`, { method: "DELETE" });
  if (!res || !res.ok) throw new Error(await errorFrom(res, "Не удалось удалить работу."));
  return (await res.json()) as Change;
}

export async function mergeAdminWork(id: number, intoId: number): Promise<Change> {
  const res = await apiFetch(`${BASE}/${id}/merge`, { method: "POST", body: { into_id: intoId } });
  if (!res || !res.ok) throw new Error(await errorFrom(res, "Не удалось свести работы."));
  return (await res.json()) as Change;
}

// ─── Форма ─────────────────────────────────────────────────────

export type WorkDraft = {
  specializationId: number | null;
  name: string;
  unit: string;
  /** По одному на строку: так их читают и правят глазами. */
  aliases: string;
  typicalFrom: string;
  typicalTo: string;
  sortOrder: string;
};

export function emptyDraft(specializationId: number | null, unit: string): WorkDraft {
  return {
    specializationId,
    name: "",
    unit,
    aliases: "",
    typicalFrom: "",
    typicalTo: "",
    sortOrder: "0",
  };
}

export function draftFromWork(work: AdminWork): WorkDraft {
  return {
    specializationId: work.specialization_id,
    name: work.name,
    unit: work.unit,
    aliases: work.aliases.join("\n"),
    typicalFrom: work.typical_price_from === null ? "" : String(work.typical_price_from),
    typicalTo: work.typical_price_to === null ? "" : String(work.typical_price_to),
    sortOrder: String(work.sort_order),
  };
}

export function onlyDigits(value: string): string {
  return value.replace(/\D+/g, "").slice(0, 8);
}

export function aliasLines(text: string): string[] {
  return text
    .split("\n")
    .map((line) => line.trim().replace(/\s+/g, " "))
    .filter(Boolean);
}

export function buildWorkPayload(draft: WorkDraft): { payload: WorkPayload } | { error: string } {
  const name = draft.name.trim().replace(/\s+/g, " ");
  if (name.length < 2) return { error: "Введите название работы." };
  if (name.length > WORK_NAME_MAX) {
    return { error: `Название длиннее ${WORK_NAME_MAX} символов сервер не примет.` };
  }
  if (!draft.specializationId) return { error: "Выберите специализацию." };
  if (!draft.unit) return { error: "Выберите, за что цена." };

  const aliases = aliasLines(draft.aliases);
  if (aliases.length > MAX_ALIASES) return { error: `Не больше ${MAX_ALIASES} алиасов.` };
  if (aliases.some((alias) => alias.length > ALIAS_MAX)) {
    return { error: `Алиас длиннее ${ALIAS_MAX} символов сервер не примет.` };
  }

  const from = draft.typicalFrom ? Number.parseInt(draft.typicalFrom, 10) : null;
  const to = draft.typicalTo ? Number.parseInt(draft.typicalTo, 10) : null;
  if (to !== null && from === null) return { error: "Укажите типичную цену «от»." };
  if (from !== null && to !== null && to < from) return { error: "Типичная цена «до» меньше «от»." };
  if ((from ?? 0) > PRICE_MAX || (to ?? 0) > PRICE_MAX) return { error: "Слишком большая цена." };

  return {
    payload: {
      specialization_id: draft.specializationId,
      name,
      unit: draft.unit,
      aliases,
      typical_price_from: from,
      typical_price_to: to,
      sort_order: draft.sortOrder ? Number.parseInt(draft.sortOrder, 10) : 0,
    },
  };
}

const RUB = new Intl.NumberFormat("ru-RU");

export function typicalText(work: AdminWork): string {
  if (work.typical_price_from === null) return "";
  return work.typical_price_to !== null && work.typical_price_to !== work.typical_price_from
    ? `обычно ${RUB.format(work.typical_price_from)}–${RUB.format(work.typical_price_to)} ₽`
    : `обычно от ${RUB.format(work.typical_price_from)} ₽`;
}

/** Поиск по названию и алиасам, без различия регистра и ё/е. */
export function workMatches(work: AdminWork, query: string): boolean {
  const key = (value: string) => value.toLowerCase().replace(/ё/g, "е");
  const needle = key(query.trim());
  if (!needle) return true;
  return key(work.name).includes(needle) || work.aliases.some((alias) => key(alias).includes(needle));
}
