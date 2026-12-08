/**
 * Список товаров компании: запрос в Typesense, фасеты и фильтры.
 *
 * Порт логики static/js/products.js. Данные берутся из коллекции `products` по
 * scoped-ключу компании, а не из api-server: list-эндпоинта для товаров там нет
 * и не будет — выборки, фасеты и пагинация это работа поиска.
 */

import { percentOff } from "./company-discount-logic";
import { apiFetch } from "./auth-client";
import { cabinetProductScope, type ProductScope } from "./product-scope";
import {
  typesenseMultiSearch,
  typesenseSearch,
  type FacetCount,
  type SearchParams,
  type SearchResult,
} from "./typesense";

/**
 * Сколько плиток в порции ленты.
 *
 * Было 12 — половина экрана телефона в две колонки, то есть новый поход в
 * Typesense на каждые три движения пальцем. Двадцать четыре делятся и на две
 * колонки телефона, и на три-четыре широкого экрана, а весит порция столько
 * же: у карточки полтора десятка полей, и разница между двенадцатью и
 * двадцатью четырьмя документами в ответе меньше, чем стоимость лишнего
 * запроса вместе с ожиданием ответа.
 */
export const PAGE_SIZE = 24;
export const MAX_FACET_VALUES_COLLAPSED = 6;

/**
 * Фасеты для шторки фильтров. Числа у вкладок статуса сюда не входят: товар
 * без категории попадает и в «опубликован», и в «черновик» разом, поэтому их
 * считают отдельные счётчики (`statusPart` + `buildCounterSearch`), а не один
 * фасет по `is_published`.
 */
const BASE_FACETS = ["price", "category_name", "brand", "has_discount"];

/**
 * Характеристики товара — маской, а не поимённым списком из справочника.
 *
 * Поимённо их 280, и `facet_by` из них весит 8158 символов в URL-кодировке при
 * пределе строки запроса в 4000: обычная ручка такой запрос отвергала целиком.
 * Маска даёт тот же ответ за 88 символов — сверено на четырёх компаниях и с
 * поиском словом: набор непустых фасетов и все их счётчики совпадают с
 * поимённым списком. Разница только в пустых полях, которых поимённый список
 * возвращал двести с лишним штук, а шторка фильтров их и так отбрасывает
 * (`f.counts?.length`).
 *
 * Побочный выигрыш: справочник подписей больше не нужен для запроса, поэтому
 * первый поиск не ждёт похода в api-server за ним. Подписи нужны только
 * шторке, и она берёт их, когда они приедут.
 */
const ATTR_FACET_MASK = "attr_*";

/** Документ товара в Typesense — только поля, которые рисует карточка. */
export type ProductDoc = {
  id: number | string;
  name?: string;
  sku?: string;
  image_thumbnail?: string;
  price?: number | null;
  old_price?: number | null;
  has_discount?: boolean;
  is_published?: boolean;
  /**
   * Видят ли товар покупатели — `product_is_public` из api-server: опубликован,
   * категория есть и одобрена, компания проверена и не скрыта. Город сюда не
   * входит, его проверяет экран по карточке компании (`lib/visibility.ts`).
   */
  is_public?: boolean;
  /** Компания работает по всей России: города тогда не нужны. */
  is_nationwide?: boolean;
  /** Города компании. Пустой список без `is_nationwide` — ни одного города. */
  city_ids?: number[];
  /** `false` — остаток ноль. У товара без учёта остатков («под заказ») `true`. */
  in_stock?: boolean;
  is_custom?: boolean;
  product_group_id?: number | null;
  /**
   * `0` — товар без категории: папка поставщика ещё не сопоставлена, на
   * витрину он не выходит и черновиком компании не является — он ждёт.
   */
  category_id?: number;
  /** Сам раздел и все его предки: по ним фильтр «раздел со всеми подразделами». */
  category_ids?: number[];
  category_name?: string;
};

/**
 * `published` — на витрине, то есть правда видны покупателям. `hidden` —
 * опубликованы, но покупатели их не видят (NEC-412): раньше они лежали во
 * вкладке «На витрине», и компания не знала, что их нет в каталоге.
 */
export type StatusFilter = "all" | "published" | "hidden" | "disabled" | "uncategorized";
/**
 * Порядок списка. Дата — по `created_at` (единственное поле со `sort: true`
 * в схеме), цена — по `price`: числовые поля Typesense сортирует и без
 * флага. По названию не сортируем: строка без `sort: true` этого не умеет.
 */
export type SortOrder = "newest" | "oldest" | "price_asc" | "price_desc";

export const SORT_OPTIONS: { value: SortOrder; title: string }[] = [
  { value: "newest", title: "Сначала новые" },
  { value: "oldest", title: "Сначала старые" },
  { value: "price_asc", title: "Сначала дешёвые" },
  { value: "price_desc", title: "Сначала дорогие" },
];

export type ProductsQuery = {
  page: number;
  search: string;
  status: StatusFilter;
  sort: SortOrder;
  priceMin: number | null;
  priceMax: number | null;
  hasDiscount: boolean;
  /** Только товары, которых нет в наличии: плитка это состояние показывает, а отбора не было. */
  outOfStock: boolean;
  /** field_name → выбранные значения. */
  facets: Record<string, string[]>;
  /**
   * Папка поставщика (`source_category_norm`) — фильтр по ссылке из очереди
   * категорий и из отчёта импорта. `null` — фильтра нет.
   */
  folder: string | null;
};

/** Сколько товаров в каждой вкладке статуса при текущем поиске и фильтрах. */
export type StatusCounts = {
  all: number;
  published: number;
  hidden: number;
  draft: number;
  uncategorized: number;
};

export type ProductsPage = {
  products: ProductDoc[];
  found: number;
  totalPages: number;
  facetCounts: FacetCount[];
  /**
   * Числа у вкладок статуса. `null` — спросили и не посчиталось, вкладки тогда
   * рисуются без чисел. `undefined` — не спрашивали вовсе (дозагрузка ленты), и
   * это другое: показанные числа надо оставить как есть, а не стирать.
   */
  statusCounts?: StatusCounts | null;
};

export const EMPTY_QUERY: ProductsQuery = {
  page: 1,
  search: "",
  status: "all",
  sort: "newest",
  priceMin: null,
  priceMax: null,
  hasDiscount: false,
  outOfStock: false,
  facets: {},
  folder: null,
};

/**
 * Начальный запрос из адреса: сюда ведут ссылки очереди категорий (`?folder=`)
 * и отчёта импорта (`?status=uncategorized`, `?status=disabled` — черновики).
 *
 * Читает его сервер и отдаёт пропом, а не эффект в браузере: эффект срабатывал
 * после первого поиска, и страница по такой ссылке искала дважды — сначала
 * весь каталог, потом папку.
 */
export function initialProductsQuery(params: {
  folder?: string | string[];
  status?: string | string[];
  page?: string | string[];
}): ProductsQuery {
  const folder = typeof params.folder === "string" ? params.folder : "";
  return {
    ...EMPTY_QUERY,
    folder: folder || null,
    status:
      params.status === "uncategorized" || params.status === "disabled"
        ? params.status
        : EMPTY_QUERY.status,
    page: pageFromParam(params.page),
  };
}

/**
 * `?page=` из адреса. Его пишет список на широком экране: карточка товара
 * открывается полной навигацией, и без номера в адресе «назад» возвращал бы на
 * первую страницу из двадцати. Мусор и ноль — первая страница.
 */
export function pageFromParam(value: string | string[] | undefined): number {
  const n = typeof value === "string" && /^\d+$/.test(value) ? Number(value) : 1;
  return n >= 1 ? n : 1;
}

/** Русские названия attr_*-полей: `{ attr_tsvet: 'Цвет' }`. */
export async function loadAttrLabels(): Promise<Record<string, string>> {
  try {
    const res = await apiFetch("/api/search/attr-labels");
    if (!res || !res.ok) return {};
    return (await res.json()) as Record<string, string>;
  } catch {
    // Без справочника фасеты просто покажут имена полей — это лучше, чем
    // уронить весь список из-за подписей.
    return {};
  }
}

export function labelForField(
  field: string,
  attrLabels: Record<string, string>,
): string {
  if (attrLabels[field]) return attrLabels[field];
  switch (field) {
    case "brand":
      return "Бренд";
    case "category_name":
      return "Категория";
    case "price":
      return "Цена";
    case "has_discount":
      return "Скидка";
    default:
      return field;
  }
}

export function countActiveFilters(query: ProductsQuery): number {
  let n = 0;
  if (query.priceMin !== null || query.priceMax !== null) n++;
  if (query.hasDiscount) n++;
  if (query.outOfStock) n++;
  for (const values of Object.values(query.facets)) n += values.length;
  return n;
}

/**
 * Условия выборки без фильтра по статусу.
 *
 * Статус отделён от остальных условий не для красоты: числа у вкладок
 * «Опубликованы» и «Черновики» обязаны считаться по тому же поиску и тем же
 * фильтрам, но БЕЗ выбранной вкладки — иначе на вкладке черновиков в счётчике
 * опубликованных стоял бы ноль.
 */
function buildFilterParts(query: ProductsQuery, scope: ProductScope): string[] {
  const parts: string[] = [];
  // Компания называется, только когда ключ поиска её не знает. Компанейский
  // ключ уже сужен до своей компании, и фильтр поверх него был бы вторым
  // замком на той же двери; админский не сужен ничем, и без этой строки экран
  // показал бы весь каталог площадки.
  if (scope.companyId !== null) parts.push(`company_id:=${scope.companyId}`);
  if (query.folder) {
    parts.push(`source_category_norm:=\`${query.folder.replace(/`/g, "\\`")}\``);
  }
  if (query.hasDiscount) parts.push("has_discount:true");
  if (query.outOfStock) parts.push("in_stock:false");
  if (query.priceMin !== null && !Number.isNaN(query.priceMin)) {
    parts.push(`price:>=${query.priceMin}`);
  }
  if (query.priceMax !== null && !Number.isNaN(query.priceMax)) {
    parts.push(`price:<=${query.priceMax}`);
  }
  for (const [field, values] of Object.entries(query.facets)) {
    if (!values.length) continue;
    // Обратные кавычки экранируются: значение фасета — произвольный текст из
    // карточки товара, и незакрытая кавычка ломает весь filter_by.
    const list = values.map((v) => `\`${String(v).replace(/`/g, "\`")}\``).join(",");
    parts.push(`${field}:=[${list}]`);
  }
  return parts;
}

/**
 * Статусы взаимоисключающие, и числа складываются в «Все». Товар без категории
 * ни на витрине, ни черновик компании: он ждёт, пока папку поставщика
 * сопоставят, и лежит отдельной вкладкой (category_id 0 — «ждёт категории»).
 *
 * «На витрине» и «Не видны» делит `is_public`. Кроме случая, когда витрину
 * закрыла сама компания (`shelfBlocked`): без города в индексе у товара
 * `is_public` остаётся `true`, а в ленте его всё равно нет. Тогда на витрине
 * нет ничего, и все опубликованные — «не видны». `category_id:<0` — условие,
 * которому не отвечает ни один документ: id категории отрицательным не бывает.
 */
function statusPart(status: StatusFilter, shelfBlocked: boolean): string | null {
  if (status === "published") {
    return shelfBlocked ? "category_id:<0" : "is_public:true && category_id:>0";
  }
  if (status === "hidden") {
    return shelfBlocked
      ? "is_published:true && category_id:>0"
      : "is_published:true && is_public:false && category_id:>0";
  }
  if (status === "disabled") return "is_published:false && category_id:>0";
  if (status === "uncategorized") return "category_id:=0";
  return null;
}

/**
 * Параметры, работоспособность которых выясняется на первом запросе и потом не
 * перепроверяется.
 *
 * Коллекция в Typesense может отставать от кода: поля `created_at` и
 * `search_text` появились позже, и до реиндекса запрос с ними отвечает ошибкой.
 * Оригинал откатывался на урезанный набор и запоминал результат — здесь то же
 * самое, иначе каждый ввод буквы в поиск стоил бы двух запросов.
 */
/** Не `null` — только после отката: маска `attr_*` коллекции не по зубам. */
let cachedFacetBy: string | null = null;
let cachedSortBy: string | null = "created_at:desc";
let cachedQueryBy = "name,sku,search_text";
let cachedQueryByWeights: string | null = "4,2,1";

function facetByList(): string {
  return cachedFacetBy ?? [...BASE_FACETS, ATTR_FACET_MASK].join(",");
}

/**
 * Основной поиск: сама выдача и фасеты для шторки фильтров. Числа у вкладок
 * статуса в нём не считаются — см. `buildCounterSearch`.
 */
function buildMainSearch(
  query: ProductsQuery,
  scope: ProductScope,
  shelfBlocked: boolean,
): SearchParams {
  const dateSortDir = query.sort === "oldest" ? "asc" : "desc";
  const parts = buildFilterParts(query, scope);
  const status = statusPart(query.status, shelfBlocked);
  if (status) parts.push(status);

  const main: SearchParams = {
    collection: "products",
    q: query.search || "*",
    query_by: cachedQueryBy,
    query_by_weights: cachedQueryByWeights ?? undefined,
    per_page: PAGE_SIZE,
    page: query.page,
    facet_by: facetByList(),
    max_facet_values: 50,
  };
  if (query.sort === "price_asc" || query.sort === "price_desc") {
    main.sort_by = `price:${query.sort === "price_asc" ? "asc" : "desc"}`;
  } else if (cachedSortBy) {
    main.sort_by = cachedSortBy.replace(/(asc|desc)$/, dateSortDir);
  }
  if (parts.length) main.filter_by = parts.join(" && ");
  return main;
}

/**
 * Счётчик одной вкладки статуса: тот же поиск и те же фильтры, но со своим
 * статусом вместо выбранного. Документы ему не нужны совсем, поэтому
 * `per_page: 1` и одно поле — меньше Typesense отдать не умеет.
 */
function buildCounterSearch(
  query: ProductsQuery,
  scope: ProductScope,
  own: string,
): SearchParams {
  return {
    collection: "products",
    q: query.search || "*",
    query_by: cachedQueryBy,
    query_by_weights: cachedQueryByWeights ?? undefined,
    per_page: 1,
    include_fields: "id",
    filter_by: [...buildFilterParts(query, scope), own].join(" && "),
  };
}

type Options = {
  /**
   * Спрашивать ли числа у вкладок статуса. От номера страницы они не зависят,
   * поэтому дозагрузка ленты их не запрашивает: три лишних поиска в пакете на
   * каждую порцию ленты не нужны никому.
   */
  withStatusCounts?: boolean;
  /**
   * Чьи товары ищем. По умолчанию кабинет: свой ключ, своя компания из ключа.
   * Админке нужен свой ключ и имя компании в фильтре — см. `product-scope.ts`.
   */
  scope?: ProductScope;
  /**
   * Витрину закрыла компания целиком: не проверена, скрыта или без города
   * (`companyHiddenReasons`). Тогда ни один товар не считается «на витрине».
   */
  shelfBlocked?: boolean;
};

export async function searchCompanyProducts(
  query: ProductsQuery,
  options: Options = {},
): Promise<ProductsPage> {
  const wantCounts = options.withStatusCounts ?? true;
  const scope = options.scope ?? cabinetProductScope();
  const shelfBlocked = options.shelfBlocked ?? false;

  // Счётчики, а не один фасет по `is_published`: фасет не отличает товар без
  // категории — он попал бы разом и в «опубликован», и в «черновик» — поэтому
  // каждая вкладка считается своим запросом с `statusPart`.
  const countStatuses: Exclude<StatusFilter, "all">[] = [
    "published",
    "hidden",
    "disabled",
    "uncategorized",
  ];

  // Выдача и счётчики уходят одним пакетом, а не четырьмя GET подряд: числа у
  // вкладок нельзя вывести из одной выдачи, но и платить за каждое отдельным
  // походом незачем. Дозагрузка ленты шлёт пакет из одного поиска.
  async function load() {
    const [main, ...counters] = await typesenseMultiSearch<ProductDoc>(
      [
        buildMainSearch(query, scope, shelfBlocked),
        ...(wantCounts
          ? countStatuses.map((s) =>
              buildCounterSearch(query, scope, statusPart(s, shelfBlocked) as string),
            )
          : []),
      ],
      scope.searchKeyScope,
    );
    return { main: main ?? { error: "Пустой ответ поиска" }, counters };
  }

  let { main: result, counters } = await load();

  // Откаты по одному: каждый снимает с запроса поле, которого нет в коллекции,
  // и повторяет все поиски — счётчики собраны из тех же кэшей и отвалились бы
  // на том же поле.
  if (result.error?.includes("created_at")) {
    cachedSortBy = null;
    ({ main: result, counters } = await load());
  }
  if (result.error?.includes("search_text")) {
    cachedQueryBy = "name,sku";
    cachedQueryByWeights = "4,2";
    ({ main: result, counters } = await load());
  }
  if (result.error?.toLowerCase().includes("facet")) {
    cachedFacetBy = BASE_FACETS.join(",");
    ({ main: result, counters } = await load());
  }

  if (result.error) throw new Error(result.error);

  const found = result.found ?? 0;
  return {
    products: (result.hits ?? []).map((hit) => hit.document),
    found,
    totalPages: Math.max(1, Math.ceil(found / PAGE_SIZE)),
    facetCounts: result.facet_counts ?? [],
    statusCounts: !wantCounts ? undefined : statusCounts(counters),
  };
}

/**
 * Числа у вкладок из параллельных счётчиков: `found` каждого — то самое число,
 * «Все» — их сумма. `null` — хоть один счётчик не посчитался, и вкладки тогда
 * рисуются без чисел: нарисованный ноль читался бы как «черновиков нет».
 */
function statusCounts(counters: SearchResult<ProductDoc>[]): StatusCounts | null {
  if (counters.length !== 4 || counters.some((c) => c.error || typeof c.found !== "number")) {
    return null;
  }
  const [published, hidden, draft, uncategorized] = counters.map((c) => c.found as number);
  return {
    published,
    hidden,
    draft,
    uncategorized,
    all: published + hidden + draft + uncategorized,
  };
}

/** Несколько товаров одной папки поставщика — для шторки выбора полки. */
export async function searchFolderPreview(
  norm: string,
  scope: ProductScope = cabinetProductScope(),
  limit = 5,
): Promise<ProductDoc[]> {
  const parts = scope.companyId !== null ? [`company_id:=${scope.companyId}`] : [];
  parts.push(`source_category_norm:=\`${norm.replace(/`/g, "\\`")}\``);
  const result = await typesenseSearch<ProductDoc>(
    {
      collection: "products",
      q: "*",
      query_by: "name",
      per_page: limit,
      include_fields: "id,name,price,image_thumbnail,is_custom",
      filter_by: parts.join(" && "),
    },
    scope.searchKeyScope,
  );
  return result.error ? [] : (result.hits ?? []).map((hit) => hit.document);
}

/**
 * Поиск товаров для модалки «добавить существующий вариант».
 *
 * Отдельная функция, а не вызов предыдущей: здесь нет ни фасетов, ни фильтров
 * кабинета, зато свой размер страницы — пустой запрос показывает только пять
 * последних товаров, чтобы окно не открывалось простынёй.
 */
export async function searchProductsForVariant(
  query: string,
  scope: ProductScope = cabinetProductScope(),
  options: {
    /** Только товары раздела вместе с подразделами (`category_ids`). */
    categoryId?: number | null;
    /** Сколько товаров вернуть. По умолчанию как у окна вариантов: 20, без запроса 5. */
    perPage?: number;
    /** Только товары с разделом (`category_id` 0 — без раздела, на витрину не выходят). */
    categorizedOnly?: boolean;
  } = {},
): Promise<ProductDoc[]> {
  // Вариант можно связать только с товаром той же компании: группа
  // принадлежит ей, и чужой товар сервер в неё не пустит. У кабинета это
  // обеспечивает ключ, у админки — фильтр.
  const filters: string[] = [];
  if (scope.companyId !== null) filters.push(`company_id:=${scope.companyId}`);
  if (options.categoryId != null) filters.push(`category_ids:=${options.categoryId}`);
  if (options.categorizedOnly) filters.push("category_id:>0");
  const params: Record<string, string | number | undefined> = {
    collection: "products",
    q: query || "*",
    query_by: cachedQueryBy,
    query_by_weights: cachedQueryByWeights ?? undefined,
    per_page: options.perPage ?? (query ? 20 : 5),
    filter_by: filters.length ? filters.join(" && ") : undefined,
  };
  if (cachedSortBy) params.sort_by = cachedSortBy;

  let result = await typesenseSearch<ProductDoc>(params, scope.searchKeyScope);

  if (result.error?.includes("search_text")) {
    cachedQueryBy = "name,sku";
    cachedQueryByWeights = "4,2";
    result = await typesenseSearch<ProductDoc>(
      {
        ...params,
        query_by: cachedQueryBy,
        query_by_weights: cachedQueryByWeights,
      },
      scope.searchKeyScope,
    );
  }
  if (result.error?.includes("created_at")) {
    cachedSortBy = null;
    const retry: Record<string, string | number | undefined> = {
      ...params,
      query_by: cachedQueryBy,
    };
    retry.sort_by = undefined;
    result = await typesenseSearch<ProductDoc>(retry, scope.searchKeyScope);
  }

  if (result.error) throw new Error(result.error);
  return (result.hits ?? []).map((hit) => hit.document);
}

/**
 * Процент скидки: «13» для 45 900 против 52 900.
 *
 * Считается здесь, а не приходит из документа: в Typesense лежит только флаг
 * `has_discount`, а сама разница выводится из двух цен, которые карточка и так
 * рисует. `null` — процента нет: цены неизвестны, старая не больше новой, или
 * разница меньше процента: «−0%» рядом с зачёркнутой ценой читается как сбой,
 * а не как маленькая скидка.
 */
export function discountPercent(
  price: number | null | undefined,
  oldPrice: number | null | undefined,
): number | null {
  // Формула одна на сайт и живёт рядом с правилом «какую цену зачёркивать».
  return percentOff(price, oldPrice);
}

/** «45 000 ₽». Пробел неразрывный — как в toLocaleString('ru-RU'). */
export function formatPrice(value: number): string {
  return `${Number(value).toLocaleString("ru-RU")} ₽`;
}

export function formatNumber(value: number): string {
  return Number(value).toLocaleString("ru-RU");
}

export function buildPageRange(
  current: number,
  total: number,
  maxVisible: number,
): (number | "...")[] {
  if (total <= maxVisible) {
    return Array.from({ length: total }, (_, i) => i + 1);
  }
  const half = Math.floor(maxVisible / 2);
  let start = Math.max(1, current - half);
  const end = Math.min(total, start + maxVisible - 1);
  if (end - start < maxVisible - 1) start = Math.max(1, end - maxVisible + 1);

  const pages: (number | "...")[] = [];
  if (start > 1) {
    pages.push(1);
    if (start > 2) pages.push("...");
  }
  for (let i = start; i <= end; i++) pages.push(i);
  if (end < total) {
    if (end < total - 1) pages.push("...");
    pages.push(total);
  }
  return pages;
}

/**
 * Сколько товаров компании на витрине — одним числом.
 *
 * Считается тем же поиском и по той же коллекции, что и список на
 * `/products`, намеренно. Второй способ счёта означал бы, что пульт импорта и
 * список товаров однажды разойдутся в числах, и компания не будет знать,
 * какому верить.
 *
 * `null` — «посчитать не удалось» (Typesense молчит, ключ не выдан). Ноль тут
 * означал бы пустой каталог, а это другой факт: экран покажет тире.
 */
export async function countCompanyProducts(
  filterCompanyId: number | null = null,
): Promise<number | null> {
  try {
    const result = await typesenseSearch<{ id: string }>(
      {
        collection: "products",
        q: "*",
        query_by: cachedQueryBy,
        // Документы не нужны совсем; меньше единицы Typesense отдать не умеет.
        per_page: 1,
        include_fields: "id",
        // Кабинету фильтр не нужен: его ключ поиска уже сужен до компании.
        // Админский ключ не сужен ничем, и компанию приходится называть.
        filter_by: filterCompanyId == null ? undefined : `company_id:=${filterCompanyId}`,
      },
      filterCompanyId == null ? "company" : "admin",
    );
    if (result.error || typeof result.found !== "number") return null;
    return result.found;
  } catch {
    return null;
  }
}
