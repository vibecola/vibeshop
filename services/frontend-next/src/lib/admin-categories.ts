/**
 * Дерево категорий каталога в админке — типы, ручки и работа с деревом.
 *
 * Порт `admin_static/js/admin-categories.js`. Источник данных один и тот же:
 * `GET /api/categories` отдаёт дерево вложенными `subcategories`, а экрану
 * нужен плоский список (поиск, перенос, счёт потомков), поэтому дерево здесь
 * разворачивается один раз при загрузке и дальше живёт списком.
 *
 * Общие с редактором товара поля берутся из `Category` (`lib/product.ts`): это
 * один и тот же ответ, просто пикер товара читает из него меньше. Второе
 * описание тех же полей разошлось бы с первым на первой правке.
 *
 * Объединения экран показывает и откатывает: надгробие мержа не видно ни в
 * дереве, ни в предложке, а «фантомных категорий, которых не видно» на этом
 * экране быть не должно. Само объединение отсюда не запускают: его делает
 * отклонение предложения с переносом товаров.
 *
 * Чего экран по-прежнему НЕ делает: лента аудита каталога
 * (`/api/admin/categories/audit`). Её не было на странице FastAPI, и добавление
 * сюда — отдельная задача, а не перенос.
 */

import type { Category } from "./product";
import { apiFetch } from "./auth-client";
import { typesenseSearch } from "./typesense";
import type { AdminProductDoc } from "./admin-products";

/**
 * Узел дерева в плоском виде — `CategoryTreeItem` из api-server без
 * `subcategories`.
 *
 * `product_count` — товары самой категории, без вложенных. Сумму по ветке
 * считает `subtreeCounter`: сервер её не отдаёт.
 *
 * `live_product_count` — те же товары, но без учёта публикации. Именно они
 * держат категорию при удалении, и расхождение этих двух чисел раньше выглядело
 * как «0 тов.» рядом с отказом сервера.
 */
export type AdminCategory = Omit<Category, "subcategories"> & {
  parent_id: number | null;
  sort_order: number;
  image_url?: string | null;
  thumbnail_url?: string | null;
  is_verified: boolean;
  product_count: number;
  live_product_count: number;
};

/** Ответ `GET /api/categories`: то же самое, но вложенным деревом. */
type CategoryTreeItem = AdminCategory & { subcategories?: CategoryTreeItem[] | null };

/** Предложенная компанией категория, ждущая решения администратора. */
export type CategorySuggestion = {
  id: number;
  name: string;
  slug: string;
  parent_id: number | null;
  is_verified: boolean;
  suggested_by_company_id: number | null;
  company_name: string | null;
  created_at: string | null;
};

/**
 * Пределы полей — из api-server, а не из старого шаблона.
 *
 * `CategoryBase.name` принимает 255 символов, а поле в Jinja стояло с
 * `maxlength="100"`: форма запрещала половину того, что сервер принял бы.
 * Соседнее поле в модалке «Создать и перенаправить» при этом стояло с 255, и
 * два счётчика на одном экране обещали разное.
 */
export const CATEGORY_NAME_MAX = 255;
/** `CategoryBase.icon`: имя значка Material Symbols. */
export const CATEGORY_ICON_MAX = 100;
/** `_MAX_IMAGE_SIZE` в `app/services/categories.py`. */
export const CATEGORY_IMAGE_MAX_BYTES = 10 * 1024 * 1024;
/** `_ALLOWED_IMAGE_TYPES` там же. */
export const CATEGORY_IMAGE_TYPES = [
  "image/png",
  "image/jpeg",
  "image/jpg",
  "image/gif",
  "image/webp",
];

export class AdminCategoriesError extends Error {
  status?: number;

  constructor(message: string, status?: number) {
    super(message);
    this.name = "AdminCategoriesError";
    this.status = status;
  }
}

async function detail(response: Response, fallback: string): Promise<string> {
  const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
  if (typeof body?.detail === "string") return body.detail;
  // Валидация FastAPI отвечает списком объектов. Показывать `[object Object]`
  // человеку нельзя, а первое сообщение из списка обычно и есть причина.
  if (Array.isArray(body?.detail)) {
    const first = body.detail[0] as { msg?: unknown } | undefined;
    if (typeof first?.msg === "string") return first.msg;
  }
  return fallback;
}

async function expectOk(response: Response | null, fallback: string): Promise<Response> {
  if (!response) throw new AdminCategoriesError("Не удалось связаться с сервером.");
  if (!response.ok) throw new AdminCategoriesError(await detail(response, fallback), response.status);
  return response;
}

// ─── Дерево ──────────────────────────────────────────────────────

function flatten(items: CategoryTreeItem[], out: AdminCategory[] = []): AdminCategory[] {
  for (const item of items) {
    const { subcategories, ...node } = item;
    out.push({ ...node, parent_id: node.parent_id ?? null });
    if (subcategories?.length) flatten(subcategories, out);
  }
  return out;
}

export async function fetchCategoryTree(): Promise<AdminCategory[]> {
  const response = await expectOk(
    await apiFetch("/api/categories"),
    "Не удалось загрузить категории.",
  );
  const data = (await response.json().catch(() => null)) as CategoryTreeItem[] | null;
  return Array.isArray(data) ? flatten(data) : [];
}

/** Порядок братьев на экране: по `sort_order`, при равенстве по id. */
export function sortSiblings(items: AdminCategory[]): AdminCategory[] {
  return [...items].sort((a, b) => a.sort_order - b.sort_order || a.id - b.id);
}

export function childrenOf(all: AdminCategory[], parentId: number | null): AdminCategory[] {
  return sortSiblings(all.filter((c) => c.parent_id === parentId));
}

/** Все потомки узла. Цикл в данных не должен вешать вкладку, поэтому `seen`. */
export function descendantIds(all: AdminCategory[], id: number): number[] {
  const out: number[] = [];
  const seen = new Set<number>([id]);
  const walk = (parentId: number) => {
    for (const child of all.filter((c) => c.parent_id === parentId)) {
      if (seen.has(child.id)) continue;
      seen.add(child.id);
      out.push(child.id);
      walk(child.id);
    }
  };
  walk(id);
  return out;
}

/** Путь от корня до узла включительно: «Ремонт → Напольные покрытия». */
export function pathOf(all: AdminCategory[], id: number | null): string {
  if (id === null) return "";
  const parts: string[] = [];
  const seen = new Set<number>();
  let current = all.find((c) => c.id === id);
  while (current && !seen.has(current.id)) {
    seen.add(current.id);
    parts.unshift(current.name);
    const parentId = current.parent_id;
    current = parentId === null ? undefined : all.find((c) => c.id === parentId);
  }
  return parts.join(" → ");
}

/**
 * Товары ветки: свои плюс все вложенные.
 *
 * Считается здесь, потому что сервер отдаёт только собственный счётчик узла, а
 * человеку у раздела нужно число по всей ветке. Мемоизация — по одной карте на
 * вызов: дерево из двухсот узлов иначе обходится заново на каждую строку.
 */
export function subtreeCounter(
  all: AdminCategory[],
  field: "product_count" | "live_product_count" = "product_count",
): (id: number) => number {
  const memo = new Map<number, number>();
  const visiting = new Set<number>();
  const count = (id: number): number => {
    const cached = memo.get(id);
    if (cached !== undefined) return cached;
    if (visiting.has(id)) return 0;
    visiting.add(id);
    const self = all.find((c) => c.id === id)?.[field] ?? 0;
    let sum = self;
    for (const child of all.filter((c) => c.parent_id === id)) sum += count(child.id);
    visiting.delete(id);
    memo.set(id, sum);
    return sum;
  };
  return count;
}

/** Каталог отступами, для переноса в чужой документ. */
export function buildCatalogText(all: AdminCategory[]): string {
  const lines: string[] = [];
  const walk = (parentId: number | null, depth: number) => {
    for (const cat of childrenOf(all, parentId)) {
      lines.push(`${"  ".repeat(depth)}- ${cat.name}`);
      walk(cat.id, depth + 1);
    }
  };
  walk(null, 0);
  return lines.join("\n");
}

// ─── Правка категорий ────────────────────────────────────────────

export type CategoryInput = {
  name: string;
  parent_id: number | null;
  sort_order: number;
  icon: string;
};

export async function createCategory(input: CategoryInput): Promise<AdminCategory> {
  const response = await expectOk(
    await apiFetch("/api/categories", { method: "POST", body: input }),
    "Не удалось создать категорию.",
  );
  return normalizeSaved(await response.json());
}

export async function updateCategory(
  id: number,
  input: Partial<CategoryInput>,
): Promise<AdminCategory> {
  const response = await expectOk(
    await apiFetch(`/api/categories/${id}`, { method: "PATCH", body: input }),
    "Не удалось обновить категорию.",
  );
  return normalizeSaved(await response.json());
}

/**
 * `POST` и `PATCH` категории отвечают `CategoryResponse`, а в нём нет ни счётчиков
 * товаров, ни `is_verified`, ни картинки. Недостающее подставляет вызывающий из
 * того, что уже знает; здесь только приводим форму к `AdminCategory`.
 *
 * Ноль в обоих счётчиках здесь означает «сервер их не прислал», а не «товаров
 * нет». Поэтому у только что сохранённой категории их обязан переложить
 * вызывающий: иначе строка дерева обнулилась бы на ровном месте.
 */
function normalizeSaved(raw: unknown): AdminCategory {
  const data = raw as Partial<AdminCategory> & { id: number; name: string };
  return {
    id: data.id,
    name: data.name,
    parent_id: data.parent_id ?? null,
    sort_order: data.sort_order ?? 0,
    icon: data.icon ?? null,
    image_url: data.image_url ?? null,
    thumbnail_url: data.thumbnail_url ?? null,
    is_verified: data.is_verified ?? true,
    product_count: data.product_count ?? 0,
    live_product_count: data.live_product_count ?? 0,
  };
}

export async function deleteCategory(id: number): Promise<void> {
  const response = await apiFetch(`/api/categories/${id}`, { method: "DELETE" });
  if (!response) throw new AdminCategoriesError("Не удалось связаться с сервером.");
  if (response.status === 204 || response.ok) return;
  throw new AdminCategoriesError(
    await detail(response, "Не удалось удалить категорию."),
    response.status,
  );
}

export async function reorderCategories(
  items: { id: number; sort_order: number }[],
): Promise<void> {
  if (items.length === 0) return;
  const response = await apiFetch("/api/categories/reorder", { method: "PATCH", body: items });
  if (!response) throw new AdminCategoriesError("Не удалось связаться с сервером.");
  if (response.status === 204 || response.ok) return;
  throw new AdminCategoriesError(
    await detail(response, "Не удалось сохранить порядок."),
    response.status,
  );
}

export async function uploadCategoryImage(id: number, file: File): Promise<string> {
  const form = new FormData();
  form.append("file", file);
  const response = await expectOk(
    await apiFetch(`/api/categories/${id}/image`, { method: "POST", formData: form }),
    "Не удалось загрузить изображение.",
  );
  const data = (await response.json().catch(() => null)) as { image_url?: string } | null;
  return data?.image_url ?? "";
}

/** Адреса картинки, загруженной до сохранения: оригинал и превью. */
export interface CategoryImageFile {
  image_url: string;
  thumbnail_url: string;
}

/**
 * Загрузить картинку категории сразу при выборе: файл уходит в бакет, а
 * карточка не меняется. Ставит картинку в категорию `attachCategoryImage`
 * по «Сохранить» — в том числе у новой, у которой id ещё нет.
 */
export async function uploadCategoryImageFile(file: File): Promise<CategoryImageFile> {
  const form = new FormData();
  form.append("file", file);
  const response = await expectOk(
    await apiFetch("/api/categories/images/upload", { method: "POST", formData: form }),
    "Не удалось загрузить изображение.",
  );
  return (await response.json()) as CategoryImageFile;
}

export async function attachCategoryImage(id: number, image: CategoryImageFile): Promise<void> {
  await expectOk(
    await apiFetch(`/api/categories/${id}/image`, { method: "PUT", body: image }),
    "Не удалось поставить изображение.",
  );
}

export async function deleteCategoryImage(id: number): Promise<void> {
  const response = await apiFetch(`/api/categories/${id}/image`, { method: "DELETE" });
  if (!response) throw new AdminCategoriesError("Не удалось связаться с сервером.");
  if (response.status === 204 || response.ok) return;
  throw new AdminCategoriesError(
    await detail(response, "Не удалось удалить изображение."),
    response.status,
  );
}

// ─── Предложенные категории ──────────────────────────────────────

export async function fetchSuggestions(): Promise<CategorySuggestion[]> {
  const response = await expectOk(
    await apiFetch("/api/admin/categories/suggestions"),
    "Не удалось загрузить предложенные категории.",
  );
  const data = (await response.json().catch(() => null)) as CategorySuggestion[] | null;
  return Array.isArray(data) ? data : [];
}

/**
 * Одобрить предложение.
 *
 * `parent_id: null` означает «оставить там, где предложили», а НЕ «положить в
 * корень»: `approve` в репозитории трогает `parent_id` только когда он пришёл
 * числом. Старый экран предлагал в этом списке пункт «Корень каталога» и
 * обещал, что категория поедет туда; на деле она оставалась на месте.
 */
export async function approveSuggestion(id: number, parentId: number | null): Promise<void> {
  await expectOk(
    await apiFetch(`/api/admin/categories/${id}/approve`, {
      method: "POST",
      body: { parent_id: parentId },
    }),
    "Не удалось одобрить категорию.",
  );
}

/**
 * Отклонить предложение с переносом товаров.
 *
 * Число в ответе — карточки товара (`mydb.productgroup`), а не отдельные
 * варианты: сервер считает `product_group_ids`. Называть их товарами значило бы
 * показать заниженное число там, где у карточки несколько вариантов.
 *
 * Предложенная категория удаляется, но перенос обратим: сервер заводит запись
 * объединения со снимком категории, и откат — `/api/admin/categories/merges/{id}/revert`.
 *
 * Отклонять можно только непроверенные предложения. По живой категории каталога
 * сервер отвечает 400: её объединяют через `/categories/{id}/merge`.
 */
export async function rejectSuggestion(id: number, targetId: number): Promise<number> {
  const response = await expectOk(
    await apiFetch(`/api/admin/categories/${id}/reject`, {
      method: "POST",
      body: { redirect_to_category_id: targetId },
    }),
    "Не удалось перенести товары.",
  );
  const data = (await response.json().catch(() => null)) as { products_moved?: number } | null;
  return data?.products_moved ?? 0;
}

/**
 * Отклонить предложение, создав вместо него новую категорию.
 *
 * Здесь `products_moved` — действительно товары: сервер считает их по
 * `mydb.products`, а предложенную категорию удаляет насовсем.
 */
export async function rejectAndCreate(
  id: number,
  input: { name: string; parent_id: number | null },
): Promise<number> {
  const response = await expectOk(
    await apiFetch(`/api/admin/categories/${id}/reject-and-create`, {
      method: "POST",
      body: { ...input, sort_order: 0 },
    }),
    "Не удалось создать категорию.",
  );
  const data = (await response.json().catch(() => null)) as { products_moved?: number } | null;
  return data?.products_moved ?? 0;
}

// ─── Объединённые категории ──────────────────────────────────────

/**
 * Активное объединение: категория-источник удалена, её товары уехали в целевую.
 *
 * Строки источника в дереве больше нет (миграция 168) — для отката запись
 * объединения хранит её снимок, — так что эта вкладка единственное место, где
 * об удалённой категории вообще известно.
 *
 * `products_moved` здесь — карточки товара (`mydb.productgroup`), сервер
 * считает строки `category_merge_items`. Называть их товарами значило бы
 * занизить счёт там, где у карточки несколько вариантов.
 *
 * `import_mappings_known` — знает ли сервер, какие папки импортёра перенацелило
 * это объединение. Ложь бывает у объединений старше миграции 177 (колонка со
 * списком папок) и у тех, где
 * импортёр в тот момент не ответил. Причина разная, следствие одно: откат
 * вернёт товары, папки останутся на цели, и следующий импорт уведёт товары
 * обратно. Поэтому и текст на экране про следствие, а не про причину.
 *
 * `import_mappings_pending` — откат уже был, а папки остались на целевой
 * категории: импортёр не ответил либо списка папок не было вовсе.
 * Что сделает кнопка, говорит `import_mappings_can_retry`, а не статус:
 * у строки `failed` цель могла исчезнуть уже после отката, и тогда сервер
 * уходит в ветку «двигать нечем». Считает это он сам, тем же условием, —
 * экран берёт готовый ответ, иначе кнопка обещала бы возврат, которого не
 * будет. `import_mappings_status` остаётся для текста: он объясняет причину.
 */
export type CategoryMerge = {
  id: number;
  source_id: number;
  target_id: number;
  source_name: string | null;
  target_name: string | null;
  performed_by: string;
  performed_at: string;
  status: string;
  products_moved: number;
  import_mappings_known: boolean;
  import_mappings_pending: boolean;
  import_mappings_status: ImportMappingsOutcome | "resolved" | null;
  /**
   * Необязательное: api-server прошлой сборки этого поля не отдаёт, а фронт
   * поднимается раньше него (`deploy/services.txt`). В том окне подпись
   * кнопки возвращается к прежнему правилу — по статусу.
   */
  import_mappings_can_retry?: boolean;
};

async function fetchMergeList(query: string): Promise<CategoryMerge[]> {
  const response = await expectOk(
    await apiFetch(`/api/admin/categories/merges?${query}`),
    "Не удалось загрузить объединения.",
  );
  const data = (await response.json().catch(() => null)) as CategoryMerge[] | null;
  return Array.isArray(data) ? data : [];
}

export async function fetchMerges(): Promise<CategoryMerge[]> {
  return fetchMergeList("status=active");
}

/**
 * Откаты, после которых папки поставщиков остались на целевой категории.
 *
 * Отдельный запрос, а не фильтр по общему списку: тот показывает активные
 * объединения, а эти по определению откачены. Без своего среза единственным
 * следом неудачи оставался бы тост, который человек закроет и забудет, — а
 * товары этих папок уведёт обратно ближайший импорт.
 *
 * Ответ фильтруется ещё раз, уже здесь. FastAPI молча пропускает незнакомый
 * query-параметр, так что api-server прошлой сборки ответит на это обычным
 * списком активных объединений — и каждое из них встало бы под плашку
 * «откачено, папки застряли». Проверка делает срез самоподтверждающимся.
 */
export async function fetchMergesWithPendingFolders(): Promise<CategoryMerge[]> {
  const rows = await fetchMergeList("pending_import_mappings=true");
  return rows.filter((row) => row.import_mappings_pending === true);
}

/**
 * Закрыть вопрос с папками: повторить возврат или отметить, что разобрались.
 *
 * Решает сервер по записанному исходу, а не экран: есть что двигать — он
 * повторяет вызов в импортёр, нет — просто снимает предупреждение. Поэтому и
 * тост берёт исход из ответа, а не из строки на экране. 503 означает, что
 * импортёр снова молчит; текст показывается как есть.
 */
export async function retryMergeImportMappings(
  mergeId: number,
): Promise<ImportMappingsOutcome | "resolved"> {
  const response = await expectOk(
    await apiFetch(`/api/admin/categories/merges/${mergeId}/import-mappings/retry`, {
      method: "POST",
    }),
    "Не удалось вернуть папки.",
  );
  const data = (await response.json().catch(() => null)) as {
    import_mappings?: ImportMappingsOutcome | "resolved";
  } | null;
  return data?.import_mappings ?? "resolved";
}

/** Что стало с папками поставщиков при откате. */
export type ImportMappingsOutcome = "restored" | "failed" | "unknown" | "none";

/**
 * Откатить объединение: источник воссоздаётся из снимка, карточки возвращаются
 * ему, папки импортёра уходят обратно за ними.
 *
 * 409 означает, что имя источника заняли, пока объединение жило: удалённая
 * строка имени за собой не держит. Сервер называет держателя словами, и текст
 * его отказа показывается человеку как есть.
 *
 * Возврат папок идёт отдельным вызовом в импортёр уже после того, как откат
 * применён, поэтому он умеет не удаться в одиночку. Ответ говорит, чем дело
 * кончилось, и `failed` обязан доехать до человека: сам по себе откат прошёл,
 * но товары этих папок вернёт в цель ближайший импорт.
 */
export async function revertMerge(mergeId: number): Promise<ImportMappingsOutcome> {
  const response = await expectOk(
    await apiFetch(`/api/admin/categories/merges/${mergeId}/revert`, { method: "POST" }),
    "Не удалось откатить объединение.",
  );
  const data = (await response.json().catch(() => null)) as {
    import_mappings?: ImportMappingsOutcome;
  } | null;
  return data?.import_mappings ?? "none";
}

// ─── Товары категории ────────────────────────────────────────────

/**
 * Товары ветки одним запросом.
 *
 * Фильтр по `category_ids` (а не по `category_id`) намеренно: в документе это
 * цепочка «сама категория плюс все предки», поэтому выдача включает товары
 * вложенных подкатегорий. Раздел без собственных товаров иначе выглядел бы
 * пустым, хотя под ним их тысячи.
 */
export async function searchCategoryProducts(
  categoryId: number,
  query: string,
): Promise<{ products: AdminProductDoc[]; found: number; error?: string }> {
  const base = {
    collection: "products",
    q: query || "*",
    filter_by: `category_ids:=${categoryId}`,
    per_page: 50,
    sort_by: "created_at:desc",
  };

  let params: Record<string, string | number | undefined> = {
    ...base,
    query_by: "name,sku,company_name,search_text",
    query_by_weights: "4,4,2,1",
  };
  let result = await typesenseSearch<AdminProductDoc>(params, "admin");

  // Поля `search_text` и `created_at` появились в схеме позже коллекции: до
  // реиндекса запрос с ними отвечает ошибкой, а не пустой выдачей.
  if (result.error?.includes("search_text")) {
    params = { ...params, query_by: "name,sku,company_name", query_by_weights: "4,4,2" };
    result = await typesenseSearch<AdminProductDoc>(params, "admin");
  }
  if (result.error?.includes("created_at")) {
    params = { ...params, sort_by: undefined };
    result = await typesenseSearch<AdminProductDoc>(params, "admin");
  }
  if (result.error) return { products: [], found: 0, error: result.error };

  return {
    products: (result.hits ?? []).map((hit) => hit.document),
    found: result.found ?? 0,
  };
}
