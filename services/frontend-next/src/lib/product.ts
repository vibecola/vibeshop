/**
 * Карточка товара в кабинете: типы api-server и запросы редактора.
 *
 * Типы держатся в соответствии с app/models/products.py: любое поле, которое
 * там объявлено `| None`, здесь обязано быть `| null`. Иначе отсутствующая цена
 * молча превращается в 0, а это на экране редактора — другое утверждение.
 */

import { apiFetch } from "./auth-client";
import {
  cabinetProductScope,
  productLoadEndpoint,
  type ProductScope,
} from "./product-scope";

export type ProductImage = {
  id: number;
  image_url: string;
  is_primary?: boolean;
  sort_order?: number;
};

export type ProductAttributeOut = {
  id: number;
  attribute_id: number;
  attribute_name: string;
  display_value: string;
  sort_order: number;
  is_variation_axis: boolean;
};

export type VariationAttr = { attr_name: string; attr_value: string };

export type ProductVariantShort = {
  id: number;
  name: string;
  thumbnail_url?: string | null;
  image_url?: string | null;
  variation_attrs?: VariationAttr[];
};

export type Product = {
  id: number;
  /** Чей товар. Админская карточка сверяет его с компанией из адреса. */
  company_id?: number;
  name: string;
  sku: string | null;
  brand: string | null;
  price: number | string | null;
  old_price: number | string | null;
  description: string | null;
  about_product: string | null;
  equipment: string | null;
  warranty: string | null;
  extra_info: string | null;
  quantity: number | string | null;
  unit: string;
  is_published: boolean;
  is_custom: boolean;
  category_id: number | null;
  product_group_id: number | null;
  images: ProductImage[];
  attributes: ProductAttributeOut[];
  variants: ProductVariantShort[];
};

export type Category = {
  id: number;
  name: string;
  icon?: string | null;
  parent_id?: number | null;
  is_verified?: boolean;
  subcategories: Category[];
};

export type VariationAxis = { attribute_id: number; attribute_name: string };

/** Тело PATCH/POST товара — ровно те поля, что отправлял edit-product.js. */
export type ProductPayload = {
  name: string;
  brand: string | null;
  sku: string;
  price: number;
  old_price: number | null;
  description: string;
  about_product: string | null;
  equipment: string | null;
  warranty: string | null;
  extra_info: string | null;
  quantity: number | null;
  unit: string;
  is_published: boolean;
  is_custom: boolean;
  /** Несколько значений одной характеристики — списком (NEC-591). */
  attributes?: Record<string, string | string[]>;
  variation_axis_attributes?: string[];
  category_id?: number | null;
  product_group_id?: number;
};

export const MAX_PHOTOS = 8;
export const MAX_FILE_MB = 20;

// ─── Разбор ошибок api-server ────────────────────────────────────

const FIELD_NAMES: Record<string, string> = {
  name: "Название",
  brand: "Бренд",
  sku: "Артикул",
  price: "Цена",
  old_price: "Старая цена",
  description: "Описание",
  about_product: "О товаре",
  equipment: "Комплектация",
  warranty: "Гарантия",
  extra_info: "Доп. информация",
  quantity: "Остаток",
  unit: "Единица измерения",
  category_id: "Категория",
  product_group_id: "Группа товаров",
  is_published: "Статус",
  is_custom: "Товар на заказ",
};

type PydanticCtx = { min_length?: number; max_length?: number; ge?: number; le?: number };

function translatePydanticMsg(msg: string, ctx?: PydanticCtx): string {
  if (!msg) return msg;
  const m = msg.toLowerCase();
  if (m.includes("field required")) return "обязательное поле";
  if (m.includes("string should have at least"))
    return `минимум ${ctx?.min_length ?? 1} символ`;
  if (m.includes("string should have at most"))
    return `максимум ${ctx?.max_length} символов`;
  if (m.includes("value is not a valid integer")) return "должно быть целым числом";
  if (m.includes("value is not a valid number") || m.includes("input should be a valid number"))
    return "должно быть числом";
  if (m.includes("ensure this value is greater than or equal")) return `не менее ${ctx?.ge}`;
  if (m.includes("ensure this value is less than or equal")) return `не более ${ctx?.le}`;
  if (m.includes("input should be greater than or equal")) return `не менее ${ctx?.ge}`;
  if (m.includes("input should be less than or equal")) return `не более ${ctx?.le}`;
  if (m.includes("none is not an allowed value")) return "не может быть пустым";
  if (m.includes("value is not a valid email")) return "некорректный e-mail";
  if (m.includes("url")) return "некорректная ссылка";
  return msg;
}

/**
 * Человеческий текст ошибки из ответа api-server.
 *
 * `detail` у FastAPI бывает строкой (свой HTTPException) и массивом ошибок
 * валидации. Второй случай без перевода выглядит как «string should have at
 * most 300 characters» напротив поля, которое по-русски называется иначе, —
 * поэтому имена полей и сообщения переводятся, как в оригинале.
 */
export function extractApiError(err: unknown, fallback: string): string {
  const detail = (err as { detail?: unknown } | null)?.detail;
  if (!detail) return fallback;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return (
      detail
        .map((item) => {
          const entry = item as { loc?: unknown[]; msg?: string; ctx?: PydanticCtx };
          const rawField = entry.loc?.slice(1).join(".") ?? "";
          const field = FIELD_NAMES[rawField] || rawField;
          const msg = translatePydanticMsg(entry.msg ?? "", entry.ctx);
          return field ? `${field}: ${msg}` : msg;
        })
        .join("; ") || fallback
    );
  }
  return fallback;
}

/** Ответ с ошибкой → исключение с разобранным текстом. */
async function throwApiError(res: Response | null, fallback: string): Promise<never> {
  if (!res) throw new Error("Сервер не отвечает. Проверьте соединение.");
  const body = await res.json().catch(() => ({}));
  throw new Error(extractApiError(body, fallback));
}

// ─── Запросы редактора ───────────────────────────────────────────

/**
 * Загрузка и создание идут по разным адресам у компании и у админа: карточку
 * чужого товара отдаёт `/api/admin/products/{id}`, а создание требует назвать
 * компанию, которую сессия админа не подсказывает. Всё остальное ниже — общие
 * адреса, и области там не нужно (см. `lib/product-scope.ts`).
 */
export async function fetchProduct(
  productId: number,
  scope: ProductScope = cabinetProductScope(),
): Promise<Product> {
  const res = await apiFetch(productLoadEndpoint(scope, productId));
  if (!res || !res.ok) return throwApiError(res, "Не удалось загрузить товар");
  return (await res.json()) as Product;
}

export async function createProduct(
  payload: ProductPayload,
  scope: ProductScope = cabinetProductScope(),
): Promise<Product> {
  const res = await apiFetch(scope.createEndpoint, {
    method: "POST",
    body: { ...payload, ...scope.createExtra },
  });
  if (!res || !res.ok) return throwApiError(res, "Ошибка создания товара");
  return (await res.json()) as Product;
}

export async function updateProduct(
  productId: number,
  payload: Partial<ProductPayload>,
): Promise<Product> {
  const res = await apiFetch(`/api/products/${productId}`, {
    method: "PATCH",
    body: payload,
  });
  if (!res || !res.ok) return throwApiError(res, "Ошибка сохранения");
  return (await res.json()) as Product;
}

export async function deleteProduct(productId: number): Promise<void> {
  const res = await apiFetch(`/api/products/${productId}`, { method: "DELETE" });
  if (!res || !res.ok) return throwApiError(res, "Не удалось удалить товар");
}

export async function uploadProductImage(
  productId: number,
  file: File,
): Promise<ProductImage> {
  const formData = new FormData();
  formData.append("file", file);
  const res = await apiFetch(`/api/products/${productId}/images/upload`, {
    method: "POST",
    formData,
  });
  if (!res || !res.ok) return throwApiError(res, "Не удалось загрузить фото");
  return (await res.json()) as ProductImage;
}

/** Фото в бакете, ещё не привязанное к товару. */
export type UploadedProductImage = { image_url: string; thumbnail_url: string };

/**
 * Фото грузится сразу, как его выбрали, — до сохранения и даже до того, как
 * товар появился в базе: сервер кладёт файл в бакет и отдаёт адреса, ничего не
 * записывая. К товару их привязывает `attachProductImages` при сохранении.
 * Так ошибка загрузки видна на плитке сразу, а не после «Сохранить».
 */
export async function uploadProductImageFile(file: File): Promise<UploadedProductImage> {
  const formData = new FormData();
  formData.append("file", file);
  const res = await apiFetch("/api/products/images/upload", {
    method: "POST",
    formData,
  });
  if (!res || !res.ok) return throwApiError(res, `Не удалось загрузить «${file.name}»`);
  return (await res.json()) as UploadedProductImage;
}

/** Привязка загруженных фото к товару: встают в конец, в этом порядке. */
export async function attachProductImages(
  productId: number,
  images: UploadedProductImage[],
): Promise<ProductImage[]> {
  const res = await apiFetch(`/api/products/${productId}/images`, {
    method: "POST",
    body: { images },
  });
  if (!res || !res.ok) return throwApiError(res, "Не удалось сохранить фото");
  return (await res.json()) as ProductImage[];
}

export async function deleteProductImage(
  productId: number,
  imageId: number,
): Promise<void> {
  await apiFetch(`/api/products/${productId}/images/${imageId}`, {
    method: "DELETE",
  });
}

export async function reorderProductImages(
  productId: number,
  images: { id: number; sort_order: number }[],
): Promise<void> {
  await apiFetch(`/api/products/${productId}/images/order`, {
    method: "PUT",
    body: { images },
  });
}

export async function updateGroupCategory(
  groupId: number,
  categoryId: number,
): Promise<void> {
  const res = await apiFetch(`/api/product-groups/${groupId}`, {
    method: "PATCH",
    body: { category_id: categoryId },
  });
  if (!res || !res.ok) return throwApiError(res, "Ошибка сохранения категории");
}

/** Кто поставил категорию группе: папка выгрузки или человек (api-server, миграция 170). */
export type GroupCategorySource = { category_source: "import" | "manual"; from_import: boolean };

/**
 * `null` — не знаем: сеть, права или старый api-server без поля. Тогда карточка
 * молчит, а не выдумывает «из выгрузки».
 */
export async function fetchGroupCategorySource(groupId: number): Promise<GroupCategorySource | null> {
  const res = await apiFetch(`/api/product-groups/${groupId}`);
  if (!res || !res.ok) return null;
  const data = (await res.json().catch(() => null)) as Partial<GroupCategorySource> | null;
  if (!data || (data.category_source !== "import" && data.category_source !== "manual")) return null;
  return { category_source: data.category_source, from_import: Boolean(data.from_import) };
}

export async function fetchGroupProducts(
  groupId: number,
): Promise<ProductVariantShort[]> {
  const res = await apiFetch(`/api/product-groups/${groupId}/products`);
  if (!res || !res.ok) return [];
  const data = (await res.json()) as
    | { items?: ProductVariantShort[] }
    | ProductVariantShort[];
  const items = Array.isArray(data) ? data : (data.items ?? []);
  return items.map((item) => ({
    id: item.id,
    name: item.name,
    thumbnail_url: item.thumbnail_url ?? item.image_url ?? "",
    variation_attrs: item.variation_attrs ?? [],
  }));
}

export async function fetchVariationAxes(groupId: number): Promise<VariationAxis[]> {
  const res = await apiFetch(`/api/product-groups/${groupId}/variation-attributes`);
  if (!res || !res.ok) return [];
  return (await res.json()) as VariationAxis[];
}

export async function ungroupProduct(productId: number): Promise<void> {
  const res = await apiFetch(`/api/products/${productId}/ungroup`, {
    method: "POST",
    body: {},
  });
  if (!res || !res.ok)
    return throwApiError(res, "Не удалось открепить товар от группы");
}

export async function attachToGroup(
  productId: number,
  groupId: number,
): Promise<void> {
  const res = await apiFetch(`/api/products/${productId}`, {
    method: "PATCH",
    body: { product_group_id: groupId },
  });
  if (!res || !res.ok)
    return throwApiError(res, "Не удалось добавить товар в группу");
}

export async function fetchCategories(): Promise<Category[]> {
  const res = await apiFetch("/api/categories");
  if (!res || !res.ok) return [];
  return (await res.json()) as Category[];
}

export async function suggestCategory(
  name: string,
  parentId: number | null,
): Promise<Category> {
  const res = await apiFetch("/api/categories/suggest", {
    method: "POST",
    body: { categories: [{ name, parent_id: parentId }] },
  });
  if (!res || !res.ok) return throwApiError(res, "Ошибка при отправке предложения");
  const data = (await res.json()) as { categories?: Category[] } | Category[];
  const list = Array.isArray(data) ? data : (data.categories ?? []);
  const created = Array.isArray(list) ? list[0] : (list as Category);
  return {
    id: created.id,
    name: created.name,
    icon: created.icon ?? null,
    parent_id: created.parent_id ?? parentId,
    is_verified: created.is_verified ?? false,
    subcategories: [],
  };
}

export async function deleteSuggestedCategory(categoryId: number): Promise<void> {
  const res = await apiFetch(`/api/categories/suggest/${categoryId}`, {
    method: "DELETE",
  });
  if (!res || !res.ok) return throwApiError(res, "Не удалось удалить категорию");
}

// ─── Мелочи ──────────────────────────────────────────────────────

/**
 * Старое поле «Описание» хранит HTML. В форме оно показывается как текст —
 * ровно как это делал stripHtml в edit-product.js, через разбор в DOM: тег,
 * вырезанный регуляркой, оставляет за собой мусор вроде `&nbsp;`.
 */
export function stripHtml(html: string): string {
  if (!html) return "";
  if (typeof document === "undefined") return html;
  const div = document.createElement("div");
  div.innerHTML = html;
  return div.textContent || "";
}

export function toNumber(value: number | string | null | undefined): number | null {
  if (value === null || value === undefined || value === "") return null;
  const parsed = typeof value === "number" ? value : parseFloat(value);
  return Number.isNaN(parsed) ? null : parsed;
}
