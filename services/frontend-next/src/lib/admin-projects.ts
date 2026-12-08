/**
 * Все проекты площадки — порт admin_static/js/admin-all-projects.js.
 *
 * Не тот же список, что в кабинете специалиста, хотя коллекция одна. Там
 * человек листает СВОИ работы ключом `/api/search/key/specialist` (в его
 * подписи зашит `specialist_id`, чужого он не покажет) и правит их на месте;
 * здесь админ смотрит на работы всех сразу по админскому ключу, и правит их
 * не тут, а на странице конкретного проекта. Отсюда и всё остальное: колонка
 * автора, фильтр по типу, страницы вместо ленты и ни одной кнопки, меняющей
 * данные.
 *
 * Общее — поля документа: `ProjectDoc` описан один раз в `expert-projects.ts`,
 * здесь к нему дописан только автор и тип. Второе описание тех же полей
 * означало бы, что однажды один экран узнает про новое поле, а другой нет.
 *
 * `is_idea:false` в каждом запросе: сборные интерьеры лежат в той же коллекции
 * и живут на своём экране (`/admin/interiors`).
 */

import type { ProjectDoc, SortOrder, StatusFilter } from "./expert-projects";
import { PROJECT_TYPES } from "./portfolio-project";
import { typesenseSearch } from "./typesense";

export type { SortOrder, StatusFilter };
/**
 * Типы проекта берутся из редактора работ (`portfolio-project.ts`), а не
 * перечисляются здесь заново. В оригинале этот `<select>` знал два типа из
 * трёх: ландшафтный проект завели позже, и фильтр про него так и не узнал, то
 * есть отобрать такие работы было нечем.
 */
export { PROJECT_TYPES };

/** Столько же карточек на странице, сколько было в оригинале. */
export const PAGE_SIZE = 18;

/**
 * Документ проекта глазами админки.
 *
 * `author_name`, `cover_image_url` и `image_url`, которые читал оригинал, в
 * документе не существуют: `project_to_doc` в api-server их не пишет, и в
 * схеме коллекции их нет. Значит имя автора у проектов редакции всегда было
 * `undefined` и подменялось запасной строкой, а обложка всегда бралась только
 * из `thumbnail_url`. Мёртвые ветки сюда не переехали.
 */
export type AdminProjectDoc = ProjectDoc & {
  /** `design_project`, `architectural_solution` и что ещё заведут. */
  type?: string;
  specialist_id?: number;
  specialist_name?: string;
  /** Проект создан в админке: у него нет специалиста и правится он отдельно. */
  created_by_admin?: boolean;
};

/**
 * Подпись типа. Незнакомое значение печатается как есть, а не прячется: поле
 * расширяемое на стороне сервера, и пустое место на карточке скрыло бы, что в
 * базе завелось что-то новое.
 */
export function typeLabel(value: string | undefined): string {
  if (!value) return "";
  return PROJECT_TYPES.find((type) => type.value === value)?.label ?? value;
}

export type AdminProjectsQuery = {
  search: string;
  status: StatusFilter;
  type: string;
  sort: SortOrder;
  page: number;
};

export const EMPTY_QUERY: AdminProjectsQuery = {
  search: "",
  status: "all",
  type: "",
  sort: "newest",
  page: 1,
};

/** Фильтры, отличные от значений по умолчанию: от них зависит пустой экран. */
export function hasActiveFilters(query: AdminProjectsQuery): boolean {
  return query.status !== "all" || query.type !== "" || query.search !== "";
}

export type AdminProjectsResult = {
  projects: AdminProjectDoc[];
  found: number;
  totalPages: number;
};

/**
 * Одна страница выдачи.
 *
 * Фоллбэк без `sort_by` повторяет оригинал: `created_at` появился в схеме
 * коллекции позже неё самой, и на не пересозданном индексе сортировка по нему
 * — ошибка запроса, а не пустая выдача. Показать список без сортировки лучше,
 * чем экран «не удалось загрузить». Ответ запоминается на время жизни вкладки:
 * оригинал платил двумя запросами за каждую букву в поиске.
 */
let sortSupported = true;

export async function searchAdminProjects(
  query: AdminProjectsQuery,
): Promise<AdminProjectsResult> {
  const filters = ["is_idea:false"];
  if (query.status === "published") filters.push("is_published:true");
  if (query.status === "draft") filters.push("is_published:false");
  if (query.type) filters.push(`type:=${query.type}`);

  const params = () => ({
    collection: "projects",
    q: query.search || "*",
    query_by: "name",
    per_page: PAGE_SIZE,
    page: query.page,
    filter_by: filters.join(" && "),
    sort_by: sortSupported
      ? `created_at:${query.sort === "oldest" ? "asc" : "desc"}`
      : undefined,
  });

  let result = await typesenseSearch<AdminProjectDoc>(params(), "admin");

  if (result.error?.includes("created_at")) {
    sortSupported = false;
    result = await typesenseSearch<AdminProjectDoc>(params(), "admin");
  }

  if (result.error) throw new Error(result.error);

  const found = result.found ?? 0;
  return {
    projects: (result.hits ?? []).map((hit) => hit.document),
    found,
    totalPages: Math.max(1, Math.ceil(found / PAGE_SIZE)),
  };
}

/**
 * Куда ведёт «Редактировать».
 *
 * Страниц правки две, и адрес у них разный:
 * проект специалиста правится в контексте специалиста, проект редакции живёт
 * среди интерьеров админки. Проект без специалиста и без метки редакции
 * править негде: такой строки в базе быть не должно, и ссылки на неё тоже.
 */
export function editHref(project: AdminProjectDoc): string | null {
  if (project.created_by_admin) return `/admin/interiors/${project.id}/edit`;
  if (project.specialist_id) {
    return `/admin/specialists/${project.specialist_id}/projects/${project.id}/edit`;
  }
  return null;
}
