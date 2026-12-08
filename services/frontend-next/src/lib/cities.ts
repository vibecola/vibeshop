/**
 * Справочник городов — общий всем формам кабинета.
 *
 * Жил внутри `company-profile.ts`, пока города спрашивала одна форма. Со
 * второй — географией работы специалиста — выбор был такой: либо профиль
 * эксперта импортирует адрес ручки из файла с чужим именем, либо заводит
 * вторую копию тех же пяти строк. Адрес, записанный дважды, расходится ровно
 * тогда, когда его меняют: одна форма продолжает спрашивать по старому.
 *
 * `company-profile.ts` отдаёт `City` и `loadCities` реэкспортом — тем же
 * приёмом, каким аналитика берёт переехавший в `cabinet/` `useMainScrolled`.
 * Импорты девяти файлов из-за переезда трогать незачем.
 */

import { apiFetch } from "./auth-client";

export type City = { id: number; name: string };

export async function loadCities(): Promise<City[]> {
  const response = await apiFetch("/api/cities/");
  if (!response || !response.ok) return [];
  const data = (await response.json()) as { cities?: City[] };
  return data.cities ?? [];
}
