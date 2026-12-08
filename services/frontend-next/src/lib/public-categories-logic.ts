/**
 * Чистая часть публичного каталога: дерево категорий из ответов поиска, путь
 * до категории и подпись «N товаров».
 *
 * Отдельно от `public-categories.ts`, где запросы к поиску и кэш, чтобы
 * `tests/public-categories.test.mjs` грузил её как есть, без сети и алиасов —
 * как `admin-categories-logic.ts`. Поэтому здесь нет ни одного импорта
 * времени выполнения: адрес категории приходит параметром.
 */

/** Предел глубины дерева: заодно защита от цикла в `parent_id`. */
const MAX_DEPTH = 6;

export type PublicCategory = {
  id: number;
  name: string;
  parentId: number | null;
  sortOrder: number;
  thumbnail: string | null;
  /** Публичных товаров во всём поддереве. */
  count: number;
  path: string;
  /** Подкатегории с товарами, в порядке каталога. */
  children: number[];
};

export type CategoryTree = {
  byId: Map<number, PublicCategory>;
  roots: number[];
};

type Json = Record<string, unknown>;

export const numberOf = (value: unknown): number | null => {
  if (value === null || value === undefined || value === "") return null;
  const n = typeof value === "number" ? value : Number(value);
  return Number.isFinite(n) ? n : null;
};

/** `cat_452` → 452. Так коллекция `catalog` называет категории. */
function catalogId(value: unknown): number | null {
  const match = typeof value === "string" ? /^cat_([0-9]+)$/.exec(value) : null;
  return match ? Number(match[1]) : null;
}

/**
 * Дерево из двух ответов поиска: документов `catalog` (`type:=category`) и
 * фасета `category_ids` по товарам.
 *
 * В `category_ids` товара лежит вся цепочка его категорий до корня, поэтому
 * счётчик фасета — это сразу размер поддерева. Категория без единого
 * публичного товара в дерево не попадает: пустая страница в индексе — это
 * «мягкий 404» в отчёте Search Console. Подкатегория такого родителя (если
 * данные когда-нибудь так разойдутся) становится корнем, а не пропадает.
 */
export function buildCategoryTree(
  catalogHits: Json[],
  facetCounts: Json[],
  pathOf: (id: number, name: string) => string,
): CategoryTree {
  const counts = new Map<number, number>();
  for (const entry of facetCounts) {
    const id = numberOf(entry.value);
    const count = numberOf(entry.count);
    if (id !== null && count !== null && count > 0) counts.set(id, count);
  }

  const byId = new Map<number, PublicCategory>();
  for (const doc of catalogHits) {
    const id = catalogId(doc.id);
    const name = typeof doc.name === "string" ? doc.name.trim() : "";
    const count = id === null ? 0 : (counts.get(id) ?? 0);
    if (id === null || !name || count === 0) continue;
    byId.set(id, {
      id,
      name,
      parentId: catalogId(doc.parent_id),
      sortOrder: numberOf(doc.sort_order) ?? 0,
      thumbnail:
        typeof doc.thumbnail_url === "string" && doc.thumbnail_url ? doc.thumbnail_url : null,
      count,
      path: pathOf(id, name),
      children: [],
    });
  }

  const roots: number[] = [];
  for (const category of byId.values()) {
    const parent = category.parentId === null ? undefined : byId.get(category.parentId);
    if (parent && parent.id !== category.id) parent.children.push(category.id);
    else roots.push(category.id);
  }
  const order = (a: number, b: number) => {
    const x = byId.get(a)!;
    const y = byId.get(b)!;
    return x.sortOrder - y.sortOrder || x.name.localeCompare(y.name, "ru");
  };
  roots.sort(order);
  for (const category of byId.values()) category.children.sort(order);
  return { byId, roots };
}

/** Цепочка от корня до категории включительно. Пустая — категории нет в дереве. */
export function categoryTrail(tree: CategoryTree, id: number | null): PublicCategory[] {
  const trail: PublicCategory[] = [];
  const seen = new Set<number>();
  let current = id === null ? undefined : tree.byId.get(id);
  while (current && !seen.has(current.id) && trail.length < MAX_DEPTH) {
    seen.add(current.id);
    trail.unshift(current);
    current = current.parentId === null ? undefined : tree.byId.get(current.parentId);
  }
  return trail;
}

/**
 * «26 378 товаров», разряды и слово через неразрывный пробел. Не
 * `toLocaleString("ru-RU")`: на node:alpine урезанная ICU без русской локали,
 * и вышло бы «26,378» (см. `formatPrice`).
 */
export function productCount(n: number): string {
  const digits = String(Math.trunc(n)).replace(/\B(?=(\d{3})+(?!\d))/g, "\u00a0");
  const mod10 = n % 10;
  const mod100 = n % 100;
  const word =
    mod10 === 1 && mod100 !== 11
      ? "товар"
      : mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)
        ? "товара"
        : "товаров";
  return `${digits}\u00a0${word}`;
}

/**
 * Какую страницу категории показать соседями товара (блок «Ещё в разделе»).
 *
 * Не первую, а ту, что выпадает товару по его номеру: иначе все карточки
 * раздела ссылались бы на одни и те же товары с его вершины, а хвост раздела
 * так и остался бы без единой внутренней ссылки. Номер стабилен, так что
 * соседи у страницы одни и те же от обхода к обходу.
 */
export function neighbourPage(productId: number, categoryCount: number, perPage: number): number {
  const pages = Math.max(1, Math.floor(categoryCount / perPage));
  return (Math.abs(Math.trunc(productId)) % pages) + 1;
}

// ---------------------------------------------------------------------------
// Сводка раздела: вводный текст категории из её же товаров.
// ---------------------------------------------------------------------------

/**
 * Что о разделе говорят его товары: вилка цен, продавцы, бренды, скидки.
 *
 * Аудит 2026-12-04: у категорий был один и тот же абзац на все разделы, и
 * поисковик видел в них список карточек без текста. Текст здесь не пишется
 * руками, а собирается из фасетов Typesense — он верен ровно настолько,
 * насколько верен каталог, и обновляется с каждым импортом.
 */
export type CategoryFacts = {
  /** `null`, если цен нет или они в разных единицах (м² и штуки). */
  price: { min: number; max: number; unit: string | null } | null;
  sellerCount: number;
  /** Самые крупные продавцы раздела по числу товаров. */
  sellers: string[];
  brands: string[];
  discounted: number;
};

type FacetCount = { value: string; count: number };
type Facet = { field: string; counts: FacetCount[]; stats: Record<string, unknown>; total: number };

/** Доля, начиная с которой единица цены считается общей для раздела. */
const UNIT_SHARE = 0.8;
const SELLERS_SHOWN = 3;
/** Подразделов в тексте; полный список — ссылками над сеткой. */
const CHILDREN_IN_TEXT = 6;
const BRANDS_SHOWN = 4;

/** Юрлицо в поле бренда — это поставщик, а не марка. */
const LEGAL_FORM = /(^|[\s"«(])(ООО|ОАО|ЗАО|ПАО|АО|ИП|INC|LLC|LTD|GMBH|S\.?P\.?A|CO)\.?($|[\s"»),.])/i;

function facetsOf(raw: unknown): Map<string, Facet> {
  const map = new Map<string, Facet>();
  if (!Array.isArray(raw)) return map;
  for (const item of raw) {
    if (!item || typeof item !== "object") continue;
    const facet = item as Record<string, unknown>;
    const field = typeof facet.field_name === "string" ? facet.field_name : "";
    if (!field) continue;
    const counts = (Array.isArray(facet.counts) ? facet.counts : [])
      .map((c) => {
        const entry = (c ?? {}) as Record<string, unknown>;
        return { value: String(entry.value ?? "").trim(), count: numberOf(entry.count) ?? 0 };
      })
      .filter((c) => c.value && c.count > 0);
    const stats = (facet.stats && typeof facet.stats === "object" ? facet.stats : {}) as Record<
      string,
      unknown
    >;
    map.set(field, { field, counts, stats, total: numberOf(stats.total_values) ?? counts.length });
  }
  return map;
}

/** «шт», «Штука» и пустая единица — это штуки: подпись «за шт» ничего не добавляет. */
function isPiece(unit: string): boolean {
  return !unit || /^шт/i.test(unit);
}

/**
 * Сводка из ответа Typesense с фасетами `price, unit, company_name, brand,
 * has_discount`. `isCountry` приходит снаружи, чтобы модуль не тянул список
 * стран.
 */
export function categoryFacts(
  facetCounts: unknown,
  found: number,
  isCountry: (value: string) => boolean = () => false,
  /**
   * Есть ли у раздела подразделы. Вилка цен у них не считается: в «Обоях»
   * рядом с рулонами лежит клей, и «от 68 ₽» — цена тюбика, а не обоев.
   */
  hasChildren = false,
): CategoryFacts {
  const facets = facetsOf(facetCounts);

  const priceStats = facets.get("price")?.stats ?? {};
  const min = numberOf(priceStats.min);
  const max = numberOf(priceStats.max);
  const units = facets.get("unit")?.counts ?? [];
  const unitTotal = units.reduce((sum, u) => sum + u.count, 0);
  const pieceCount = units.filter((u) => isPiece(u.value)).reduce((sum, u) => sum + u.count, 0);
  // Без фасета единиц считаем раздел штучным: так было до того, как его стали спрашивать.
  const topUnit = units[0];
  let unit: string | null | undefined;
  if (!unitTotal || pieceCount / unitTotal >= UNIT_SHARE) unit = null;
  else if (topUnit && !isPiece(topUnit.value) && topUnit.count / unitTotal >= UNIT_SHARE) {
    unit = topUnit.value.toLowerCase();
  }
  const price =
    !hasChildren && min !== null && max !== null && min > 0 && unit !== undefined
      ? { min, max, unit }
      : null;

  const companies = facets.get("company_name");
  const sellers = (companies?.counts ?? []).slice(0, SELLERS_SHOWN).map((c) => c.value);
  const companyNames = new Set((companies?.counts ?? []).map((c) => c.value.toLowerCase()));

  const seenBrands = new Set<string>();
  const brands = (facets.get("brand")?.counts ?? [])
    .map((c) => c.value)
    .filter((value) => {
      const key = value.toLowerCase();
      if (seenBrands.has(key) || companyNames.has(key)) return false;
      seenBrands.add(key);
      return !LEGAL_FORM.test(value) && !isCountry(value) && value.length <= 30;
    })
    .slice(0, BRANDS_SHOWN);

  const discounted =
    facets.get("has_discount")?.counts.find((c) => c.value === "true")?.count ?? 0;

  return {
    price,
    sellerCount: companies?.total ?? sellers.length,
    sellers,
    brands,
    discounted: Math.min(discounted, found),
  };
}

function plural(n: number, one: string, few: string, many: string): string {
  const mod10 = n % 10;
  const mod100 = n % 100;
  if (mod10 === 1 && mod100 !== 11) return one;
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return few;
  return many;
}

/** «от 34 200 до 807 050 ₽», «от 1 290 ₽ за м²». */
export function priceRange(
  price: NonNullable<CategoryFacts["price"]>,
  format: (value: number) => string,
): string {
  const per = price.unit ? ` за ${price.unit}` : "";
  if (price.min === price.max) return `${format(price.min)}${per}`;
  // Формат даёт «34 200 ₽»: у нижней границы знак рубля лишний.
  const low = format(price.min).replace(/\s*₽$/, "");
  return `от ${low} до ${format(price.max)}${per}`;
}

/**
 * Вводный абзац раздела: два-четыре предложения, каждое — только если для него
 * есть данные. Пустая сводка даёт пустую строку, и блок не рисуется.
 */
export function categoryIntro(
  name: string,
  count: number,
  facts: CategoryFacts,
  childNames: string[],
  format: (value: number) => string,
): string {
  const sentences: string[] = [];

  const sellersWord = plural(facts.sellerCount, "продавца", "продавцов", "продавцов");
  let lead = `В разделе «${name}» — ${productCount(count)}`;
  if (facts.sellerCount > 1) {
    lead += ` от ${facts.sellerCount} ${sellersWord}`;
    if (facts.sellers.length) {
      const more = facts.sellerCount > facts.sellers.length ? " и других" : "";
      lead += `: ${facts.sellers.join(", ")}${more}`;
    }
  } else if (facts.sellers.length === 1) {
    lead += ` от продавца ${facts.sellers[0]}`;
  }
  sentences.push(`${lead}.`);

  if (facts.price) sentences.push(`Цены ${priceRange(facts.price, format)}.`);
  if (facts.brands.length) {
    const label = facts.brands.length === 1 ? "Бренд" : "Бренды";
    sentences.push(`${label}: ${facts.brands.join(", ")}.`);
  }
  if (childNames.length) {
    const shown = childNames.slice(0, CHILDREN_IN_TEXT).map((n) => n.toLowerCase());
    const rest = childNames.length - shown.length;
    sentences.push(`Подразделы: ${shown.join(", ")}${rest > 0 ? ` и ещё ${rest}` : ""}.`);
  }
  if (facts.discounted > 0) {
    sentences.push(
      `Со скидкой — ${productCount(facts.discounted)}.`,
    );
  }
  return sentences.join(" ");
}
