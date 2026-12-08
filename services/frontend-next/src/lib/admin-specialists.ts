/**
 * Список специалистов для админки — порт admin_static/js/admin-specialists.js.
 *
 * Данные берутся из Typesense по админскому ключу, ровно как у списка компаний:
 * list-эндпоинта «отдай всех специалистов админу» у api-server нет, и заводить
 * его незачем — выборку, поиск по имени и фильтры держит поиск.
 *
 * Одно ограничение этого источника надо знать заранее: в индекс попадают только
 * специалисты, у которых есть пользователь. Запрос переиндексации соединяет
 * `mydb.specialists` с `mydb.users` обычным `JOIN`
 * (`_SPECIALISTS_QUERY` в api-server/app/typesense/reindex.py), поэтому
 * карточка, заведённая админом без учётной записи, в этом списке не появится.
 * Открыть её по прямому адресу можно, найти списком — нет.
 */

import { fetchOwnerIds, typesenseSearch } from "./typesense";

export const PAGE_SIZE = 12;

/**
 * Документ коллекции `specialists` — то, что кладёт `specialist_to_doc`
 * (api-server/app/typesense/indexer.py).
 *
 * `is_verified` появилось в документе ради очереди «На верификацию» и
 * необязательно: у документов, проиндексированных до него, поля нет.
 */
export type SpecialistDoc = {
  /** Typesense хранит id строкой, в ссылке он нужен как есть. */
  id: string;
  full_name: string;
  role: string;
  /** Целое, не `null`: индексатор приводит пустое значение к нулю. */
  experience_years: number;
  projects_count?: number;
  specializations?: string[];
  segments?: string[];
  company_name?: string;
  avatar_thumbnail?: string;
  /** Активен И опубликован И проверен: одно поле на три условия. */
  is_public: boolean;
  is_verified?: boolean;
  is_nationwide?: boolean;
  city_ids?: number[];
  priority_rank?: number;
};

export type SpecialistRole = "expert" | "master";

export const ROLE_META: Record<
  SpecialistRole,
  { label: string; icon: string; chip: string }
> = {
  expert: {
    label: "Эксперт",
    icon: "architecture",
    chip: "bg-violet-100 text-violet-700",
  },
  master: {
    label: "Мастер",
    icon: "handyman",
    chip: "bg-amber-100 text-amber-700",
  },
};

export function roleMeta(role: string) {
  return role === "master" || role === "expert" ? ROLE_META[role] : null;
}

export type SpecialistsQuery = {
  search: string;
  role: "" | SpecialistRole;
  cityId: string;
  status: SpecialistStatus;
  page: number;
};

/**
 * `to-verify` — не проверен и завёл хотя бы один проект: проверять есть что.
 * `no-projects` — ни одного проекта портфолио (черновики считаются).
 */
export type SpecialistStatus = "all" | "to-verify" | "no-projects";

export const EMPTY_QUERY: SpecialistsQuery = {
  search: "",
  role: "",
  cityId: "",
  status: "all",
  page: 1,
};

export function hasFilters(query: SpecialistsQuery): boolean {
  return !!(query.search || query.role || query.cityId || query.status !== "all");
}

export type SpecialistsResult = {
  specialists: SpecialistDoc[];
  found: number;
  totalPages: number;
};

export async function searchSpecialists(
  query: SpecialistsQuery,
): Promise<SpecialistsResult> {
  const filters: string[] = [];
  if (query.role) filters.push(`role:${query.role}`);
  if (query.cityId) filters.push(`city_ids:=[${query.cityId}]`);
  if (query.status !== "all") {
    // `projects_count` в документе специалиста не годится: он считает только
    // опубликованные проекты и только у верифицированных, так что все
    // непроверенные выглядели бы «без проектов». Идеи — отдельный раздел
    // кабинета, проектами портфолио не считаются.
    const withProjects = await fetchOwnerIds("projects", "specialist_id", "is_idea:false");
    if (query.status === "to-verify") {
      // Ни у кого нет проектов — очередь пуста, а `id:[]` Typesense не примет.
      if (!withProjects.length) return { specialists: [], found: 0, totalPages: 1 };
      filters.push("is_verified:false", `id:[${withProjects.join(",")}]`);
    } else if (withProjects.length) {
      filters.push(`id:!=[${withProjects.join(",")}]`);
    }
  }

  const result = await typesenseSearch<SpecialistDoc>(
    {
      collection: "specialists",
      q: query.search || "*",
      query_by: "full_name,specializations",
      per_page: PAGE_SIZE,
      page: query.page,
      ...(filters.length ? { filter_by: filters.join(" && ") } : {}),
    },
    "admin",
  );

  if (result.error) throw new Error(result.error);

  const found = result.found ?? 0;
  return {
    specialists: (result.hits ?? []).map((hit) => hit.document),
    found,
    totalPages: Math.max(1, Math.ceil(found / PAGE_SIZE)),
  };
}
