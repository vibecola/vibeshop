/**
 * Проекты в админке: выдача списка и запросы редактора.
 *
 * Порт сетевой части admin_static/js/admin-interiors.js и
 * admin_static/js/admin-edit-interior.js. Один файл на оба экрана по той же
 * причине, по которой один экран на два раздела: ручки у них общие, различает
 * их область (`admin-project-scope.ts`).
 *
 * **Список идёт мимо api-server.** `GET /api/admin/projects` существует, но
 * умеет только страницы, тип и публикацию: ни поиска по названию, ни отбора по
 * специалисту у него нет. Оба экрана спрашивают Typesense админским ключом —
 * ровно как оригинал.
 *
 * **Правка идёт в `/api/admin/projects`, и это не те же адреса, что у
 * кабинета.** Порядок у фото тот же: файл грузится при выборе без проекта
 * (`POST /api/admin/projects/images/upload`), а при сохранении адреса
 * привязываются одним запросом (`POST /api/admin/projects/{id}/images/attach`).
 * Планировок у админских ручек нет вовсе.
 *
 * Разбор ошибок и формы ответов взяты из `portfolio-project.ts`: карточка
 * проекта у обеих половин одна и та же (`ProjectDetailResponse`), и второе её
 * описание разъехалось бы с первым на первом же новом поле.
 */

import type { ProjectObjectPayload } from "./project-object";
import { typeLabel, type AdminProjectDoc } from "./admin-projects";
import type { AdminProjectScope } from "./admin-project-scope";
import { apiFetch } from "./auth-client";
import type { SortOrder, StatusFilter } from "./expert-projects";
import {
  extractDetail,
  type ProjectDetail,
  type ProjectImage,
  type ProjectType,
  type UploadedImage,
} from "./portfolio-project";
import { typesenseSearch } from "./typesense";

/**
 * Документ проекта и подпись его типа берутся у соседнего админского экрана
 * (`admin-projects.ts`, «Все проекты площадки»): коллекция одна, поля одни, и
 * второе их описание однажды узнало бы про новое поле в одиночку. Здесь они
 * только переизлагаются наружу, чтобы у экранов этого раздела была одна точка
 * входа.
 */
export type { AdminProjectDoc };
export { typeLabel };

/** Адрес админских ручек проекта. Записан один раз: их девять. */
const API = "/api/admin/projects";

/** Столько же карточек на странице, сколько было в оригинале. */
export const PAGE_SIZE = 18;

// ─── Список ──────────────────────────────────────────────────────

export type AuthorFilter = "all" | "editorial" | "specialists";
export type KindFilter = "all" | "portfolio" | "interior";

export type AdminProjectsQuery = {
  search: string;
  status: StatusFilter;
  /** Значение `ProjectType` или пустая строка: «все типы». */
  type: string;
  author: AuthorFilter;
  kind: KindFilter;
  page: number;
};

export const EMPTY_QUERY: AdminProjectsQuery = {
  search: "",
  status: "all",
  type: "",
  author: "all",
  kind: "all",
  page: 1,
};

/** Фильтры, отличные от значений по умолчанию: от них зависит пустой экран. */
export function hasActiveFilters(query: AdminProjectsQuery): boolean {
  return (
    query.status !== "all" ||
    query.type !== "" ||
    query.search !== "" ||
    query.author !== "all" ||
    query.kind !== "all"
  );
}

export type AdminProjectsResult = {
  projects: AdminProjectDoc[];
  found: number;
  totalPages: number;
};

/**
 * Сортировка, работоспособность которой выясняется на первом запросе.
 *
 * `created_at` появился в коллекции позже кода, и до реиндекса запрос с ним
 * отвечает ошибкой. Ответ запоминается на время жизни вкладки: повторять откат
 * на каждую букву в поиске значит платить двумя запросами за каждую.
 *
 * Оригинал сортировки не просил вовсе, и список шёл в том порядке, в каком
 * Typesense вернул совпадения: свежий интерьер мог оказаться на третьей
 * странице.
 */
let sortSupported = true;

export async function searchAdminProjects(
  query: AdminProjectsQuery,
  scope: AdminProjectScope,
  sort: SortOrder = "newest",
): Promise<AdminProjectsResult> {
  const filters = [...scope.searchFilter];
  if (query.status === "published") filters.push("is_published:true");
  if (query.status === "draft") filters.push("is_published:false");
  if (query.type) filters.push(`type:=${query.type}`);
  if (query.author === "editorial") filters.push("created_by_admin:true");
  if (query.author === "specialists") filters.push("created_by_admin:false");
  if (query.kind === "portfolio") filters.push("is_idea:false");
  if (query.kind === "interior") filters.push("is_idea:true");

  const params = () => ({
    collection: "projects",
    q: query.search || "*",
    query_by: "name",
    per_page: PAGE_SIZE,
    page: query.page,
    filter_by: filters.join(" && "),
    sort_by: sortSupported
      ? `created_at:${sort === "oldest" ? "asc" : "desc"}`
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

// ─── Карточка проекта ────────────────────────────────────────────

/**
 * Ответ `/api/admin/projects/{id}`.
 *
 * Это `ProjectDetailResponse` целиком, и админу в нём важны три поля сверх
 * кабинетных: кто автор, чей это проект и создан ли он редакцией. Последнее
 * решает, потребует ли сервер товар при публикации.
 */
export type AdminProjectDetail = ProjectDetail & {
  is_idea: boolean;
  author_name: string | null;
  specialist_id: number | null;
  created_by_admin: boolean;
  specialist?: { id: number; full_name: string } | null;
};

export type AdminProjectPayload = Partial<ProjectObjectPayload> & {
  name: string;
  description: string | null;
  type: ProjectType;
  technologies: string[];
  /** Уезжает только там, где есть поле автора, и только при создании. */
  author_name?: string;
  is_published?: boolean;
};

async function fail(res: Response | null, fallback: string): Promise<never> {
  if (!res) throw new Error("Сервер не отвечает. Проверьте соединение.");
  const body = await res.json().catch(() => null);
  throw new Error(extractDetail(body, fallback));
}

export async function fetchAdminProject(projectId: number): Promise<AdminProjectDetail> {
  const res = await apiFetch(`${API}/${projectId}`);
  if (!res || !res.ok) return fail(res, "Не удалось загрузить проект");
  return (await res.json()) as AdminProjectDetail;
}

/**
 * Создание.
 *
 * `author_name` обязателен у любой записи, а не только у редакционной:
 * `ProjectAdminCreate` объявляет его без значения по умолчанию. Оригинал слал
 * его только у интерьеров редакции, поэтому «создать проект специалисту» с
 * админской половины отвечало 422 и не работало никогда.
 *
 * Публикация уезжает отдельным запросом, хотя ручка принимает `is_published`
 * сразу: опубликовать без фотографий нельзя, а фотографии загружаются только к
 * уже существующему проекту. Порядок тот же, что в кабинете.
 */
export async function createAdminProject(
  payload: AdminProjectPayload & { specialist_id: number | null; is_idea: boolean },
): Promise<AdminProjectDetail> {
  const res = await apiFetch(API, {
    method: "POST",
    body: { ...payload, is_published: false },
  });
  if (!res || !res.ok) return fail(res, "Ошибка создания проекта");
  return (await res.json()) as AdminProjectDetail;
}

export async function updateAdminProject(
  projectId: number,
  payload: Partial<AdminProjectPayload>,
): Promise<AdminProjectDetail> {
  const res = await apiFetch(`${API}/${projectId}`, { method: "PATCH", body: payload });
  if (!res || !res.ok) return fail(res, "Ошибка сохранения");
  return (await res.json()) as AdminProjectDetail;
}

export async function deleteAdminProject(projectId: number): Promise<void> {
  const res = await apiFetch(`${API}/${projectId}`, { method: "DELETE" });
  if (!res || !res.ok) return fail(res, "Не удалось удалить проект");
}

export async function saveAdminAttributes(
  projectId: number,
  attributes: { type_id: number; value: string }[],
): Promise<void> {
  const res = await apiFetch(`${API}/${projectId}/attributes`, {
    method: "PUT",
    body: { attributes },
  });
  if (!res || !res.ok) return fail(res, "Не удалось сохранить характеристики");
}

/**
 * Товары уезжают набором целиком: ручка принимает список, а не правки к нему.
 * Снятый товар записывается тем же запросом, что добавленный.
 */
export async function saveAdminProducts(
  projectId: number,
  productIds: number[],
): Promise<void> {
  const res = await apiFetch(`${API}/${projectId}/products`, {
    method: "PUT",
    body: { product_ids: productIds },
  });
  if (!res || !res.ok) return fail(res, "Не удалось сохранить товары интерьера");
}

// ─── Фотографии ──────────────────────────────────────────────────

/**
 * Фото грузится сразу при выборе, до сохранения и до того, как проект
 * появился в базе: сервер кладёт файл в бакет и отдаёт адреса, ничего не
 * записывая. К проекту их привязывает `attachAdminImages` при сохранении —
 * тот же порядок, что `uploadImageFile` + `attachImages` у кабинета.
 */
export async function uploadAdminImageFile(file: File): Promise<UploadedImage> {
  const formData = new FormData();
  formData.append("file", file);
  const res = await apiFetch(`${API}/images/upload`, {
    method: "POST",
    formData,
  });
  if (!res || !res.ok) return fail(res, `Не удалось загрузить «${file.name}»`);
  return (await res.json()) as UploadedImage;
}

/** Привязка загруженных фото к проекту: встают в конец, в этом порядке. */
export async function attachAdminImages(
  projectId: number,
  images: UploadedImage[],
): Promise<ProjectImage[]> {
  const res = await apiFetch(`${API}/${projectId}/images/attach`, {
    method: "POST",
    body: { images },
  });
  if (!res || !res.ok) return fail(res, "Не удалось сохранить фото");
  return (await res.json()) as ProjectImage[];
}

export async function deleteAdminImage(
  projectId: number,
  imageId: number,
): Promise<void> {
  const res = await apiFetch(`${API}/${projectId}/images/${imageId}`, {
    method: "DELETE",
  });
  if (!res || !res.ok) return fail(res, "Не удалось удалить фото");
}

export async function reorderAdminImages(
  projectId: number,
  images: { id: number; sort_order: number }[],
): Promise<void> {
  await apiFetch(`${API}/${projectId}/images/order`, {
    method: "PUT",
    body: { images },
  });
}

/**
 * Поворот считает сервер, а не браузер: развернуть картинку на клиенте значит
 * перекодировать её и потерять качество на каждом повороте.
 */
export async function rotateAdminImage(
  projectId: number,
  imageId: number,
  degrees: number,
): Promise<ProjectImage | null> {
  const res = await apiFetch(`${API}/${projectId}/images/${imageId}/rotate`, {
    method: "POST",
    body: { degrees },
  });
  if (!res || !res.ok) return null;
  return (await res.json()) as ProjectImage;
}
