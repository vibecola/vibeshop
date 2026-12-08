/**
 * Поиск глазами приложения — типы и запросы админского экрана.
 *
 * Источник: `POST /api/search` в api-server (`app/routers/search_multi.py`,
 * контракт — `docs/mobile-search-api.md`, товарная ветка —
 * `docs/mobile-products-search-api.md`). Это та же ручка, в которую ходит
 * приложение: публичная, без подписи, с лимитом 120 запросов в минуту с
 * адреса. Прокси нет, поэтому ответ и коды ошибок (422, 429) здесь ровно те,
 * что увидит приложение. Отдельной ручки поиска товаров нет: товары — ветка
 * `collection: "products"` того же запроса, и `searchProducts` ниже шлёт её
 * одну.
 *
 * Тело повторяет `ProductSearchRequest` из `app/models/product_search.py`
 * руками. Сервер отвечает 422 на любое лишнее поле, поэтому пустые фильтры не
 * отправляются вовсе, а не уходят `null`-ом там, где модель его не ждёт.
 *
 * Документ товара — это документ коллекции `products` как есть
 * (`product_to_doc` в `app/typesense/indexer.py`). Модели у него на сервере
 * нет, и здесь описаны только поля, которые экран рисует. Необязательные в
 * индексе поля (в документе их может не быть вовсе) помечены `?`.
 *
 * Клиентский модуль: всё ходит через `apiFetch` браузера.
 */

import { apiFetch } from "./auth-client";

export const SEARCH_SORTS = [
  { value: "relevance", label: "Рекомендуем" },
  { value: "newest", label: "Новые" },
  { value: "price_asc", label: "Дешевле" },
  { value: "price_desc", label: "Дороже" },
] as const;

export type SearchSort = (typeof SEARCH_SORTS)[number]["value"];

/** 51 — на единицу больше потолка ручки: чтобы посмотреть на её 422. */
export const SEARCH_PER_PAGE = [10, 20, 50, 51] as const;

export type SearchAttributeFilter =
  | { field: string; values: string[] }
  | { field: string; min?: number; max?: number };

export type SearchBody = {
  q?: string;
  city_id?: number;
  category_ids?: number[];
  category_names?: string[];
  brands?: string[];
  attributes?: SearchAttributeFilter[];
  facet_attributes?: string[];
  min_price?: number;
  max_price?: number;
  discount?: boolean;
  is_custom?: boolean;
  sort: SearchSort;
  facets: boolean;
  page: number;
  per_page: number;
};

export type SearchProduct = {
  id: string;
  name: string;
  price: number;
  old_price?: number;
  has_discount: boolean;
  unit?: string;
  in_stock: boolean;
  quantity?: number;
  is_custom: boolean;
  is_nationwide: boolean;
  category_id: number;
  category_name: string;
  brand?: string;
  sku?: string;
  company_id?: number;
  company_name?: string;
  /** Есть только у компаний из списка приоритетов: им блок в 8 товаров. */
  company_priority_rank?: number;
  image_thumbnail?: string;
  /** Unix-время в секундах. */
  created_at: number;
  [field: string]: unknown;
};

export type FacetCount = { value: string; count: number };

export type Facet = {
  field_name: string;
  counts: FacetCount[];
  stats?: { min?: number; max?: number };
};

export type SearchPage = {
  found: number;
  page: number;
  per_page: number;
  products: SearchProduct[];
  /** `null` — фасеты не спрашивали (`facets: false`). */
  facets: Facet[] | null;
};

export type SearchResult =
  | { ok: true; status: number; page: SearchPage }
  /** `status: null` — до сервера не дошли. */
  | { ok: false; status: number | null; detail: string };

/**
 * Текст ошибки из ответа. У 422 FastAPI `detail` — массив нарушений, а не
 * строка; поле нарушения печатается рядом, иначе «Input should be…» не
 * говорит, о каком поле речь.
 */
function detailOf(body: unknown, fallback: string): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const lines = detail
      .map((row) => {
        const { msg, loc } = (row ?? {}) as { msg?: unknown; loc?: unknown };
        if (typeof msg !== "string") return null;
        const field = Array.isArray(loc) ? loc.filter((part) => part !== "body").join(".") : "";
        return field ? `${field}: ${msg}` : msg;
      })
      .filter((line): line is string => line !== null);
    return lines.join("; ") || fallback;
  }
  return fallback;
}

export async function searchProducts(body: SearchBody, signal?: AbortSignal): Promise<SearchResult> {
  const result = await searchAll([{ collection: "products", ...body }], signal);
  if (!result.ok) return result;
  const branch = result.results[0];
  if (!branch) return { ok: false, status: result.status, detail: "В ответе нет товарной ветки." };
  // Запрос целиком удался (200), а ветка — нет: её код и текст лежат на её месте.
  if (!branch.ok) return { ok: false, status: branch.code, detail: branch.error };
  return {
    ok: true,
    status: result.status,
    page: {
      found: branch.found,
      page: body.page,
      per_page: body.per_page,
      products: branch.hits.map((hit) => hit.document as SearchProduct),
      facets: branch.facets,
    },
  };
}

/* ─── Общий поиск: POST /api/search ──────────────────────────────────────────
 *
 * Тело — список веток, как у `multi_search` Typesense; ответ — `results` в
 * том же порядке. Ветка `products` — это `SearchBody` выше плюс `collection`;
 * остальные — параметры Typesense по списку (лишний ключ — 422 на весь
 * запрос). Ветка, которая не удалась, приходит на своём месте как
 * `{code: 503, error}` при общем 200 — поэтому ошибка здесь бывает двух
 * уровней: всего запроса (`MultiResult.ok === false`) и одной ветки.
 */

export type ProductsBranch = SearchBody & { collection: "products" };

export type TypesenseBranch = {
  collection: "companies" | "specialists" | "projects";
  preset?: string;
  q: string;
  /** Только у компаний: город или вся Россия — условие собирает сервер. */
  city_id?: number;
  filter_by?: string;
  sort_by?: string;
  facet_by?: string;
  max_facet_values?: number;
  include_fields?: string;
  page: number;
  per_page: number;
};

export type SearchBranch = ProductsBranch | TypesenseBranch;

export const SEARCH_PRESETS = {
  companies: "mobile_search_companies",
  specialists: "mobile_search_experts",
  projects: "mobile_search_projects",
} as const;

export type SearchCompany = {
  id: string;
  name: string;
  description?: string;
  logo_thumbnail?: string;
  is_verified: boolean;
  is_nationwide: boolean;
  city_ids?: number[];
  priority_rank?: number;
  created_at: number;
  [field: string]: unknown;
};

export type SearchSpecialist = {
  id: string;
  full_name: string;
  role: string;
  experience_years: number;
  projects_count: number;
  specializations: string[];
  about?: string;
  company_name?: string;
  avatar_thumbnail?: string;
  is_nationwide: boolean;
  city_ids?: number[];
  priority_rank?: number;
  [field: string]: unknown;
};

export type SearchProject = {
  id: string;
  name: string;
  type: string;
  is_idea: boolean;
  description?: string;
  specialist_name?: string;
  specialist_id?: number;
  /** Интерьер, собранный в админке: специалиста у него нет. */
  created_by_admin?: boolean;
  thumbnail_url?: string;
  product_count?: number;
  created_at: number;
  [field: string]: unknown;
};

/** Что совпало с запросом. Есть только у веток, пересланных в Typesense как есть. */
export type Highlight = { field: string; snippet?: string; snippets?: string[] };

/** Товар компании, найденный запросом: почему компания в выдаче. */
export type MatchedProduct = { id: string; name: string; image_thumbnail?: string; company_id: number };

export type BranchHit = {
  document: Record<string, unknown>;
  highlights?: Highlight[];
  /** Только у компаний: до трёх найденных товаров и сколько их всего. */
  matched_products?: MatchedProduct[];
  matched_count?: number;
};

export type BranchResult =
  | { ok: true; found: number; hits: BranchHit[]; facets: Facet[] | null }
  | { ok: false; code: number; error: string };

export type MultiResult =
  | { ok: true; status: number; results: BranchResult[] }
  | { ok: false; status: number | null; detail: string };

function branchResult(raw: unknown): BranchResult {
  const data = (raw ?? {}) as {
    code?: unknown;
    error?: unknown;
    found?: unknown;
    hits?: unknown;
    facet_counts?: unknown;
  };
  if (typeof data.error === "string") {
    return { ok: false, code: typeof data.code === "number" ? data.code : 0, error: data.error };
  }
  const hits = Array.isArray(data.hits) ? data.hits : [];
  return {
    ok: true,
    found: typeof data.found === "number" ? data.found : 0,
    hits: hits.filter((hit): hit is BranchHit => Boolean((hit as BranchHit | null)?.document)),
    facets: Array.isArray(data.facet_counts) ? (data.facet_counts as Facet[]) : null,
  };
}

export async function searchAll(searches: SearchBranch[], signal?: AbortSignal): Promise<MultiResult> {
  const response = await apiFetch("/api/search", { method: "POST", body: { searches }, signal });
  if (!response) {
    return { ok: false, status: null, detail: "Не удалось связаться с сервером." };
  }
  const data = (await response.json().catch(() => null)) as { results?: unknown } | null;
  if (!response.ok) {
    return {
      ok: false,
      status: response.status,
      detail: detailOf(data, response.statusText || "Поиск не ответил."),
    };
  }
  const results = Array.isArray(data?.results) ? data.results : [];
  return { ok: true, status: response.status, results: results.map(branchResult) };
}

/** Город приложения для специалистов: свои и работающие по всей России. */
export function specialistsCityFilter(cityId: string): string | undefined {
  return cityId ? `(city_ids:=[${Number(cityId)}] || is_nationwide:true)` : undefined;
}
