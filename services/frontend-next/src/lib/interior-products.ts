/**
 * Товары сборного интерьера: что уже привязано и где искать новое.
 *
 * Порт той части static/js/expert-idea.js, которая ходит в сеть за товарами.
 * Интерьер хранит идентификаторы, а не снимки карточек: он ведёт покупателя в
 * каталог, и цена с наличием должны быть сегодняшними. Этим он отличается от
 * блока-ссылки в статье (`lib/article-picker.ts`), где снимок как раз нужен —
 * статья обязана рисоваться и после того, как товар сняли с продажи. Отсюда и
 * два разных поиска по одной коллекции: у них разный ответ на вопрос «что
 * сохранить».
 *
 * Ключ поиска публичный (`/api/search/key`): специалист собирает интерьер из
 * чужих товаров, витрина для него общая. Фильтр `is_public:true` — не защита, а
 * смысл: привязать к интерьеру снятый с публикации товар значит поставить в
 * него ссылку в никуда.
 */

import { apiFetch } from "./auth-client";
import type { LinkedProductRow } from "./portfolio-project";
import { typesenseSearch } from "./typesense";

/** Сколько товаров показывает шторка выбора за раз. */
export const PICKER_PAGE_SIZE = 12;

/**
 * Товар в интерьере, в выдаче выбора и на плитке каталога специалиста.
 *
 * Полей стало больше, чем нужно шторке выбора: старая цена, признак скидки,
 * артикул и единица приехали вместе с экраном `/expert/catalog`, где цена — это
 * не одно число, а «сколько сейчас, сколько было и на сколько дешевле».
 * Шторка их просто не читает. Второй карточки при этом заводить нельзя: обе
 * рисуют один и тот же товар из одной и той же коллекции, и разойдясь, они
 * разошлись бы в том, что человек считает ценой.
 */
export type PickedProduct = {
  id: number;
  name: string;
  price: number | null;
  imageUrl: string;
  category: string;
  /** Цена до скидки. `null` — скидки нет или её нечем показать. */
  oldPrice: number | null;
  hasDiscount: boolean;
  sku: string;
  /** «шт», «м²», «кг». Пустая строка — поле не приехало (документы до реиндекса). */
  unit: string;
  /** Компания-владелец. `null` — не приехала (избранное, старый ответ api-server). */
  companyId: number | null;
};

/** Документ товара в Typesense. Поля те же, что читал оригинал. */
type ProductDoc = {
  id?: number | string;
  product_id?: number | string;
  name?: string;
  price?: number | null;
  thumbnail_url?: string;
  image_thumbnail?: string;
  image_url?: string;
  category_name?: string;
  old_price?: number | null;
  has_discount?: boolean;
  /** У избранного из api-server скидка приезжает процентом, а не флагом. */
  discount_percent?: number | null;
  sku?: string | null;
  unit?: string | null;
  company_id?: number | string | null;
};

/**
 * Приведение строки к карточке.
 *
 * Идентификатор обязательно числом: Typesense отдаёт его строкой, api-server —
 * числом, и без приведения товар, уже стоящий в интерьере, во второй раз
 * выглядел бы новым. Строка без идентификатора отбрасывается вызывающим кодом:
 * товар, который некуда привязать, показывать незачем.
 */
export function normalizeProduct(raw: ProductDoc | LinkedProductRow): PickedProduct | null {
  const row = raw as ProductDoc & { product?: ProductDoc };
  const source = row.product ?? row;
  const rawId = source.id ?? source.product_id ?? row.product_id;
  if (rawId == null) return null;
  const id = Number(rawId);
  if (!Number.isFinite(id)) return null;

  const price = typeof source.price === "number" ? source.price : null;
  const oldPrice = typeof source.old_price === "number" ? source.old_price : null;
  const companyId = Number(source.company_id);

  return {
    id,
    name: source.name || "Без названия",
    price,
    imageUrl: source.thumbnail_url || source.image_thumbnail || source.image_url || "",
    category: source.category_name || "",
    oldPrice,
    // Один вопрос, три ответа: у Typesense это флаг `has_discount`, у
    // api-server — `discount_percent`, а в избранном бывает только пара цен.
    // Сводим здесь, чтобы карточка не разбиралась, откуда приехал товар.
    hasDiscount:
      source.has_discount === true ||
      (source.discount_percent ?? 0) > 0 ||
      (oldPrice !== null && price !== null && oldPrice > price),
    sku: source.sku || "",
    unit: source.unit || "",
    companyId: source.company_id != null && companyId > 0 ? companyId : null,
  };
}

export function formatPrice(price: number | null): string {
  if (price == null || price === 0) return "—";
  return `${price.toLocaleString("ru-RU", { maximumFractionDigits: 0 })} ₽`;
}

export type ProductPage = { items: PickedProduct[]; total: number };

/**
 * Чем сузить и насколько крупно нарезать выдачу каталога.
 *
 * Оба поля необязательны, и без них `searchCatalog` ведёт себя ровно так, как
 * вела до появления экрана `/expert/catalog`: весь публичный каталог порциями
 * по `PICKER_PAGE_SIZE`. Шторка выбора товаров в интерьере на этом и стоит.
 */
export type CatalogSearchOptions = {
  /** Точное имя категории из фасета `category_name`. */
  category?: string;
  /** Размер порции. По умолчанию `PICKER_PAGE_SIZE`. */
  perPage?: number;
};

/**
 * Поиск по каталогу.
 *
 * `query_by`, веса и сортировку задаёт пресет Typesense (заводится в админке),
 * поэтому здесь их нет. Пресета два: пустой запрос ранжировать нечем — для
 * него листинговый, поисковый включается, только когда в строке что-то есть.
 *
 * Дальше три отступления подряд, и каждое — про индекс, который мог не догнать
 * код: пресета ещё нет, поля `search_text` ещё нет, поля `created_at` ещё нет.
 * Все три перенесены из оригинала дословно: выдача без сортировки лучше
 * пустого экрана с ошибкой в консоли.
 *
 * Категория приезжает в фильтр **в обратных кавычках**, и это не косметика.
 * Оригинал (`static/js/catalog.js`) склеивал `category_name:=${значение}` как
 * есть, а категории называются «Мягкая мебель» и «Двери и фурнитура»: пробел
 * обрывал выражение, и фильтр либо не находил ничего, либо ронял запрос.
 */
export async function searchCatalog(
  query: string,
  page: number,
  options: CatalogSearchOptions = {},
): Promise<ProductPage> {
  const filterParts = ["is_public:true"];
  if (options.category) filterParts.push(`category_name:=\`${options.category}\``);

  const base: Record<string, string | number | undefined> = {
    collection: "products",
    q: query || "*",
    filter_by: filterParts.join(" && "),
    per_page: options.perPage ?? PICKER_PAGE_SIZE,
    page,
  };

  let params: Record<string, string | number | undefined> = {
    ...base,
    preset: query ? "site_product_search" : "site_product_listing",
  };
  let result = await typesenseSearch<ProductDoc>(params, "public");

  if (result.error?.includes("preset")) {
    params = {
      ...base,
      query_by: "name,search_text",
      query_by_weights: "4,1",
      sort_by: "created_at:desc",
    };
    result = await typesenseSearch<ProductDoc>(params, "public");
  }
  if (result.error?.includes("search_text")) {
    params = { ...params, query_by: "name", query_by_weights: "1" };
    result = await typesenseSearch<ProductDoc>(params, "public");
  }
  if (result.error?.includes("created_at")) {
    params = { ...params, sort_by: undefined };
    result = await typesenseSearch<ProductDoc>(params, "public");
  }
  if (result.error) throw new Error(result.error);

  return {
    items: (result.hits ?? [])
      .map((hit) => normalizeProduct(hit.document))
      .filter((product): product is PickedProduct => product !== null),
    total: result.found ?? 0,
  };
}

/**
 * Избранное специалиста — целиком.
 *
 * Поиск и разбивка по страницам считаются на клиенте: избранное это личный
 * список, а не каталог, и просить у сервера его вторую страницу дороже, чем
 * привезти его весь.
 *
 * Но привезти весь — значит обойти страницы ручки, а не взять первую. Раньше
 * здесь стоял один запрос без параметров, то есть ровно двадцать товаров по
 * умолчанию `page_size`: у кого избранного больше, тот двадцать первый и
 * дальше не видел нигде — ни в шторке интерьера, ни в отметках каталога.
 * Обход по сотне за раз — то, что делал `loadFavoriteIds` в
 * `static/js/catalog.js`; здесь он один на все экраны.
 *
 * Молчание сервера — пустой список, а не исключение: отметки избранного
 * необязательны, и каталог обязан открываться без них.
 */
const FAVORITES_PAGE_SIZE = 100;

export async function fetchFavorites(): Promise<PickedProduct[]> {
  const items: PickedProduct[] = [];
  let page = 1;
  let pages = 1;

  do {
    const res = await apiFetch(
      `/api/favorites/?page=${page}&page_size=${FAVORITES_PAGE_SIZE}`,
    );
    if (!res || !res.ok) return items;
    const data = await res.json().catch(() => null);
    const rows = Array.isArray(data) ? data : ((data?.items as unknown[]) ?? []);
    for (const row of rows) {
      const product = normalizeProduct(row as LinkedProductRow);
      if (product) items.push(product);
    }
    pages = Math.max(1, Number(data?.pages) || 1);
    page += 1;
  } while (page <= pages);

  return items;
}

/**
 * Привязка товаров к интерьеру: ручка принимает весь список целиком, а не
 * добавление и удаление по одному. Значит и снятый товар уезжает тем же
 * запросом, что добавленный, — отдельного DELETE здесь нет.
 */
export async function saveProducts(
  projectId: number,
  productIds: number[],
): Promise<void> {
  const res = await apiFetch(`/api/projects/me/${projectId}/products`, {
    method: "PUT",
    body: { product_ids: productIds },
  });
  if (!res || !res.ok) throw new Error("Не удалось сохранить товары интерьера");
}

/** Одинаковые ли наборы товаров. Порядок привязки ничего не значит. */
export function sameProducts(a: PickedProduct[], b: PickedProduct[]): boolean {
  if (a.length !== b.length) return false;
  const left = a.map((product) => product.id).sort((x, y) => x - y);
  const right = b.map((product) => product.id).sort((x, y) => x - y);
  return left.every((id, index) => id === right[index]);
}
