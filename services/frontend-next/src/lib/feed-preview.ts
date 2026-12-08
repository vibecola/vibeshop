/**
 * Ленты глазами приложения — типы и запрос админского экрана.
 *
 * Источник: `GET /api/admin/feed-preview` в api-server
 * (`app/routers/admin_feed_preview.py`). Ручка подписывает запрос секретом
 * приложения и зовёт настоящий `GET /api/v1/projects/feed` или
 * `GET /api/v1/products/feed` (выбор — параметром `feed`), поэтому ответ здесь
 * ровно тот, что получит приложение, включая коды ошибок: 400, 410, 422
 * приходят от самой ленты, а не от прокси.
 *
 * Типы повторяют `app/models/feed.py` (`ProjectsFeedResponse`) и
 * `app/models/products.py` (`ProductResponse`) руками: поле, помеченное там
 * `| None`, обязано остаться `| null` здесь. Товарная лента отдаёт ту же
 * модель, что и `GET /api/products/{ref}`, плюс `position` — контракт в
 * `docs/mobile-products-feed-api.md`.
 *
 * Клиентский модуль: всё ходит через `apiFetch` браузера.
 */

import { apiFetch } from "./auth-client";

export const FEEDS = [
  { value: "projects", label: "Проекты" },
  { value: "products", label: "Товары" },
] as const;

export type FeedTarget = (typeof FEEDS)[number]["value"];

export const FEED_KINDS = [
  { value: "design", label: "Дизайн" },
  { value: "architecture", label: "Архитектура" },
  { value: "landscape", label: "Ландшафт" },
  { value: "interior", label: "Интерьеры" },
] as const;

export type FeedKind = (typeof FEED_KINDS)[number]["value"];

export const PRODUCT_SCOPES = [
  { value: "recommended", label: "Рекомендуем" },
  { value: "category", label: "Категория" },
  { value: "room", label: "Комната" },
] as const;

export type ProductScope = (typeof PRODUCT_SCOPES)[number]["value"];

/** 51 — на единицу больше потолка обеих лент: чтобы посмотреть на её 422. */
export const FEED_LIMITS = [5, 10, 20, 30, 50, 51] as const;

// --- Проекты ---

export type FeedImage = { url: string; thumbnail_url: string };

export type FeedAuthor = {
  type: "specialist" | "platform";
  id: number | null;
  name: string;
  avatar_url: string | null;
  is_verified: boolean;
};

export type FeedAttribute = { type_name: string; value: string };

export type FeedProjectItem = {
  id: number;
  kind: string;
  title: string;
  description: string | null;
  images: FeedImage[];
  author: FeedAuthor;
  attributes: FeedAttribute[];
  product_count: number;
  share_code: string | null;
  /** С нуля. В аналитику приложение шлёт `position + 1`. */
  position: number;
};

// --- Товары ---

export type FeedProductImage = {
  product_id: number;
  image_url: string;
  alt_text: string | null;
  sort_order: number;
  id: number;
  thumbnail_url: string | null;
  created_at: string | null;
};

export type FeedProductAttribute = {
  id: number;
  attribute_id: number;
  attribute_name: string;
  display_value: string;
  color_hex: string | null;
  render_type: string;
  base_color: string | null;
  base_color_hex: string | null;
  sort_order: number;
  is_variation_axis: boolean;
};

export type FeedProductVariationAttr = {
  attr_name: string;
  render_type: string;
  attr_value: string;
  color_hex: string | null;
  base_color: string | null;
  base_color_hex: string | null;
};

export type FeedProductVariant = {
  id: number;
  name: string;
  thumbnail_url: string | null;
  image_url: string | null;
  variation_attrs: FeedProductVariationAttr[];
};

export type FeedProductContact = { id: number; name: string; value: string };

export type FeedProductPhone = {
  id: number;
  name: string | null;
  value: string;
  branch_id: number | null;
  city_id: number | null;
  city_name: string | null;
};

export type FeedProductBranch = {
  id: number;
  name: string | null;
  address: string;
  city_id: number | null;
  city_name: string | null;
};

/** В ленте `address` всегда `null`, `contacts`/`phones`/`branches` всегда `[]`. */
export type FeedProductCompany = {
  id: number;
  name: string | null;
  about: string | null;
  logo: string | null;
  logo_thumbnail: string | null;
  address: string | null;
  contacts: FeedProductContact[];
  phones: FeedProductPhone[];
  branches: FeedProductBranch[];
};

export type FeedProductItem = {
  product_group_id: number | null;
  category_id: number | null;
  name: string;
  sku: string | null;
  /** Строка, как у детальной ручки товара, не число. */
  price: string | null;
  description: string | null;
  discount_percent: number | null;
  old_price: string | null;
  is_published: boolean;
  is_custom: boolean;
  unit: string;
  quantity: string | null;
  brand: string | null;
  about_product: string | null;
  equipment: string | null;
  warranty: string | null;
  extra_info: string | null;
  id: number;
  share_code: string | null;
  share_url: string | null;
  company_id: number;
  /** ISO-строка без суффикса таймзоны. */
  created_at: string;
  images: FeedProductImage[];
  attributes: FeedProductAttribute[];
  variants: FeedProductVariant[];
  company: FeedProductCompany | null;
  /** С нуля, сквозная через все страницы. */
  position: number;
};

// --- Общее для обеих лент ---

export type FeedPage<Item> = {
  feed_id: string;
  algo: string;
  items: Item[];
  /** `null` — лента кончилась. */
  next_cursor: string | null;
};

export type FeedPreviewResult<Item> =
  | { ok: true; status: number; page: FeedPage<Item> }
  /** `status: null` — до сервера не дошли. */
  | { ok: false; status: number | null; detail: string };

export type ProjectsFeedParams = {
  feed: "projects";
  kind: FeedKind;
  /** Есть курсор — таб уже зашит в него, и `kind` не отправляется. */
  cursor: string | null;
  limit: number;
  device: string;
};

export type ProductsFeedParams = {
  feed: "products";
  scope: ProductScope;
  /** Отправляется, только когда `scope === "category"` и поле не пустое. */
  categoryId: string;
  /** Отправляется, только когда `scope === "room"` и поле не пустое. */
  roomId: string;
  /** Отправляется, когда поле не пустое, при любом `scope`. */
  cityId: string;
  /** Есть курсор — раздел и id уже зашиты в него, и они не отправляются. */
  cursor: string | null;
  limit: number;
  device: string;
};

export type FeedRequestParams = ProjectsFeedParams | ProductsFeedParams;

/**
 * Текст ошибки из ответа. У 422 FastAPI `detail` — массив нарушений, а не
 * строка, и его надо развернуть, иначе на экране будет `[object Object]`.
 */
function detailOf(body: unknown, fallback: string): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((row) => (row as { msg?: unknown })?.msg)
      .filter((msg): msg is string => typeof msg === "string")
      .join("; ") || fallback;
  }
  return fallback;
}

export function fetchFeedPreview(params: ProjectsFeedParams): Promise<FeedPreviewResult<FeedProjectItem>>;
export function fetchFeedPreview(params: ProductsFeedParams): Promise<FeedPreviewResult<FeedProductItem>>;
export async function fetchFeedPreview(
  params: FeedRequestParams,
): Promise<FeedPreviewResult<FeedProjectItem> | FeedPreviewResult<FeedProductItem>> {
  const query = new URLSearchParams();
  // Прокси выбирает апстрим по этому параметру — едет с каждой страницей,
  // включая те, что несут только курсор.
  query.set("feed", params.feed);
  if (params.cursor) {
    query.set("cursor", params.cursor);
  } else if (params.feed === "projects") {
    query.set("kind", params.kind);
  } else {
    query.set("scope", params.scope);
    if (params.scope === "category" && params.categoryId) query.set("category_id", params.categoryId);
    if (params.scope === "room" && params.roomId) query.set("room_id", params.roomId);
    if (params.cityId) query.set("city_id", params.cityId);
  }
  query.set("limit", String(params.limit));
  if (params.device) query.set("device", params.device);

  const response = await apiFetch(`/api/admin/feed-preview?${query}`);
  if (!response) {
    return { ok: false, status: null, detail: "Не удалось связаться с сервером." };
  }
  const body = (await response.json().catch(() => null)) as {
    feed_id?: unknown;
    algo?: unknown;
    items?: unknown;
    next_cursor?: unknown;
  } | null;
  if (!response.ok) {
    return {
      ok: false,
      status: response.status,
      detail: detailOf(body, response.statusText || "Лента не ответила."),
    };
  }
  const page = {
    feed_id: String(body?.feed_id ?? ""),
    algo: String(body?.algo ?? ""),
    items: Array.isArray(body?.items) ? body.items : [],
    next_cursor: typeof body?.next_cursor === "string" ? body.next_cursor : null,
  };
  return params.feed === "projects"
    ? { ok: true, status: response.status, page: page as FeedPage<FeedProjectItem> }
    : { ok: true, status: response.status, page: page as FeedPage<FeedProductItem> };
}
