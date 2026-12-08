import {
  SEARCH_PRESETS,
  specialistsCityFilter,
  type ProductsBranch,
  type TypesenseBranch,
} from "@/lib/app-search";

/**
 * Ветки `POST /api/search` — те же, что собирает приложение
 * (`SearchTypesenseQueryBuilder.buildCollectionSearch`): пресет своей
 * коллекции, запрос в нижнем регистре, пустой запрос — `*`.
 *
 * Город приложения действует на товары и специалистов. У компаний выпущенные
 * сборки берут город только из фильтра вкладки — на экране это галочка вкладки
 * «Компании». С галочкой уходит `city_id`, как будет слать приложение по
 * docs/mobile-search-api.md: сервер сам собирает «этот город или вся Россия».
 * Строка `city_ids:=[N]`, которую собирает приложение сейчас, теряет компании
 * по всей России — показывать её здесь значило бы смотреть на ошибку.
 */

export type SecondaryKind = "companies" | "specialists" | "projects";

const FACETS: Record<SecondaryKind, string | undefined> = {
  companies: undefined,
  specialists: "role,specializations,experience_years",
  projects: "type,attr_stil",
};

export function normalizeQuery(q: string): string {
  return q.trim().toLowerCase() || "*";
}

export function secondaryBranch(
  kind: SecondaryKind,
  q: string,
  options: { cityId: string; companiesInCity?: boolean; page: number; perPage: number; facets?: boolean },
): TypesenseBranch {
  const branch: TypesenseBranch = {
    collection: kind,
    preset: SEARCH_PRESETS[kind],
    q: normalizeQuery(q),
    page: options.page,
    per_page: options.perPage,
  };
  const filter =
    kind === "specialists"
      ? specialistsCityFilter(options.cityId)
      : kind === "projects"
        ? "is_published:true"
        : undefined;
  if (filter) branch.filter_by = filter;
  if (kind === "companies" && options.companiesInCity && options.cityId) {
    branch.city_id = Number(options.cityId);
  }
  if (options.facets && FACETS[kind]) {
    branch.facet_by = FACETS[kind];
    branch.max_facet_values = 100;
  }
  return branch;
}

export function productsBranch(q: string, cityId: string, perPage: number): ProductsBranch {
  const branch: ProductsBranch = {
    collection: "products",
    sort: "relevance",
    facets: false,
    page: 1,
    per_page: perPage,
  };
  if (q.trim()) branch.q = q.trim();
  if (cityId) branch.city_id = Number(cityId);
  return branch;
}
