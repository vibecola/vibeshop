/**
 * Список работ специалиста из Typesense: и портфолио, и сборные интерьеры.
 *
 * Порт static/js/projects-list.js и static/js/ideas-list.js — двух файлов,
 * которые делали одно и то же с разным значением `is_idea`. Данные берутся из
 * коллекции `projects` по scoped-ключу специалиста
 * (`/api/search/key/specialist`), а не из api-server: list-эндпоинта для
 * проектов там нет и не будет — перечисления в проекте держит поиск.
 *
 * Ключ ограничен фильтром `specialist_id:=<свой>`, то есть чужие работы через
 * него не видны в принципе. А вот свой соседний раздел виден: портфолио и
 * интерьеры лежат в одной коллекции и принадлежат одному специалисту. Поэтому
 * `is_idea` стоит в каждом запросе и приходит областью (`ProjectScope`), а не
 * булевым параметром: там же лежат и адреса, и подписи, и без этого их пришлось
 * бы передавать рядом.
 */

import type { ProjectScope } from "./expert-project-scope";
import { typesenseSearch, type SearchResult } from "./typesense";

/**
 * Порция ленты. Двадцать четыре, а не двенадцать: столько же берёт лента
 * товаров, и число делится и на две колонки телефона, и на три-четыре широкого
 * экрана. Двенадцать — это шесть рядов на телефоне, то есть новый запрос на
 * каждые три движения пальцем.
 */
export const PAGE_SIZE = 24;

/** Документ работы в Typesense — только поля, которые рисует карточка. */
export type ProjectDoc = {
  id: number | string;
  name?: string;
  description?: string;
  thumbnail_url?: string;
  is_published?: boolean;
  /**
   * Видят ли работу люди — `project_is_public` из api-server: опубликована, не
   * снята модератором, профиль специалиста проверен и не скрыт.
   */
  is_public?: boolean;
  is_idea?: boolean;
  product_count?: number;
  created_at?: number;
};

export type StatusFilter = "all" | "published" | "draft";
export type SortOrder = "newest" | "oldest";

export type ProjectQuery = {
  page: number;
  search: string;
  status: StatusFilter;
  sort: SortOrder;
};

export const EMPTY_QUERY: ProjectQuery = {
  page: 1,
  search: "",
  status: "all",
  sort: "newest",
};

/** Числа у вкладок статуса. `all` — сумма, а не отдельный запрос. */
export type StatusCounts = { all: number; published: number; draft: number };

export type ProjectPage = {
  projects: ProjectDoc[];
  found: number;
  /**
   * Три состояния вместо двух. `undefined` — не спрашивали (дозагрузка ленты),
   * и показанные числа остаются на месте; `null` — спросили и не посчиталось,
   * вкладки честно рисуются без чисел; число — ответ. Нарисованный ноль
   * читается как «черновиков нет», поэтому подставлять его вместо неответа
   * нельзя.
   */
  statusCounts?: StatusCounts | null;
};

/** Фильтры, отличные от значений по умолчанию: от них зависит текст пустого экрана. */
export function hasActiveFilters(query: ProjectQuery): boolean {
  return query.status !== "all" || query.search !== "";
}

/**
 * Сортировка, работоспособность которой выясняется на первом запросе.
 *
 * Поле `created_at` появилось в коллекции позже кода, и до реиндекса запрос с
 * ним отвечает ошибкой. Оригинал в этом случае повторял запрос без сортировки,
 * но результат не запоминал — то есть платил двумя запросами за каждую букву
 * в поиске. Здесь ответ запоминается на время жизни вкладки. Признак общий на
 * оба раздела намеренно: коллекция одна, и реиндекс у неё тоже один.
 */
let sortSupported = true;

/**
 * То же про фасет по `is_published`: он объявлен в схеме коллекции, но схема
 * коллекции живёт своей жизнью и уже отставала от кода (`created_at`). Отказ
 * фасета стоит чисел у вкладок, а не всего списка, — поэтому свой признак.
 */
let facetSupported = true;

type Options = {
  /** Спрашивать ли числа у вкладок. Дозагрузке ленты они не нужны. */
  withStatusCounts?: boolean;
};

export async function searchProjects(
  query: ProjectQuery,
  scope: ProjectScope,
  options: Options = {},
): Promise<ProjectPage> {
  const wantCounts = options.withStatusCounts ?? true;

  const own = [`is_idea:${scope.isIdea}`];
  if (query.status === "published") own.push("is_published:true");
  if (query.status === "draft") own.push("is_published:false");

  const dir = query.sort === "oldest" ? "asc" : "desc";

  /**
   * Второй запрос нужен только на вкладке со статусом: там основной поиск
   * знает число своей вкладки, а соседней — нет. На «Все» фильтра по статусу в
   * запросе нет, поэтому оба числа даёт фасет внутри основного ответа, и
   * запрос остаётся один. Поставь фасет на вкладку со статусом — и он посчитал
   * бы одну выбранную, а в соседней встал бы ноль.
   */
  const neighbour =
    !wantCounts || query.status === "all"
      ? null
      : query.status === "published"
        ? "is_published:false"
        : "is_published:true";

  const mainParams = () => ({
    collection: "projects",
    q: query.search || "*",
    query_by: "name",
    per_page: PAGE_SIZE,
    page: query.page,
    filter_by: own.join(" && "),
    sort_by: sortSupported ? `created_at:${dir}` : undefined,
    facet_by:
      wantCounts && facetSupported && query.status === "all"
        ? "is_published"
        : undefined,
  });

  const counterParams = () => ({
    collection: "projects",
    q: query.search || "*",
    query_by: "name",
    // Считаем найденное, а не читаем документы: страница из одного.
    per_page: 1,
    filter_by: [`is_idea:${scope.isIdea}`, neighbour].join(" && "),
  });

  async function load() {
    const [main, counter] = await Promise.all([
      typesenseSearch<ProjectDoc>(mainParams(), "specialist"),
      neighbour
        ? typesenseSearch<ProjectDoc>(counterParams(), "specialist")
        : Promise.resolve(undefined),
    ]);
    return { main, counter };
  }

  let { main: result, counter } = await load();

  // Откаты по одному: каждый снимает с запроса поле, которого нет в коллекции,
  // и повторяет оба поиска.
  if (result.error?.includes("created_at")) {
    sortSupported = false;
    ({ main: result, counter } = await load());
  }
  if (result.error?.toLowerCase().includes("facet")) {
    facetSupported = false;
    ({ main: result, counter } = await load());
  }

  if (result.error) throw new Error(result.error);

  return {
    projects: (result.hits ?? []).map((hit) => hit.document),
    found: result.found ?? 0,
    statusCounts: !wantCounts
      ? undefined
      : query.status === "all"
        ? countsFromFacet(result)
        : countsFromNeighbour(query.status, result, counter),
  };
}

/** Числа с вкладки «Все»: фасет по `is_published` в основном ответе. */
function countsFromFacet(result: SearchResult<ProjectDoc>): StatusCounts | null {
  const facet = result.facet_counts?.find((f) => f.field_name === "is_published");
  if (!facet?.counts) return null;
  const published = facet.counts.find((c) => c.value === "true")?.count ?? 0;
  const draft = facet.counts.find((c) => c.value === "false")?.count ?? 0;
  return { published, draft, all: published + draft };
}

/**
 * Числа, когда выбрана вкладка со статусом: своё число даёт `found` основного
 * поиска, соседнее — отдельный счётчик, «Все» это их сумма.
 */
function countsFromNeighbour(
  status: StatusFilter,
  main: SearchResult<ProjectDoc>,
  counter: SearchResult<ProjectDoc> | undefined,
): StatusCounts | null {
  if (!counter || counter.error) return null;
  if (typeof main.found !== "number" || typeof counter.found !== "number") {
    return null;
  }
  const published = status === "published" ? main.found : counter.found;
  const draft = status === "published" ? counter.found : main.found;
  return { published, draft, all: published + draft };
}
