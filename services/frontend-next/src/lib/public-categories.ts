import { cache } from "react";

import {
  buildCategoryTree,
  categoryFacts,
  neighbourPage,
  numberOf,
  type CategoryFacts,
  type CategoryTree,
  type PublicCategory,
} from "./public-categories-logic";
import { isCountryName } from "./product-seo";
import { categoryPath, productPath } from "./public-url";
import { serverMultiSearch } from "./search-server";

export {
  categoryIntro,
  categoryTrail,
  priceRange,
  productCount,
  type CategoryFacts,
  type CategoryTree,
  type PublicCategory,
} from "./public-categories-logic";

/**
 * Публичные категории каталога: дерево, листинг товаров и адреса для карты.
 *
 * Всё приходит из Typesense публичным ключом, тем же, что собирает карту
 * сайта, — поэтому категория показывает ровно те товары, чьи адреса лежат в
 * `sitemap.xml` (`is_public:true` зашит в ключ). REST-ленту `/products/feed`
 * сюда не взяли: её порядок новый на каждое открытие, а курсор живёт два часа,
 * и вторая страница категории у краулера каждый раз была бы другой.
 *
 * Чистая часть (дерево, путь, подписи) — в `public-categories-logic.ts`, её
 * проверяет `tests/public-categories.test.mjs`.
 *
 * **Дерево держится в модуле десять минут.** Его читают каталог, каждая
 * категория, каждый товар (крошки) и карта сайта, а меняется оно раз в
 * импорт. Неудача не кэшируется: прошлое удачное дерево отдаётся дальше, а
 * следующий запрос пробует снова — как у карты сайта.
 */

const TREE_TTL_MS = 10 * 60 * 1000;
const SEARCH_TIMEOUT_MS = 4000;

/** Товаров на странице категории. Кратно 2, 3 и 4 — сетке на всех ширинах. */
export const CATEGORY_PAGE_SIZE = 48;

/**
 * Глубже страницы листинга не открываются. Typesense отдаёт любую страницу, но
 * в индекс сотая страница «Освещения» ничего не добавит, а каждый товар и так
 * достижим из своей подкатегории за несколько страниц.
 */
export const CATEGORY_MAX_PAGE = 50;

/** Соседей в блоке «Ещё в разделе» на странице товара. */
export const NEIGHBOURS = 8;

export type CategoryProduct = {
  id: number;
  name: string;
  path: string;
  price: number | null;
  oldPrice: number | null;
  hasOwnSale: boolean;
  image: string | null;
  company: string;
  unit: string;
  inStock: boolean;
};

export type CategoryListing = { items: CategoryProduct[]; found: number };

type Json = Record<string, unknown>;

async function fetchTree(): Promise<CategoryTree | null> {
  const results = await serverMultiSearch(
    "/api/search/key",
    [
      {
        collection: "catalog",
        q: "*",
        filter_by: "type:=category",
        per_page: 250,
        include_fields: "id,name,parent_id,sort_order,thumbnail_url",
      },
      {
        collection: "products",
        q: "*",
        per_page: 0,
        facet_by: "category_ids",
        max_facet_values: 1000,
      },
    ],
    SEARCH_TIMEOUT_MS,
  );
  if (!results) return null;
  const [catalog, products] = results as [Json | null, Json | null];
  const hits = Array.isArray(catalog?.hits) ? (catalog.hits as Json[]) : null;
  const facets = Array.isArray(products?.facet_counts) ? (products.facet_counts as Json[]) : null;
  if (!hits || !facets) return null;
  const facet = facets.find((f) => f.field_name === "category_ids");
  const counts = Array.isArray(facet?.counts) ? (facet.counts as Json[]) : [];
  const tree = buildCategoryTree(
    hits.map((hit) => (hit.document ?? {}) as Json),
    counts,
    categoryPath,
  );
  return tree.byId.size ? tree : null;
}

let lastGood: { tree: CategoryTree; at: number } | null = null;
let inflight: Promise<CategoryTree | null> | null = null;

/** Дерево категорий с товарами. `null` — поиск не ответил и прошлого дерева нет. */
export async function loadCategoryTree(): Promise<CategoryTree | null> {
  if (lastGood && Date.now() - lastGood.at < TREE_TTL_MS) return lastGood.tree;
  inflight ??= fetchTree()
    .then((tree) => {
      if (tree) lastGood = { tree, at: Date.now() };
      return tree ?? lastGood?.tree ?? null;
    })
    .catch(() => lastGood?.tree ?? null)
    .finally(() => {
      inflight = null;
    });
  return inflight;
}

function toProduct(doc: Json): CategoryProduct | null {
  const id = numberOf(doc.id);
  const name = typeof doc.name === "string" ? doc.name.trim() : "";
  if (id === null || !Number.isInteger(id) || id <= 0 || !name) return null;
  const quantity = numberOf(doc.quantity);
  return {
    id,
    name,
    path: productPath(id, name),
    price: numberOf(doc.price),
    oldPrice: numberOf(doc.old_price),
    hasOwnSale: doc.has_discount === true,
    image:
      typeof doc.image_thumbnail === "string" && doc.image_thumbnail ? doc.image_thumbnail : null,
    company: typeof doc.company_name === "string" ? doc.company_name : "",
    unit: typeof doc.unit === "string" ? doc.unit : "",
    // `quantity: null` — «под заказ», это не «нет в наличии».
    inStock: doc.in_stock !== false || quantity === null,
  };
}

/**
 * Страница товаров категории со всеми подкатегориями.
 *
 * Порядок — `feed_rank`, тот же, что у ленты приложения: он чередует
 * поставщиков, и одна компания не занимает всю первую страницу. В отличие от
 * ленты он стабилен между запросами, поэтому вторая страница у краулера
 * сегодня и завтра — одна и та же.
 */
export async function loadCategoryProducts(
  categoryId: number,
  page: number,
  perPage: number = CATEGORY_PAGE_SIZE,
): Promise<CategoryListing | null> {
  const results = await serverMultiSearch(
    "/api/search/key",
    [
      {
        collection: "products",
        q: "*",
        filter_by: `category_ids:=[${categoryId}]`,
        sort_by: "feed_rank(missing_values:last):asc,created_at:desc",
        per_page: perPage,
        page,
        include_fields:
          "id,name,price,old_price,has_discount,image_thumbnail,company_name,unit,in_stock,quantity",
      },
    ],
    SEARCH_TIMEOUT_MS,
  );
  const result = results?.[0] as Json | null | undefined;
  if (!result || !Array.isArray(result.hits)) return null;
  const items = (result.hits as Json[])
    .map((hit) => toProduct((hit.document ?? {}) as Json))
    .filter((item): item is CategoryProduct => item !== null);
  return { items, found: numberOf(result.found) ?? items.length };
}

/**
 * Сводка раздела для вводного абзаца и описания: один запрос с фасетами, без
 * товаров. `null` — поиск не ответил; страница тогда просто без абзаца.
 * `cache` — метаданные и страница спрашивают её в одном рендере.
 */
export const loadCategoryFacts = cache(
  async (categoryId: number, hasChildren: boolean): Promise<CategoryFacts | null> => {
    const results = await serverMultiSearch(
      "/api/search/key",
      [
        {
          collection: "products",
          q: "*",
          filter_by: `category_ids:=[${categoryId}]`,
          per_page: 0,
          facet_by: "price,unit,company_name,brand,has_discount",
          max_facet_values: 20,
        },
      ],
      SEARCH_TIMEOUT_MS,
    );
    const result = results?.[0] as Json | null | undefined;
    if (!result || !Array.isArray(result.facet_counts)) return null;
    return categoryFacts(
      result.facet_counts,
      numberOf(result.found) ?? 0,
      isCountryName,
      hasChildren,
    );
  },
);

/**
 * Соседи товара по категории — для блока «Ещё в разделе». Какая страница
 * раздела выпадает товару — `neighbourPage`.
 */
export async function loadNeighbours(
  category: PublicCategory,
  productId: number,
): Promise<CategoryProduct[]> {
  // На один больше: сам товар может попасть в свою же страницу.
  const perPage = NEIGHBOURS + 1;
  const page = neighbourPage(productId, category.count, perPage);
  const listing = await loadCategoryProducts(category.id, page, perPage);
  return (listing?.items ?? []).filter((item) => item.id !== productId).slice(0, NEIGHBOURS);
}

/** Адреса категорий для карты сайта. `null` — поиск не ответил. */
export async function listPublicCategoryPaths(): Promise<string[] | null> {
  const tree = await loadCategoryTree();
  if (!tree) return null;
  const paths: string[] = [];
  const walk = (ids: number[]) => {
    for (const id of ids) {
      const category = tree.byId.get(id);
      if (!category) continue;
      paths.push(category.path);
      walk(category.children);
    }
  };
  walk(tree.roots);
  return paths;
}
