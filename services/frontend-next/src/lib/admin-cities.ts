/**
 * Справочник городов админки — типы, ручки и проверка формы.
 *
 * Рядом уже живёт `lib/cities.ts` — но он отвечает на другой вопрос. Формам
 * кабинета нужен список пар «id, название», чтобы выбрать город работы, и
 * `City` там ровно эти два поля. Админке нужна вся запись: регион, ключ ФИАС,
 * координаты центра и вес сортировки. Расширять общий `City` до семи полей
 * значило бы обещать девяти формам кабинета данные, которые им не нужны и
 * которые они всё равно не читают; поэтому админский тип свой, а адрес списка
 * общий с ним по строке.
 *
 * Пределы полей взяты из `app/models/cities.py` (`CityBase`), а не из старого
 * шаблона: название 100 символов, регион 120, широта и долгота в паре,
 * `fias_id` — UUID, вес не меньше нуля. Счётчик, обещающий больше, чем сервер
 * примет, кончается отказом 422 по-английски.
 *
 * Клиентский модуль: запросы идут через `apiFetch`, `next/headers` сюда не
 * импортируется.
 */

import { apiFetch, errorFrom } from "./auth-client";
import { readSuggested, type Suggested } from "./suggest";

/** Запись справочника — `CityResponse` api-server. */
export type AdminCity = {
  id: number;
  name: string;
  region: string | null;
  fias_id: string | null;
  /** Координаты центра. `null` — «не задавали», и это не ноль на экваторе. */
  lat: number | null;
  lon: number | null;
  sort_weight: number;
};

/** Тело запроса создания и правки — `CityCreate` api-server. */
export type CityPayload = {
  name: string;
  region: string | null;
  fias_id: string | null;
  lat: number | null;
  lon: number | null;
  sort_weight: number;
};

/** Подсказка DaData — `CitySuggestion` из `app/clients/dadata.py`. */
export type CitySuggestion = {
  name: string;
  /** Название с регионом: «Киров, Кировская обл». Различает тёзок. */
  label: string;
  region: string | null;
  fias_id: string | null;
  lat: number | null;
  lon: number | null;
};

export const CITY_NAME_MAX = 100;
/** DaData спрашивают от двух символов: короче ручка отвечает отказом валидации. */
export const CITY_SUGGEST_MIN = 2;

export async function fetchCities(): Promise<AdminCity[]> {
  const res = await apiFetch("/api/cities/");
  if (!res || !res.ok) throw new Error(await errorFrom(res, "Не удалось загрузить города."));
  const data = (await res.json()) as { cities?: AdminCity[] };
  return data.cities ?? [];
}

/**
 * Подсказки городов и причина, по которой их нет.
 *
 * Отказ нельзя показывать как «город не нашёлся»: это разные ответы, и второй
 * предлагает сохранить город без координат центра, чего при исчерпанном лимите
 * DaData делать не надо — подсказки вернутся сами (NEC-287).
 */
export async function suggestCities(
  query: string,
  signal?: AbortSignal,
): Promise<Suggested<CitySuggestion>> {
  const res = await apiFetch("/api/cities/suggest", {
    method: "POST",
    body: { q: query, count: 10 },
    signal,
  });
  return readSuggested<CitySuggestion>(res);
}

export async function createCity(payload: CityPayload): Promise<AdminCity> {
  const res = await apiFetch("/api/cities/", { method: "POST", body: payload });
  if (!res || !res.ok) throw new Error(await errorFrom(res, "Не удалось добавить город."));
  return (await res.json()) as AdminCity;
}

export async function updateCity(id: number, payload: CityPayload): Promise<AdminCity> {
  const res = await apiFetch(`/api/cities/${id}`, { method: "PUT", body: payload });
  if (!res || !res.ok) throw new Error(await errorFrom(res, "Не удалось сохранить город."));
  return (await res.json()) as AdminCity;
}

export async function deleteCity(id: number): Promise<void> {
  const res = await apiFetch(`/api/cities/${id}`, { method: "DELETE" });
  if (!res || !(res.ok || res.status === 204)) {
    throw new Error(await errorFrom(res, "Не удалось удалить город."));
  }
}

/** Черновик формы: всё строками, потому что так их держит `<input>`. */
export type CityDraft = {
  name: string;
  region: string;
  fiasId: string;
  lat: string;
  lon: string;
  sortWeight: string;
};

export const EMPTY_CITY_DRAFT: CityDraft = {
  name: "",
  region: "",
  fiasId: "",
  lat: "",
  lon: "",
  sortWeight: "0",
};

export function draftFromCity(city: AdminCity): CityDraft {
  return {
    name: city.name,
    region: city.region ?? "",
    fiasId: city.fias_id ?? "",
    lat: city.lat === null ? "" : String(city.lat),
    lon: city.lon === null ? "" : String(city.lon),
    sortWeight: String(city.sort_weight ?? 0),
  };
}

export function draftFromSuggestion(suggestion: CitySuggestion, sortWeight: string): CityDraft {
  return {
    name: suggestion.name,
    region: suggestion.region ?? "",
    fiasId: suggestion.fias_id ?? "",
    lat: suggestion.lat === null ? "" : String(suggestion.lat),
    lon: suggestion.lon === null ? "" : String(suggestion.lon),
    sortWeight,
  };
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * Черновик в тело запроса, или текст ошибки.
 *
 * Проверки повторяют `CityBase`, а не изобретают свои: координаты только парой,
 * широта от -90 до 90, долгота от -180 до 180, вес не меньше нуля. Смысл в том,
 * чтобы человек прочитал причину по-русски рядом с полем, а не получил
 * английский `detail` из pydantic.
 */
export function buildCityPayload(
  draft: CityDraft,
): { payload: CityPayload } | { error: string } {
  const name = draft.name.trim();
  if (!name) return { error: "Введите название города." };
  if (name.length > CITY_NAME_MAX) {
    return { error: `Название длиннее ${CITY_NAME_MAX} символов сервер не примет.` };
  }

  const lat = draft.lat.trim();
  const lon = draft.lon.trim();
  if ((lat === "") !== (lon === "")) {
    return { error: "Широта и долгота задаются вместе." };
  }

  let latNum: number | null = null;
  let lonNum: number | null = null;
  if (lat !== "") {
    latNum = Number(lat);
    lonNum = Number(lon);
    if (!Number.isFinite(latNum) || latNum < -90 || latNum > 90) {
      return { error: "Широта должна быть от -90 до 90." };
    }
    if (!Number.isFinite(lonNum) || lonNum < -180 || lonNum > 180) {
      return { error: "Долгота должна быть от -180 до 180." };
    }
  }

  const fias = draft.fiasId.trim();
  if (fias && !UUID.test(fias)) return { error: "Ключ ФИАС должен быть UUID." };

  const weightText = draft.sortWeight.trim();
  const weight = weightText === "" ? 0 : Number(weightText);
  if (!Number.isInteger(weight) || weight < 0) {
    return { error: "Вес сортировки: целое число, ноль или больше." };
  }

  return {
    payload: {
      name,
      region: draft.region.trim() || null,
      fias_id: fias || null,
      lat: latNum,
      lon: lonNum,
      sort_weight: weight,
    },
  };
}

/**
 * Тот же город уже в списке.
 *
 * Сервер такое тоже ловит (`UniqueViolationError` → 409), но отвечает про
 * ограничение базы. Здесь ответ называет запись: у тёзок «Киров» отличается
 * ровно регионом, и без него сообщение «такой город уже есть» непонятно.
 */
export function findDuplicate(
  cities: AdminCity[],
  payload: CityPayload,
  editingId: number | null,
): AdminCity | null {
  const name = payload.name.trim().toLowerCase();
  return (
    cities.find(
      (city) =>
        city.id !== editingId &&
        ((payload.fias_id && city.fias_id && city.fias_id === payload.fias_id) ||
          city.name.trim().toLowerCase() === name),
    ) ?? null
  );
}

/** Название с регионом: «Киров (Кировская обл)». */
export function cityLabel(city: AdminCity): string {
  return city.region ? `${city.name} (${city.region})` : city.name;
}
