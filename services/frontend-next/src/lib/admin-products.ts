/**
 * Все товары площадки — выдача экрана `/admin/products`.
 *
 * Порт `admin_static/js/admin-all-products.js`. Данные берутся из Typesense по
 * админскому ключу: списочной ручки для товаров в api-server нет и не будет,
 * выборку и пагинацию держит поиск. Тот же способ, что у `/admin/companies`.
 *
 * Карточка товара описана в `lib/products.ts` (`ProductDoc`) и здесь только
 * дополняется полями, которые нужны админке и не нужны кабинету: чьё это и в
 * какой категории лежит. В кабинете компания у всех товаров одна, поэтому
 * `company_name` там не читают.
 */

import {
  typesenseMultiSearch,
  typesenseSearch,
  type SearchParams,
  type SearchResult,
} from "./typesense";
import type { ProductDoc } from "./products";

/**
 * Документ коллекции `products` глазами админки.
 *
 * Поля перечислены по `product_to_doc` в api-server: `company_id` кладётся
 * числом и только когда он есть, `company_name` и `category_name` строками.
 * `id` в Typesense всегда строка, и в ссылку он идёт как есть.
 */
export type AdminProductDoc = ProductDoc & {
  category_name?: string;
  company_name?: string;
  company_id?: number;
};

export const PAGE_SIZE = 18;

/**
 * `published` — на витрине, то есть правда видны покупателям. `hidden` —
 * опубликованы, но покупатели их не видят. Раньше обе группы лежали во
 * «Опубликованных», а плитка и карточка товара говорили разное (NEC-412).
 * Правило то же, что у плашки: `productShelf` в `lib/visibility.ts`.
 */
export type StatusFilter = "all" | "published" | "hidden" | "disabled";
export type SortOrder = "relevance" | "newest" | "oldest";

export type ProductsQuery = {
  search: string;
  status: StatusFilter;
  sort: SortOrder;
  page: number;
};

export const EMPTY_QUERY: ProductsQuery = {
  search: "",
  status: "all",
  sort: "relevance",
  page: 1,
};

export type ProductsResult = {
  products: AdminProductDoc[];
  found: number;
  totalPages: number;
};

/**
 * Одна страница выдачи.
 *
 * `query_by` и веса берутся пресетом, который правится в админке Typesense, а
 * не числами здесь: у пустого запроса ранжировать нечего, поэтому листинговый
 * пресет, а поисковый — только когда есть текст. Так же устроен публичный
 * каталог (`lib/interior-products.ts`).
 *
 * Три отката подряд — не перестраховка. Пресеты заводятся руками и на свежей
 * установке их нет; `search_text` и `created_at` появились в схеме коллекции
 * позже неё самой. В каждом из этих случаев Typesense отвечает ошибкой
 * запроса, а не пустой выдачей, и список без сортировки лучше экрана «не
 * удалось загрузить».
 */
export async function searchAllProducts(query: ProductsQuery): Promise<ProductsResult> {
  const filters: string[] = [];
  // `is_public` не знает про город, а лента приложения отсекает по нему:
  // компания без города и без всей России не попадает ни в один.
  if (query.status === "published") {
    filters.push("is_public:true && (is_nationwide:true || city_ids:>0)");
  }
  if (query.status === "hidden") {
    const noCity = await companiesWithoutCity();
    filters.push(
      noCity.length
        ? `is_published:true && (is_public:false || company_id:=[${noCity.join(",")}])`
        : "is_published:true && is_public:false",
    );
  }
  if (query.status === "disabled") filters.push("is_published:false");

  const base: SearchParams = {
    collection: "products",
    q: query.search || "*",
    per_page: PAGE_SIZE,
    page: query.page,
    ...(filters.length ? { filter_by: filters.join(" && ") } : {}),
    // «Релевантные» — это отсутствие `sort_by`: Typesense ранжирует сам.
    ...(query.sort === "relevance"
      ? {}
      : { sort_by: `created_at:${query.sort === "oldest" ? "asc" : "desc"}` }),
  };

  let params: SearchParams = {
    ...base,
    preset: query.search ? "site_product_search" : "site_product_listing",
  };
  let result = await typesenseSearch<AdminProductDoc>(params, "admin");

  if (result.error?.includes("preset")) {
    params = { ...params, preset: "site_product_search" };
    result = await typesenseSearch<AdminProductDoc>(params, "admin");
  }
  if (result.error?.includes("preset")) {
    // Пресетов нет вовсе: называем поля сами.
    params = { ...base, query_by: "name,sku,company_name,search_text", query_by_weights: "4,4,2,1" };
    result = await typesenseSearch<AdminProductDoc>(params, "admin");
  }
  if (result.error?.includes("search_text")) {
    // Веса задаём явно: из пресета они приходят на четыре поля, а тут их три,
    // и Typesense ругается на несовпадение длин.
    params = { ...params, query_by: "name,sku,company_name", query_by_weights: "4,4,2" };
    result = await typesenseSearch<AdminProductDoc>(params, "admin");
  }
  if (result.error?.includes("created_at")) {
    params = { ...params, sort_by: undefined };
    result = await typesenseSearch<AdminProductDoc>(params, "admin");
  }
  if (result.error) throw new Error(result.error);

  const found = result.found ?? 0;
  return {
    products: (result.hits ?? []).map((hit) => hit.document),
    found,
    totalPages: Math.max(1, Math.ceil(found / PAGE_SIZE)),
  };
}

/**
 * Компании, чьи видимые по индексу товары не попадают ни в один город.
 *
 * Фильтром их не найти: пустой `city_ids` Typesense 30.2 не ловит ни `:=[]`, ни
 * `:!=0`, а отрицания группы у него нет (проверено на локальном индексе). Зато
 * у компании города одни на все её товары, поэтому хватает разницы двух
 * фасетов: компании «не по всей России» минус те, у кого город есть.
 *
 * Ошибку не глотаем. Без этого списка вкладка молча потеряла бы товары
 * компаний без города, и «не видны» снова стало бы неполной правдой.
 */
async function companiesWithoutCity(): Promise<string[]> {
  const base = "is_public:true && is_nationwide:false";
  const facet = (filterBy: string): SearchParams => ({
    collection: "products",
    q: "*",
    query_by: "name",
    per_page: 0,
    filter_by: filterBy,
    facet_by: "company_id",
    max_facet_values: 10000,
  });
  const [all, withCity] = await typesenseMultiSearch<AdminProductDoc>(
    [facet(base), facet(`${base} && city_ids:>0`)],
    "admin",
  );
  if (!all || !withCity || all.error || withCity.error) {
    throw new Error(all?.error ?? withCity?.error ?? "Пустой ответ поиска");
  }
  const ids = (result: SearchResult<AdminProductDoc>) =>
    (result.facet_counts ?? [])
      .find((f) => f.field_name === "company_id")
      ?.counts?.map((c) => c.value) ?? [];
  const seen = new Set(ids(withCity));
  return ids(all).filter((id) => !seen.has(id));
}

/**
 * Куда ведёт карточка.
 *
 * Страница правки товара — `/admin/companies/{id}/products/{id}`. Товар без
 * компании открыть в админке негде, и это не выдумка — `company_id` в
 * документе необязателен.
 */
export function productEditHref(product: AdminProductDoc): string | null {
  if (product.company_id === undefined || product.company_id === null) return null;
  return `/admin/companies/${product.company_id}/products/${product.id}`;
}
