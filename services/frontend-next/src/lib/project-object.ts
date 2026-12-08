/**
 * Сведения об объекте проекта: город, ЖК, площадь, комнаты, тип, статус
 * («паутина», этап 0).
 *
 * Из них сайт собирает подборки «дизайн квартир в ЖК …» и «… в городе». Город
 * объекта — не город автора: дизайнер из Ростова делает объекты и в Краснодаре.
 * Все поля необязательны. В PATCH уходят всегда, null стирает значение.
 */

import { apiFetch } from "./auth-client";

export const OBJECT_TYPES = [
  { value: "apartment", label: "Квартира" },
  { value: "house", label: "Дом" },
  { value: "commercial", label: "Коммерческое помещение" },
  { value: "other", label: "Другое" },
] as const;

export const REALIZATIONS = [
  { value: "realized", label: "Реализован" },
  { value: "concept", label: "Только проект" },
] as const;

export type ObjectType = (typeof OBJECT_TYPES)[number]["value"];
export type Realization = (typeof REALIZATIONS)[number]["value"];

export type PlaceRef = { id: number; name: string };

/** Поля объекта в ответе GET проекта. */
export type ProjectObjectDetail = {
  object_city?: PlaceRef | null;
  residential_complex?: PlaceRef | null;
  area_m2?: number | null;
  rooms_count?: number | null;
  object_type?: ObjectType | null;
  realization?: Realization | null;
};

/** Поля объекта в теле POST/PATCH. */
export type ProjectObjectPayload = {
  object_city_id: number | null;
  residential_complex_id: number | null;
  area_m2: number | null;
  rooms_count: number | null;
  object_type: ObjectType | null;
  realization: Realization | null;
};

/** Поля объекта в форме. Числа — строками: так их набирают. */
export type ProjectObjectForm = {
  cityId: number | null;
  complexId: number | null;
  area: string;
  rooms: string;
  objectType: ObjectType | "";
  realization: Realization | "";
};

export const AREA_MAX = 100000;
export const ROOMS_MAX = 50;

export function emptyObjectForm(): ProjectObjectForm {
  return { cityId: null, complexId: null, area: "", rooms: "", objectType: "", realization: "" };
}

export function objectFormFromProject(project: ProjectObjectDetail): ProjectObjectForm {
  return {
    cityId: project.object_city?.id ?? null,
    complexId: project.residential_complex?.id ?? null,
    area: project.area_m2 != null ? String(project.area_m2).replace(".", ",") : "",
    rooms: project.rooms_count != null ? String(project.rooms_count) : "",
    objectType: project.object_type ?? "",
    realization: project.realization ?? "",
  };
}

/** «72,5» → 72.5; пусто или не число → null. Запятая — как её набирают в России. */
export function parseArea(raw: string): number | null {
  const value = Number(raw.trim().replace(/\s/g, "").replace(",", "."));
  if (!raw.trim() || !Number.isFinite(value) || value <= 0) return null;
  return Math.round(value * 10) / 10;
}

export function parseRooms(raw: string): number | null {
  if (!raw.trim()) return null;
  const value = Number(raw.trim());
  return Number.isInteger(value) && value >= 0 ? value : null;
}

/** Текст ошибки поля или null. Пустое поле — не ошибка: всё необязательно. */
export function objectFieldError(form: ProjectObjectForm): { field: "area" | "rooms"; message: string } | null {
  if (form.area.trim()) {
    const area = parseArea(form.area);
    if (area === null || area > AREA_MAX) {
      return { field: "area", message: "Площадь: число больше нуля, например 72,5" };
    }
  }
  if (form.rooms.trim()) {
    const rooms = parseRooms(form.rooms);
    if (rooms === null || rooms > ROOMS_MAX) {
      return { field: "rooms", message: `Комнат: целое число от 0 до ${ROOMS_MAX}. Студия: 0` };
    }
  }
  return null;
}

export function objectPayload(form: ProjectObjectForm): ProjectObjectPayload {
  return {
    object_city_id: form.cityId,
    residential_complex_id: form.complexId,
    area_m2: parseArea(form.area),
    rooms_count: parseRooms(form.rooms),
    object_type: form.objectType || null,
    realization: form.realization || null,
  };
}

export function sameObject(a: ProjectObjectForm, b: ProjectObjectForm): boolean {
  return (
    a.cityId === b.cityId &&
    a.complexId === b.complexId &&
    a.area.trim() === b.area.trim() &&
    a.rooms.trim() === b.rooms.trim() &&
    a.objectType === b.objectType &&
    a.realization === b.realization
  );
}

/** Активные ЖК города для выбора. Пустой список и при ошибке: поле необязательное. */
export async function loadComplexes(cityId: number): Promise<PlaceRef[]> {
  const response = await apiFetch(`/api/residential-complexes/?city_id=${cityId}`);
  if (!response || !response.ok) return [];
  const data = (await response.json().catch(() => null)) as PlaceRef[] | null;
  return Array.isArray(data) ? data.map(({ id, name }) => ({ id, name })) : [];
}
