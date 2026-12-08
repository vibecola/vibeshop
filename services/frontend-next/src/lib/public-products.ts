import { cache } from "react";

import { INTERNAL_API_BASE_URL } from "./env";
import { failureReason } from "./fetch-failure";
import { discountPercent } from "./products";
import { productPath, shortLinkPath } from "./public-url";
import { listPublicPaths } from "./search-server";

/**
 * Публичный товар для серверного рендера: карточка, путь категорий, варианты и
 * список для карты сайта.
 *
 * Карточка приходит из `GET /api/products/{id}`. Ручка отдаёт только товар,
 * который видят покупатели (опубликован, компания проверена, категория есть),
 * остальное — 404. Счётчиков она не трогает, так что кэш страницы здесь ради
 * скорости, а не ради чистоты чисел, как у статьи.
 */

const FETCH_TIMEOUT_MS = 4000;
const CATEGORY_TIMEOUT_MS = 2000;
const SEARCH_TIMEOUT_MS = 3000;
const MAX_BODY_CHARS = 2_000_000;

/** Глубже дерево категорий не бывает. Предел заодно защищает от цикла в данных. */
const MAX_CATEGORY_DEPTH = 5;

type Json = Record<string, unknown>;

export type ProductPhoto = { url: string; thumbnail: string };
export type ProductAttribute = { name: string; value: string };
export type ProductStock = "in_stock" | "on_order" | "out_of_stock";

export type AxisOption = {
  value: string;
  colorHex: string | null;
  current: boolean;
  /** Адрес соседнего товара с этим значением. `null` у текущего значения. */
  path: string | null;
};

export type VariantAxis = {
  name: string;
  /** Рисовать кружками цвета: у оси цветовой тип и цвет известен. */
  color: boolean;
  current: string | null;
  options: AxisOption[];
};

export type VariantCard = { id: number; name: string; image: string | null; path: string };

export type PublicProduct = {
  id: number;
  name: string;
  sku: string;
  brand: string;
  price: number | null;
  /** Только если она правда больше текущей: иначе зачёркивать нечего. */
  oldPrice: number | null;
  discountPercent: number | null;
  unit: string;
  stock: ProductStock;
  /** Старое описание из фида, обычно HTML. */
  description: string;
  aboutProduct: string;
  equipment: string;
  warranty: string;
  extraInfo: string;
  categoryId: number | null;
  photos: ProductPhoto[];
  attributes: ProductAttribute[];
  axes: VariantAxis[];
  /** Соседние товары группы. Показываются списком, когда оси их не различают. */
  variants: VariantCard[];
  ambiguous: boolean;
  company: {
    id: number | null;
    name: string;
    logo: string | null;
    address: string;
    phone: { display: string; tel: string } | null;
  };
  /** Короткая ссылка `/p/{код}`. */
  appPath: string | null;
};

export type PublicProductLoad =
  | { state: "found"; product: PublicProduct }
  | { state: "missing" }
  | { state: "unavailable"; reason: string };

const text = (value: unknown): string => (typeof value === "string" ? value.trim() : "");
const link = (value: unknown): string | null =>
  typeof value === "string" && value ? value : null;
const list = (value: unknown): Json[] =>
  Array.isArray(value)
    ? value.filter((item): item is Json => Boolean(item) && typeof item === "object")
    : [];

/** Цена и остаток приезжают строками («14700.00»): так FastAPI отдаёт Decimal. */
function decimal(value: unknown): number | null {
  const parsed = typeof value === "string" && value.trim() !== "" ? Number(value) : value;
  return typeof parsed === "number" && Number.isFinite(parsed) ? parsed : null;
}

function hex(value: unknown): string | null {
  const raw = text(value);
  return /^#?[0-9a-f]{6}$/i.test(raw) ? `#${raw.replace(/^#/, "")}` : null;
}

async function fetchJson(path: string, timeoutMs: number): Promise<{ status: number; body: Json | null }> {
  const response = await fetch(`${INTERNAL_API_BASE_URL}${path}`, {
    headers: { Accept: "application/json" },
    signal: AbortSignal.timeout(timeoutMs),
  });
  if (!response.ok) return { status: response.status, body: null };
  // Тело приезжает из другого сервиса, и читать его без границы значит отдать
  // ему память рендера.
  const raw = await response.text();
  if (raw.length > MAX_BODY_CHARS) throw new Error("Ответ слишком большой");
  const data = JSON.parse(raw) as unknown;
  if (!data || typeof data !== "object" || Array.isArray(data)) {
    throw new Error("Ответ не объект");
  }
  return { status: response.status, body: data as Json };
}

/**
 * Товар по номеру. Три исхода, как у статьи: 404 значит «товара нет», любая
 * другая неудача значит «мы не знаем», и отвечать на неё 404 нельзя.
 */
export const loadPublicProduct = cache(async (id: number): Promise<PublicProductLoad> => {
  try {
    const { status, body } = await fetchJson(`/api/products/${id}`, FETCH_TIMEOUT_MS);
    if (status === 404) return { state: "missing" };
    if (!body) return { state: "unavailable", reason: `HTTP ${status}` };
    return { state: "found", product: toProduct(body, id) };
  } catch (error) {
    return { state: "unavailable", reason: failureReason(error, FETCH_TIMEOUT_MS) };
  }
});

/**
 * Названия категорий от корня до категории товара.
 *
 * Карточка отдаёт только `category_id`, а ручка категории только `parent_id`,
 * поэтому путь собирается запросами вверх. Их два-три, и страница живёт в кэше.
 * Не ответил сервер на середине — путь короче, но страница остаётся: крошки
 * это подсказка, а не содержимое.
 */
export const loadCategoryTrail = cache(async (categoryId: number | null): Promise<string[]> => {
  const names: string[] = [];
  const seen = new Set<number>();
  let id = categoryId;
  while (id !== null && !seen.has(id) && names.length < MAX_CATEGORY_DEPTH) {
    seen.add(id);
    try {
      const { body } = await fetchJson(`/api/categories/${id}`, CATEGORY_TIMEOUT_MS);
      if (!body) break;
      const name = text(body.name);
      if (name) names.unshift(name);
      id = typeof body.parent_id === "number" ? body.parent_id : null;
    } catch {
      break;
    }
  }
  return names;
});

/** Адреса всех публичных товаров для карты сайта. `null` — поиск не ответил. */
export function listPublicProductPaths(): Promise<string[] | null> {
  return listPublicPaths({
    collection: "products",
    titleField: "name",
    pathOf: productPath,
    timeoutMs: SEARCH_TIMEOUT_MS,
  });
}

function toProduct(raw: Json, id: number): PublicProduct {
  const productId = typeof raw.id === "number" ? raw.id : id;
  const name = text(raw.name);
  const price = decimal(raw.price);
  const rawOldPrice = decimal(raw.old_price);
  const oldPrice = price !== null && rawOldPrice !== null && rawOldPrice > price ? rawOldPrice : null;
  const declaredDiscount = decimal(raw.discount_percent);
  const quantity = decimal(raw.quantity);
  const attributes = [...list(raw.attributes)].sort(
    (a, b) => (Number(a.sort_order) || 0) - (Number(b.sort_order) || 0),
  );
  const company = list([raw.company])[0] ?? {};

  return {
    id: productId,
    name,
    sku: text(raw.sku),
    brand: text(raw.brand),
    price,
    oldPrice,
    // Процент из ответа, а если его нет — из двух цен тем же правилом, что на
    // плитках кабинета: разница меньше процента даёт `null`, а не «−0%».
    discountPercent:
      oldPrice === null
        ? null
        : declaredDiscount !== null && declaredDiscount >= 1
          ? Math.round(declaredDiscount)
          : discountPercent(price, oldPrice),
    unit: text(raw.unit),
    // `null` в остатке значит «под заказ», а не «неизвестно»: так договорено в
    // модели товара api-server.
    stock: quantity === null ? "on_order" : quantity > 0 ? "in_stock" : "out_of_stock",
    description: text(raw.description),
    aboutProduct: text(raw.about_product),
    equipment: text(raw.equipment),
    warranty: text(raw.warranty),
    extraInfo: text(raw.extra_info),
    categoryId: typeof raw.category_id === "number" ? raw.category_id : null,
    photos: [...list(raw.images)]
      .sort((a, b) => (Number(a.sort_order) || 0) - (Number(b.sort_order) || 0))
      .map((image) => ({
        url: text(image.image_url),
        thumbnail: text(image.thumbnail_url) || text(image.image_url),
      }))
      .filter((photo) => photo.url),
    attributes: attributes
      .map((attr) => ({ name: text(attr.attribute_name), value: text(attr.display_value) }))
      .filter((attr) => attr.name && attr.value),
    ...variantsOf(productId, attributes, list(raw.variants)),
    company: {
      id: typeof company.id === "number" ? company.id : null,
      name: text(company.name),
      logo: link(company.logo_thumbnail) ?? link(company.logo),
      address: addressOf(company),
      phone: phoneOf(list(company.phones)),
    },
    appPath: shortLinkPath(raw.share_url, "p"),
  };
}

function addressOf(company: Json): string {
  const own = text(company.address);
  if (own) return own;
  const branch = list(company.branches).find((item) => text(item.address));
  if (!branch) return "";
  return [text(branch.city_name), text(branch.address)].filter(Boolean).join(", ");
}

function phoneOf(phones: Json[]): { display: string; tel: string } | null {
  for (const phone of phones) {
    const display = text(phone.value);
    const tel = display.replace(/[^\d+]/g, "");
    if (tel.replace(/\D/g, "").length >= 5) return { display, tel };
  }
  return null;
}

type AxisEntry = { value: string; colorHex: string | null; color: boolean };
type Member = { id: number; name: string; image: string | null; axes: Map<string, AxisEntry> };

/**
 * Оси вариантов и соседние товары.
 *
 * Каждый вариант — отдельный товар со своим адресом, поэтому выбор значения
 * это ссылка на соседа, а не переключатель на странице: у каждого варианта
 * своя страница в индексе.
 *
 * Сам товар в `variants` не входит, его значения осей лежат в `attributes` с
 * `is_variation_axis`. Соседа для значения выбираем так, чтобы остальные оси
 * совпали с текущим товаром как можно полнее: переключив цвет, человек ждёт тот
 * же размер.
 *
 * **Оси различают товары не всегда.** Импорт кладёт в группу товары, которые
 * отличаются чем-то, чего среди осей нет (у двух светильников «графит» разная
 * цветовая температура). Тогда до второго товара по осям не добраться, и
 * соседи показываются ещё и списком (`ambiguous`).
 */
function variantsOf(
  id: number,
  attributes: Json[],
  rawVariants: Json[],
): Pick<PublicProduct, "axes" | "variants" | "ambiguous"> {
  const own = new Map<string, AxisEntry>();
  for (const attr of attributes) {
    if (attr.is_variation_axis !== true) continue;
    const axis = text(attr.attribute_name);
    const value = text(attr.display_value);
    if (!axis || !value) continue;
    own.set(axis, {
      value,
      colorHex: hex(attr.color_hex) ?? hex(attr.base_color_hex),
      color: attr.render_type === "color",
    });
  }

  const siblings: Member[] = rawVariants.flatMap((variant) => {
    const variantId = typeof variant.id === "number" ? variant.id : null;
    const variantName = text(variant.name);
    if (variantId === null || !variantName) return [];
    const axes = new Map<string, AxisEntry>();
    for (const attr of list(variant.variation_attrs)) {
      const axis = text(attr.attr_name);
      const value = text(attr.attr_value);
      if (!axis || !value) continue;
      axes.set(axis, {
        value,
        colorHex: hex(attr.color_hex) ?? hex(attr.base_color_hex),
        color: attr.render_type === "color",
      });
    }
    return [
      {
        id: variantId,
        name: variantName,
        image: link(variant.thumbnail_url) ?? link(variant.image_url),
        axes,
      },
    ];
  });

  const names = [...new Set([...own.keys(), ...siblings.flatMap((s) => [...s.axes.keys()])])];
  const members = [{ axes: own }, ...siblings];
  const combos = members.map((member) =>
    names.map((axis) => member.axes.get(axis)?.value ?? "").join(" "),
  );
  const complete = members.every((member) => names.every((axis) => member.axes.has(axis)));
  const ambiguous =
    siblings.length > 0 &&
    (names.length === 0 || !complete || new Set(combos).size !== combos.length);

  const neighbourFor = (axis: string, value: string): string | null => {
    const candidates = siblings.filter((s) => s.axes.get(axis)?.value === value);
    if (!candidates.length) return null;
    const score = (member: Member) =>
      names.filter(
        (other) =>
          other !== axis && own.has(other) && member.axes.get(other)?.value === own.get(other)?.value,
      ).length;
    // Равные по совпадениям берутся по порядку: сервер отдаёт соседей по id.
    const best = candidates.reduce((top, member) => (score(member) > score(top) ? member : top));
    return productPath(best.id, best.name);
  };

  const axes: VariantAxis[] = names.map((axis) => {
    const entries = new Map<string, AxisEntry>();
    for (const member of members) {
      const entry = member.axes.get(axis);
      if (entry && !entries.has(entry.value)) entries.set(entry.value, entry);
    }
    const current = own.get(axis)?.value ?? null;
    const values = [...entries.values()].sort((a, b) =>
      a.value.localeCompare(b.value, undefined, { numeric: true }),
    );
    return {
      name: axis,
      color: values.some((entry) => entry.color && entry.colorHex),
      current,
      options: values.map((entry) => ({
        value: entry.value,
        colorHex: entry.colorHex,
        current: entry.value === current,
        path: entry.value === current ? null : neighbourFor(axis, entry.value),
      })),
    };
  });

  return {
    axes: axes.filter((axis) => axis.options.length > 1),
    ambiguous,
    variants: siblings.map((s) => ({
      id: s.id,
      name: s.name,
      image: s.image,
      path: productPath(s.id, s.name),
    })),
  };
}
