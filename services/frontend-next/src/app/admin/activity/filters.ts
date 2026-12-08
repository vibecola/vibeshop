/**
 * Отбор журнала живёт в адресе: на экран приходят ссылкой с карточки компании и
 * специалиста, и отфильтрованную ленту надо уметь переслать коллеге. Здесь
 * одно место, где адрес превращается в отбор и обратно.
 */

import type { ActivityFilters } from "@/lib/activity";
import {
  DEFAULT_PERIOD,
  isPeriod,
  periodRange,
  type PeriodKey,
} from "@/lib/activity-period";

export type FilterValue = string | number | string[] | null;
export type SetFilters = (patch: Record<string, FilterValue>) => void;

const NUMBER_KEYS = ["actor_user_id", "company_id", "specialist_id", "entity_id"] as const;
const STRING_KEYS = ["entity_type", "actor_kind", "source", "job_id"] as const;

/** Кого смотрят: владелец объекта или автор. Выбор одного снимает остальных. */
export const SUBJECT_KEYS = ["actor_user_id", "company_id", "specialist_id"] as const;

export type ScreenState = {
  filters: Omit<ActivityFilters, "date_from" | "date_to">;
  period: PeriodKey;
  from: string | null;
  to: string | null;
};

export function readState(query: string): ScreenState {
  const params = new URLSearchParams(query);
  const filters: Record<string, unknown> = {};
  for (const key of NUMBER_KEYS) {
    const value = Number(params.get(key));
    if (params.get(key) && Number.isFinite(value)) filters[key] = value;
  }
  // Номер задачи импорта — UUID: разобранный как число, он стал бы NaN и
  // молча выпал бы из отбора. Поэтому он в строковых.
  for (const key of STRING_KEYS) {
    const value = params.get(key);
    if (value) filters[key] = value;
  }
  const actions = (params.get("action") ?? "").split(",").filter(Boolean);
  if (actions.length) filters.action = actions;

  const period = params.get("period");
  return {
    filters: filters as ScreenState["filters"],
    period: isPeriod(period) ? period : DEFAULT_PERIOD,
    from: params.get("from"),
    to: params.get("to"),
  };
}

/** Отбор для ручек: адрес плюс границы периода. */
export function requestFilters(state: ScreenState): ActivityFilters {
  return { ...state.filters, ...periodRange(state.period, state.from, state.to) };
}

/** Новый адрес: поставить или снять значения, сохранив остальные. */
export function patchQuery(query: string, patch: Record<string, FilterValue>): string {
  const params = new URLSearchParams(query);
  for (const [key, value] of Object.entries(patch)) {
    if (value === null || value === "" || (Array.isArray(value) && value.length === 0)) {
      params.delete(key);
    } else {
      params.set(key, Array.isArray(value) ? value.join(",") : String(value));
    }
  }
  return params.toString();
}

/** Есть ли что сбрасывать: любое условие сверх периода по умолчанию. */
export function hasFilters(state: ScreenState): boolean {
  return Object.keys(state.filters).length > 0 || state.period !== DEFAULT_PERIOD;
}
