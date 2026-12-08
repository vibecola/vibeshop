/**
 * Каталог товаров специалиста: категории, избранное и карточка товара.
 *
 * Порт сетевой части `static/js/catalog.js`, `static/js/favorites.js` и
 * `static/js/product-detail.js`. Сам поиск по каталогу сюда не переехал: он уже
 * живёт в `lib/interior-products.ts` (`searchCatalog`), потому что шторка
 * выбора товаров в интерьере ищет ровно то же самое ровно там же. Второй такой
 * функции быть не должно: разойдясь, они разошлись бы в том, какие товары
 * специалист вообще видит.
 *
 * Ключ поиска здесь публичный (`"public"`). Специалист смотрит чужие товары,
 * витрина для него общая, и `is_public:true` в фильтре — не защита, а смысл:
 * снятый с публикации товар в интерьер не привязать и покупателю не показать.
 */

import { apiFetch } from "./auth-client";
import { fetchFavorites, type PickedProduct } from "./interior-products";
import { typesenseSearch } from "./typesense";

/**
 * Порция ленты каталога — 24 плитки.
 *
 * Столько же, сколько на `/products`, и по той же причине: 24 делятся и на две
 * колонки телефона, и на три широкого экрана, а двенадцать это шесть рядов на
 * телефоне, то есть новый запрос на каждые три движения пальцем.
 */
export const CATALOG_PAGE_SIZE = 24;

// --- Категории ---------------------------------------------------------------

export type CatalogCategory = { name: string; count: number };

/**
 * Список категорий для фильтра — фасетом по `category_name`.
 *
 * Фасет, а не справочник категорий из api-server: так в списке только те
 * категории, где реально есть публичные товары, и он не расходится с тем, что
 * человек увидит в выдаче. Так же делал оригинал.
 *
 * Запрос **свой**, а не фасет в основном поиске, и это не экономия наоборот.
 * Выбранная категория стоит в `filter_by` основного запроса, а фасет считается
 * по отфильтрованной выборке: попросив его там, список категорий схлопнулся бы
 * до одной выбранной ровно в тот момент, когда из него нужно выбрать другую.
 *
 * Ответ кешируется в модуле на время жизни вкладки: категории заводят раз в
 * недели, а спрашивать их на каждый вход в раздел — это лишний поход перед
 * первой отрисовкой фильтра.
 */
let categoriesCache: CatalogCategory[] | null = null;

export async function loadCatalogCategories(): Promise<CatalogCategory[]> {
  if (categoriesCache) return categoriesCache;

  const result = await typesenseSearch<unknown>(
    {
      collection: "products",
      q: "*",
      query_by: "name",
      filter_by: "is_public:true",
      facet_by: "category_name",
      max_facet_values: 100,
      per_page: 0,
    },
    "public",
  );
  if (result.error) throw new Error(result.error);

  const counts = result.facet_counts?.[0]?.counts ?? [];
  const list = counts
    .filter((row) => Boolean(row.value))
    .map((row) => ({ name: row.value, count: row.count }))
    // По алфавиту, а не по числу товаров: в списке ищут знакомое слово, а не
    // самую большую категорию, и порядок «как в прошлый раз» тут дороже.
    .sort((a, b) => a.name.localeCompare(b.name, "ru"));

  categoriesCache = list;
  return list;
}

// --- Избранное ---------------------------------------------------------------

/**
 * Отметки избранного, общие на все три экрана раздела.
 *
 * Набор идентификаторов живёт в модуле, потому что вопрос «этот товар в
 * избранном?» задают три разных экрана подряд, а между ними ходят обычными
 * переходами роутера — то есть модуль переживает переход, а состояние
 * компонента нет. Без общего набора возврат из карточки в каталог показывал бы
 * пустое сердце на товаре, который только что добавили.
 *
 * Пишет в набор только `setFavorite`, и он же ходит в сеть: два места, где
 * отметка меняется, разошлись бы на первом же отказе сервера.
 */
let favoriteIds: Set<number> | null = null;

/** Что известно про избранное прямо сейчас, без похода в сеть. */
export function knownFavoriteIds(): Set<number> | null {
  return favoriteIds;
}

export async function loadFavoriteIds(): Promise<Set<number>> {
  if (favoriteIds) return favoriteIds;
  const items = await fetchFavorites();
  favoriteIds = new Set(items.map((product) => product.id));
  return favoriteIds;
}

/** Полное избранное списком. Заодно освежает набор отметок. */
export async function loadFavorites(): Promise<PickedProduct[]> {
  const items = await fetchFavorites();
  favoriteIds = new Set(items.map((product) => product.id));
  return items;
}

/**
 * Добавить или убрать товар. Бросает, если сервер отказал: экран обязан вернуть
 * сердце в прежнее состояние, а не оставить человека с отметкой, которой на
 * сервере нет.
 */
export async function setFavorite(productId: number, next: boolean): Promise<void> {
  const res = await apiFetch(`/api/favorites/${productId}`, {
    method: next ? "POST" : "DELETE",
  });
  if (!res || !res.ok) throw new Error("Не удалось изменить избранное");
  if (favoriteIds) {
    if (next) favoriteIds.add(productId);
    else favoriteIds.delete(productId);
  }
}

/**
 * Одиночная проверка для карточки товара.
 *
 * Дешевле, чем тянуть всё избранное ради одного ответа, и на прямой ссылке в
 * карточку набор ещё не загружен. Молчание сервера читается как «не в
 * избранном»: отметка не критична, и падать из-за неё карточке нечем.
 */
export async function checkFavorite(productId: number): Promise<boolean> {
  const res = await apiFetch(`/api/favorites/${productId}/check`);
  if (!res || !res.ok) return false;
  const data = await res.json().catch(() => null);
  return data?.is_favorite === true;
}

// --- Карточка товара ---------------------------------------------------------

export type CatalogPhoto = { url: string; thumbnail: string };

export type CatalogAttribute = { name: string; value: string };

export type CatalogProduct = {
  id: number;
  name: string;
  sku: string;
  price: number | null;
  oldPrice: number | null;
  discountPercent: number | null;
  unit: string;
  brand: string;
  description: string;
  categoryId: number | null;
  photos: CatalogPhoto[];
  attributes: CatalogAttribute[];
};

/** Что вернулось: сам товар, «нет такого» или беда со связью. */
export type ProductResult =
  | { status: "ok"; product: CatalogProduct }
  | { status: "not_found" }
  | { status: "error" };

type RawImage = { image_url?: string; thumbnail_url?: string | null };
type RawAttribute = {
  attribute_name?: string;
  display_value?: string;
  sort_order?: number;
};

/**
 * Товар по идентификатору.
 *
 * Ручка `/api/products/{id}` публичная и отдаёт только опубликованный товар
 * проверенной компании — иначе 404. Отсюда два следствия для экрана: плашки «Не
 * активен» из оригинала здесь не существует (такой товар просто не отдаётся), а
 * 404 это законный ответ, а не сбой, и рисовать на нём «проверьте соединение»
 * значит звать человека нажимать «Повторить» до посинения.
 *
 * **Характеристики берутся из `attributes`, а не из `search_attributes`.**
 * Оригинал читал второе поле, и его в ответе нет вовсе: блок характеристик на
 * старой странице был пуст всегда, у любого товара. Здесь читается то, что
 * ручка действительно отдаёт, — список пар с собственным порядком сортировки.
 */
export async function fetchCatalogProduct(productId: number): Promise<ProductResult> {
  let res: Response | null;
  try {
    res = await apiFetch(`/api/products/${productId}`);
  } catch {
    return { status: "error" };
  }
  if (!res) return { status: "error" };
  if (res.status === 404) return { status: "not_found" };
  if (!res.ok) return { status: "error" };

  const raw = (await res.json().catch(() => null)) as Record<string, unknown> | null;
  if (!raw) return { status: "error" };

  const images = Array.isArray(raw.images) ? (raw.images as RawImage[]) : [];
  const attributes = Array.isArray(raw.attributes) ? (raw.attributes as RawAttribute[]) : [];

  return {
    status: "ok",
    product: {
      id: Number(raw.id),
      name: (raw.name as string) || "Без названия",
      sku: (raw.sku as string) || "",
      price: num(raw.price),
      oldPrice: num(raw.old_price),
      discountPercent: num(raw.discount_percent),
      unit: (raw.unit as string) || "",
      brand: (raw.brand as string) || "",
      description: (raw.description as string) || "",
      categoryId: num(raw.category_id),
      photos: images
        .map((image) => ({
          url: image.image_url || "",
          // Миниатюра нужна ленте превью: гнать в неё полноразмерный снимок
          // значит скачать карточку дважды. Нет миниатюры — берём оригинал.
          thumbnail: image.thumbnail_url || image.image_url || "",
        }))
        .filter((photo) => photo.url),
      attributes: [...attributes]
        .sort((a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0))
        .map((attr) => ({
          name: attr.attribute_name || "",
          value: attr.display_value || "",
        }))
        .filter((attr) => attr.name && attr.value),
    },
  };
}

/**
 * Имя категории по идентификатору.
 *
 * Отдельным запросом, потому что карточка товара из api-server отдаёт только
 * `category_id`. Оригинал рисовал бейдж из `product.category_name`, которого в
 * ответе нет, — то есть категория на старой странице не показывалась никогда.
 * Запрос необязательный: не ответил — бейджа просто нет, карточка от этого не
 * ломается.
 */
export async function fetchCategoryName(categoryId: number): Promise<string> {
  const res = await apiFetch(`/api/categories/${categoryId}`);
  if (!res || !res.ok) return "";
  const data = await res.json().catch(() => null);
  return (data?.name as string) || "";
}

function num(value: unknown): number | null {
  const parsed = typeof value === "string" ? Number(value) : value;
  return typeof parsed === "number" && Number.isFinite(parsed) ? parsed : null;
}

// --- Подписи -----------------------------------------------------------------

/** «товар / товара / товаров» — русские правила, не `Intl.PluralRules`. */
export function pluralProducts(n: number): string {
  const abs = Math.abs(n) % 100;
  const last = abs % 10;
  if (abs > 10 && abs < 20) return "товаров";
  if (last > 1 && last < 5) return "товара";
  if (last === 1) return "товар";
  return "товаров";
}
