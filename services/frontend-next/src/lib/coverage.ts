import { INTERNAL_API_BASE_URL } from "./env";
import { serverMultiSearch } from "./search-server";

/**
 * «Где работает и сколько стоит» для страниц функций (`/features*`).
 *
 * ИИ-ассистент, которого просят посоветовать сервис для ремонта, первым делом
 * спрашивает «работает ли это в моём городе» и «сколько стоит». Без ответа он
 * либо промолчит о сервисе, либо пообещает человеку то, чего нет. Поэтому
 * страница функции говорит это числами: где каталог и специалисты, сколько
 * товаров доступно во всех городах, сколько стоит генерация.
 *
 * Всё считается из живых данных — те же индексы поиска, что у главной
 * (`home-stats.ts`), и публичная цена генерации — и пересчитывается вместе со
 * страницей раз в час. Чего не удалось узнать, того на странице нет: «0
 * товаров» или устаревшая цена хуже пустого места.
 */

const FETCH_TIMEOUT_MS = 5000;
/** Городов в строке «Где работает». Дальше хвост из единиц, он не помогает. */
const TOP_CITIES = 6;

export type CityCoverage = { name: string; products: number; companies: number; specialists: number };

export type Coverage = {
  products: number;
  /** Товары, которые продаются во всех городах (`is_nationwide`). */
  nationwideProducts: number;
  companies: number;
  experts: number;
  masters: number;
  /**
   * Города по убыванию компаний и специалистов, не больше `TOP_CITIES`. Не по
   * товарам: город с одной компанией и большим каталогом для человека слабее
   * города с пятью компаниями и мастерами.
   */
  cities: CityCoverage[];
};

type Facet = { field_name?: string; counts?: Array<{ value: string; count: number }> };
type Result = { found?: number; facet_counts?: Facet[] };

function facet(result: Result, field: string): Map<string, number> {
  const counts = result.facet_counts?.find((item) => item.field_name === field)?.counts ?? [];
  return new Map(counts.map((item) => [item.value, item.count]));
}

async function cityNames(): Promise<Map<string, string> | null> {
  try {
    const response = await fetch(`${INTERNAL_API_BASE_URL}/api/v1/cities/`, {
      signal: AbortSignal.timeout(FETCH_TIMEOUT_MS),
    });
    if (!response.ok) return null;
    const data = (await response.json()) as { cities?: Array<{ id: number; name: string }> };
    if (!Array.isArray(data.cities)) return null;
    return new Map(data.cities.map((city) => [String(city.id), city.name]));
  } catch {
    return null;
  }
}

export async function getCoverage(): Promise<Coverage | null> {
  try {
    const [results, names] = await Promise.all([
      serverMultiSearch(
        "/api/search/key/widget",
        [
          { collection: "products", q: "*", per_page: 0, facet_by: "city_ids,is_nationwide", max_facet_values: 30 },
          { collection: "companies", q: "*", per_page: 0, facet_by: "city_ids", max_facet_values: 30 },
          { collection: "specialists", q: "*", per_page: 0, facet_by: "city_ids,role", max_facet_values: 30 },
        ],
        FETCH_TIMEOUT_MS,
      ),
      cityNames(),
    ]);
    if (!results || !names) return null;
    const [products, companies, specialists] = results as Result[];

    const productCities = facet(products, "city_ids");
    const companyCities = facet(companies, "city_ids");
    const specialistCities = facet(specialists, "city_ids");
    const roles = facet(specialists, "role");

    const ids = new Set([...companyCities.keys(), ...specialistCities.keys()]);
    const cities = [...ids]
      .map((id) => ({
        name: names.get(id) ?? "",
        products: productCities.get(id) ?? 0,
        companies: companyCities.get(id) ?? 0,
        specialists: specialistCities.get(id) ?? 0,
      }))
      .filter((city) => city.name)
      .sort(
        (a, b) =>
          b.companies + b.specialists - (a.companies + a.specialists) || b.products - a.products,
      )
      .slice(0, TOP_CITIES);

    const coverage: Coverage = {
      products: products.found ?? 0,
      nationwideProducts: facet(products, "is_nationwide").get("true") ?? 0,
      companies: companies.found ?? 0,
      experts: roles.get("expert") ?? 0,
      masters: roles.get("master") ?? 0,
      cities,
    };
    return coverage.products > 0 && cities.length > 0 ? coverage : null;
  } catch {
    return null;
  }
}

/**
 * Цена одной ИИ-генерации в рублях. Эндпоинт публичный и отвечает в копейках
 * (`{"price": 5000}`), тот же, что видит приложение перед запуском.
 */
export async function getGenerationPriceRub(): Promise<number | null> {
  try {
    const response = await fetch(`${INTERNAL_API_BASE_URL}/api/v1/mobile/photo-generation/price`, {
      signal: AbortSignal.timeout(FETCH_TIMEOUT_MS),
    });
    if (!response.ok) return null;
    const data = (await response.json()) as { price?: unknown };
    return typeof data.price === "number" && data.price > 0 ? Math.round(data.price / 100) : null;
  } catch {
    return null;
  }
}

/** Склонение по числу: 1 компания, 2 компании, 5 компаний. */
export function plural(count: number, one: string, few: string, many: string): string {
  const mod10 = count % 10;
  const mod100 = count % 100;
  if (mod10 === 1 && mod100 !== 11) return one;
  if (mod10 >= 2 && mod10 <= 4 && !(mod100 >= 12 && mod100 <= 14)) return few;
  return many;
}

/** «5 компаний», «1 специалист». */
export function counted(count: number, one: string, few: string, many: string): string {
  return `${count} ${plural(count, one, few, many)}`;
}

/** 19031 → «19 000+», 550 → «550». Как на главной: вниз до сотен с плюсом. */
export function roughCount(count: number): string {
  if (count < 1000) return String(count);
  return `${(Math.floor(count / 100) * 100).toString().replace(/\B(?=(\d{3})+(?!\d))/g, " ")}+`;
}

/**
 * «26 300+ товаров», «550 товаров», «1 товар». Склоняется по показанному числу,
 * а не по точному: 26 354 → «26 300+ товаров», а не «товара».
 */
export function roughCounted(count: number, one: string, few: string, many: string): string {
  const shown = count < 1000 ? count : Math.floor(count / 100) * 100;
  return `${roughCount(count)} ${plural(shown, one, few, many)}`;
}
