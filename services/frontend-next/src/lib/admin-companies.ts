/**
 * Список компаний для админки — порт admin_static/js/admin-companies.js.
 *
 * Данные берутся из Typesense по админскому ключу, а не из api-server: своего
 * list-эндпоинта у компаний нет, и заводить его незачем — выборку, поиск по
 * названию и сортировку держит поиск.
 */

import { fetchOwnerIds, typesenseSearch } from "./typesense";

export const PAGE_SIZE = 12;

/**
 * Документ коллекции `companies` — ровно то, что кладёт `company_to_doc` в
 * api-server/app/typesense/indexer.py.
 *
 * Полей `cities` (именами) и `product_count` там нет и никогда не было: старый
 * admin-companies.js их читал, всегда получал `undefined` и молча рисовал
 * карточку без города и без счётчика товаров. Мёртвые ветки не переносим —
 * география собирается из `city_ids`, которые в документе действительно есть.
 */
export type CompanyDoc = {
  /** Typesense хранит id строкой, в ссылке он нужен как есть. */
  id: string;
  name: string;
  description?: string;
  logo_thumbnail?: string;
  is_verified: boolean;
  is_nationwide: boolean;
  is_public?: boolean;
  city_ids?: number[];
  /** Unix-секунды. */
  created_at?: number;
};

export type StatusFilter = "all" | "verified" | "unverified" | "no-products";
export type SortOrder = "newest" | "oldest";

export type CompaniesQuery = {
  search: string;
  status: StatusFilter;
  sort: SortOrder;
  page: number;
};

export const EMPTY_QUERY: CompaniesQuery = {
  search: "",
  status: "all",
  sort: "newest",
  page: 1,
};

export type CompaniesResult = {
  companies: CompanyDoc[];
  found: number;
  totalPages: number;
};

/**
 * Одна страница выдачи.
 *
 * Фоллбэк без `sort_by` повторяет оригинал: `created_at` появился в схеме
 * коллекции позже неё самой, и на не пересозданном индексе сортировка по нему
 * — ошибка запроса, а не пустая выдача. Показать список без сортировки лучше,
 * чем экран «не удалось загрузить».
 */
export async function searchCompanies(query: CompaniesQuery): Promise<CompaniesResult> {
  const filters: string[] = [];
  if (query.status === "verified") filters.push("is_verified:true");
  if (query.status === "unverified" || query.status === "no-products") {
    const withProducts = await fetchOwnerIds("products", "company_id");
    if (query.status === "unverified") {
      // Очередь модерации: проверять есть что, только когда завели товары.
      // Компаний с товарами нет — очередь пуста, и `id:[]` Typesense не примет.
      if (!withProducts.length) return { companies: [], found: 0, totalPages: 1 };
      filters.push("is_verified:false", `id:[${withProducts.join(",")}]`);
    } else if (withProducts.length) {
      // Пустой набор значит «товаров нет ни у кого», фильтр тогда не нужен.
      filters.push(`id:!=[${withProducts.join(",")}]`);
    }
  }

  const params = {
    collection: "companies",
    q: query.search || "*",
    query_by: "name",
    per_page: PAGE_SIZE,
    page: query.page,
    sort_by: `created_at:${query.sort === "oldest" ? "asc" : "desc"}`,
    ...(filters.length ? { filter_by: filters.join(" && ") } : {}),
  };

  let result = await typesenseSearch<CompanyDoc>(params, "admin");

  if (result.error?.includes("created_at")) {
    const { sort_by: _dropped, ...withoutSort } = params;
    result = await typesenseSearch<CompanyDoc>(withoutSort, "admin");
  }

  if (result.error) throw new Error(result.error);

  const found = result.found ?? 0;
  return {
    companies: (result.hits ?? []).map((hit) => hit.document),
    found,
    totalPages: Math.max(1, Math.ceil(found / PAGE_SIZE)),
  };
}

/** «21.08.2026». Пустая строка, когда даты нет: прочерк в углу карточки — шум. */
export function formatDocDate(value: number | undefined): string {
  if (!value) return "";
  const date = new Date(value * 1000);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleDateString("ru-RU", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
  });
}

export function pluralCities(count: number): string {
  const mod10 = count % 10;
  const mod100 = count % 100;
  if (mod10 === 1 && mod100 !== 11) return `${count} город`;
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 10 || mod100 >= 20)) return `${count} города`;
  return `${count} городов`;
}
