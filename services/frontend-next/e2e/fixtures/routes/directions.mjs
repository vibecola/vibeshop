/**
 * Направления компании в комплектации и строка «профиль скрыт» над товарами.
 *
 * Формы ответов — `api-server/app/models/company_directions.py`. Разбор описания
 * отвечает одним и тем же набором: проверяется экран, а не нейросеть.
 */

const BASE = "/api/procurement/company/directions";

const CATEGORIES = [
  { id: 1, name: "Люстры", path: "Освещение / Люстры", companies_count: 4 },
  { id: 3, name: "Бра", path: "Освещение / Бра", companies_count: 3 },
  { id: 7, name: "Шторы", path: "Текстиль / Шторы", companies_count: 2 },
  { id: 8, name: "Карнизы", path: "Текстиль / Карнизы", companies_count: 1 },
  { id: 9, name: "Монтаж освещения", path: "Услуги / Монтаж освещения", companies_count: 1 },
  { id: 10, name: "Светильники на заказ", path: "Освещение / Светильники на заказ", companies_count: 1 },
];
const NAMES = new Map(CATEGORIES.map((category) => [category.id, category.name]));
/** Опубликованные товары компании по категориям: «Есть в каталоге · 5 товаров». */
const CATALOG = new Map([[1, 5]]);

const PARSED = [
  {
    title: "Освещение",
    kind: "product",
    quote: "люстры, бра",
    tags: [{ category_id: 1, label: "Люстры" }, { category_id: 3, label: "Бра" }],
  },
  {
    title: "Светильники на заказ",
    kind: "custom",
    quote: "под заказ делаем латунные светильники по эскизам",
    tags: [{ category_id: 10, label: "Латунные светильники" }],
  },
  {
    title: "Текстиль и карнизы",
    kind: "product",
    quote: "ещё есть шторы и карнизы",
    tags: [{ category_id: 7, label: "Шторы" }, { category_id: 8, label: "Карнизы" }],
  },
  {
    title: "Монтаж",
    kind: "service",
    quote: "продаём и монтируем освещение",
    tags: [{ category_id: 9, label: "Монтаж освещения" }],
  },
];

const saved = new WeakMap();

function build(directions) {
  return directions.map((direction) => ({
    title: direction.title,
    kind: direction.kind,
    quote: direction.quote ?? null,
    tags: direction.tags.map((tag) => ({ ...tag, category_name: NAMES.get(tag.category_id) ?? tag.label })),
    catalog_products: direction.tags.reduce((sum, tag) => sum + (CATALOG.get(tag.category_id) ?? 0), 0),
  }));
}

/** Сколько открытых заявок подойдёт: у фикстуры заявки в «Люстрах» (две) и «Бра» (одна). */
function reach(directions) {
  const ids = new Set(directions.flatMap((direction) => direction.tags.map((tag) => tag.category_id)));
  return { will_see: (ids.has(1) ? 2 : 0) + (ids.has(3) ? 1 : 0), sees_now: 2 };
}

/** Документ товара в Typesense: три товара компании, все опубликованы. */
const PRODUCTS = [
  { id: 501, name: "Стул обеденный «Нордик»", sku: "CHR-NRD-TER", price: 6490, category_id: 4 },
  { id: 502, name: "Стул обеденный «Нордик»", sku: "CHR-NRD-BLU", price: 6490, category_id: 4 },
  { id: 503, name: "Ламинат «Тёплый дуб Классик»", sku: "LAM-330B-DNM", price: 1588, category_id: 5 },
].map((product) => ({
  ...product,
  is_published: true,
  category_is_verified: true,
  category_name: "Мебель",
  in_stock: true,
  is_nationwide: true,
  city_ids: [],
}));

export async function handle({ path, method, state, json, readBody }) {
  if (state.role !== "company") return;

  if (path === "/api/companies/me" && method === "PATCH") {
    const body = JSON.parse(await readBody());
    if (typeof body.is_published === "boolean") {
      state.companyProfile = body.is_published ? "full" : "hidden";
    }
    return json(200, { ok: true });
  }

  // Товары кабинета ищутся в Typesense по ключу компании; узел ключа — эта заглушка.
  if (path === "/multi_search" && method === "POST") {
    const { searches } = JSON.parse(await readBody());
    const visible = state.companyProfile !== "hidden";
    return json(200, {
      results: searches.map((search, index) => {
        if (index === 0) {
          return {
            found: PRODUCTS.length,
            hits: PRODUCTS.map((document) => ({ document: { ...document, is_public: visible } })),
            facet_counts: [],
          };
        }
        // Счётчики вкладок в порядке `countStatuses`: published, hidden, disabled, uncategorized.
        const counts = [visible ? 3 : 0, visible ? 0 : 3, 0, 0];
        return { found: counts[index - 1] ?? 0, hits: [] };
      }),
    });
  }

  if (!state.procurement) return;
  if (path === BASE && method === "GET") {
    const current = saved.get(state);
    return json(200, current ?? {
      about_text: null,
      service_area: null,
      delivery_area: null,
      directions: [],
      updated_at: null,
    });
  }
  if (path === BASE && method === "PUT") {
    const body = JSON.parse(await readBody());
    const next = { ...body, directions: build(body.directions), updated_at: new Date().toISOString() };
    saved.set(state, next);
    return json(200, next);
  }
  if (path === `${BASE}/categories` && method === "GET") return json(200, CATEGORIES);
  if (path === `${BASE}/parse` && method === "POST") {
    const directions = build(PARSED);
    return json(200, {
      directions,
      reach: reach(directions),
      service_area: "Москва и область",
      delivery_area: "По всей России",
      recognized: true,
    });
  }
  if (path === `${BASE}/preview` && method === "POST") {
    const { directions } = JSON.parse(await readBody());
    const built = build(directions);
    return json(200, { directions: built, reach: reach(built) });
  }
}
