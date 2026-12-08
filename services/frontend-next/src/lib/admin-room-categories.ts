/**
 * Привязка категорий к комнатам — дерево каталога, связи и товары категории.
 *
 * Комнаты и их состав приезжают одним запросом из `admin-rooms.ts`; здесь —
 * вторая половина вопроса: какие категории вообще есть, какие из них уже
 * привязаны и что в них лежит.
 *
 * **Привязка идёт пакетной ручкой.** `POST /rooms/{id}/categories` с массивом
 * `category_ids` существует и проверяет весь набор разом; оригинал звал по
 * запросу на каждую категорию. Двадцать отмеченных категорий это двадцать
 * запросов и двадцать поводов остановиться на середине с половиной привязанных.
 *
 * **Родитель и его ребёнок в одной комнате несовместимы.** `find_blocked_by_
 * ancestor` отвечает отказом 400, если в комнате уже есть предок добавляемой
 * категории: товары дочерней и так попадают в выдачу комнаты по цепочке
 * `category_ids`. Экран это правило показывает заранее, а не после отказа: у
 * такой категории кнопка «Добавить» гаснет и рядом стоит причина.
 *
 * Клиентский модуль.
 */

import { apiFetch, errorFrom } from "./auth-client";
import { typesenseSearch } from "./typesense";

/** Узел дерева каталога — `CategoryTreeItem` api-server. */
export type CategoryNode = {
  id: number;
  name: string;
  parent_id: number | null;
  sort_order: number;
  image_url: string | null;
  thumbnail_url: string | null;
  icon: string | null;
  is_verified: boolean;
  product_count: number;
  subcategories?: CategoryNode[] | null;
};

/** Категория дерева, разложенная в плоский список с путём и глубиной. */
export type FlatCategory = {
  node: CategoryNode;
  /** «Мебель → Кухни → Гарнитуры»: по нему тоже ищут. */
  path: string;
  depth: number;
  childIds: number[];
  /** Цепочка предков от корня, ближайший последним. */
  ancestorIds: number[];
};

export async function fetchCategoryTree(): Promise<CategoryNode[]> {
  const res = await apiFetch("/api/categories");
  if (!res || !res.ok) throw new Error(await errorFrom(res, "Не удалось загрузить категории."));
  const data = (await res.json()) as CategoryNode[] | null;
  return Array.isArray(data) ? data : [];
}

/**
 * Дерево в плоский список.
 *
 * Плоский вид нужен всему экрану сразу: поиск идёт по полному пути, проверка
 * «в комнате уже есть предок» — по цепочке предков, а раскрытие узла — по
 * списку детей. Считать это три раза по дереву значило бы три обхода и три
 * места, где обход может разойтись.
 */
export function flattenCategories(tree: CategoryNode[]): FlatCategory[] {
  const flat: FlatCategory[] = [];

  const walk = (nodes: CategoryNode[], parentPath: string, depth: number, ancestors: number[]) => {
    for (const node of nodes) {
      const children = node.subcategories ?? [];
      flat.push({
        node,
        path: parentPath ? `${parentPath} → ${node.name}` : node.name,
        depth,
        childIds: children.map((child) => child.id),
        ancestorIds: ancestors,
      });
      if (children.length) {
        walk(children, parentPath ? `${parentPath} → ${node.name}` : node.name, depth + 1, [
          ...ancestors,
          node.id,
        ]);
      }
    }
  };

  walk(tree, "", 0, []);
  return flat;
}

export async function linkCategories(roomId: number, categoryIds: number[]): Promise<void> {
  const res = await apiFetch(`/api/rooms/${roomId}/categories`, {
    method: "POST",
    body: { category_ids: categoryIds },
  });
  if (!res || !res.ok) throw new Error(await errorFrom(res, "Не удалось привязать категории."));
}

export async function unlinkCategory(roomId: number, categoryId: number): Promise<void> {
  const res = await apiFetch(`/api/rooms/${roomId}/categories/${categoryId}`, {
    method: "DELETE",
  });
  if (!res || !(res.ok || res.status === 204)) {
    throw new Error(await errorFrom(res, "Не удалось отвязать категорию."));
  }
}

/**
 * Приоритет категорий внутри комнаты.
 *
 * `sort_order` считается от единицы, а не от нуля: так его пишет оригинал, и
 * так же его читает `room_rank_<id>` в Typesense. Меньше — выше в выдаче.
 */
export async function reorderRoomCategories(
  roomId: number,
  orderedCategoryIds: number[],
): Promise<void> {
  const res = await apiFetch(`/api/rooms/${roomId}/categories/reorder`, {
    method: "PATCH",
    body: orderedCategoryIds.map((id, index) => ({ category_id: id, sort_order: index + 1 })),
  });
  if (!res || !(res.ok || res.status === 204)) {
    throw new Error(await errorFrom(res, "Не удалось изменить порядок категорий."));
  }
}

/** Товар в предпросмотре категории. Поля — документ коллекции `products`. */
export type CategoryProduct = {
  id: string | number;
  name?: string | null;
  sku?: string | null;
  price?: number | null;
  image_thumbnail?: string | null;
  is_published?: boolean;
  /** Видят ли покупатели: плашку считает `productShelf`, а не `is_published`. */
  is_public?: boolean;
  is_nationwide?: boolean;
  city_ids?: number[];
  category_id?: number;
  company_id?: number | null;
};

/**
 * Товары категории — прямо из Typesense: списочной ручки у api-server нет.
 *
 * Фильтр по `category_ids` захватывает и подкатегории: поле хранит цепочку
 * «предок → категория товара», и потому отвечает на вопрос «что попадёт в
 * комнату», а не «что лежит ровно на этой полке».
 *
 * Ключ админский: товары черновиков публичный ключ не показывает, а решение
 * «привязывать ли полку» принимают в том числе по ним.
 */
export async function searchCategoryProducts(
  categoryId: number,
  query: string,
): Promise<{ items: CategoryProduct[]; total: number }> {
  const result = await typesenseSearch<CategoryProduct>(
    {
      collection: "products",
      q: query.trim() || "*",
      query_by: "name,sku,company_name,search_text",
      query_by_weights: "4,4,2,1",
      filter_by: `category_ids:=${categoryId}`,
      per_page: 50,
      sort_by: "created_at:desc",
    },
    "admin",
  );
  if (result.error) throw new Error(result.error);
  return {
    items: (result.hits ?? []).map((hit) => hit.document),
    total: result.found ?? 0,
  };
}

/** Адрес карточки товара: у товара компании она в её разделе админки. */
export function productHref(product: CategoryProduct): string {
  return product.company_id
    ? `/admin/companies/${product.company_id}/products/${product.id}`
    : `/expert/catalog/${product.id}`;
}
