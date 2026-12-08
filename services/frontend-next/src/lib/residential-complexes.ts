/** Справочник ЖК для админки. Публичный список для форм — в `project-object.ts`. */

import { apiFetch, errorFrom } from "./auth-client";

export type ResidentialComplex = {
  id: number;
  city_id: number;
  name: string;
  is_active: boolean;
};

type Result<T> = { ok: true; value: T } | { ok: false; error: string };

export async function loadAllComplexes(cityId: number): Promise<Result<ResidentialComplex[]>> {
  const response = await apiFetch(`/api/residential-complexes/admin?city_id=${cityId}`);
  if (!response || !response.ok) {
    return { ok: false, error: await errorFrom(response, "Не удалось загрузить список ЖК") };
  }
  const data = (await response.json().catch(() => null)) as ResidentialComplex[] | null;
  return Array.isArray(data)
    ? { ok: true, value: data }
    : { ok: false, error: "Не удалось загрузить список ЖК" };
}

export async function createComplex(
  cityId: number,
  name: string,
): Promise<Result<ResidentialComplex>> {
  const response = await apiFetch("/api/residential-complexes/", {
    method: "POST",
    body: { city_id: cityId, name },
  });
  if (!response || !response.ok) {
    return { ok: false, error: await errorFrom(response, "Не удалось добавить ЖК") };
  }
  return { ok: true, value: (await response.json()) as ResidentialComplex };
}

export async function updateComplex(
  id: number,
  patch: { name?: string; is_active?: boolean },
): Promise<Result<ResidentialComplex>> {
  const response = await apiFetch(`/api/residential-complexes/${id}`, {
    method: "PATCH",
    body: patch,
  });
  if (!response || !response.ok) {
    return { ok: false, error: await errorFrom(response, "Не удалось сохранить ЖК") };
  }
  return { ok: true, value: (await response.json()) as ResidentialComplex };
}
