/**
 * Обзор каталога в админке — типы ответов и запросы.
 *
 * Поля повторяют `app/models/catalog_overview.py` в api-server. Всё, что там
 * `| None`, здесь `| null`: у ветки без оценённых товаров среднего балла нет,
 * и если тип потеряет `null`, на экране появится честный с виду 0.
 *
 * Чистая логика (секторы кольца, пробелы, тон балла) лежит рядом в
 * `admin-catalog-overview-logic.ts`: этот файл тянет `auth-client`, а тот
 * `node --test` без сборки не загрузит.
 */

import { apiFetch } from "./auth-client";

export type CompanyShare = {
  company_id: number;
  name: string;
  products: number;
  rated_products: number;
  quality_average: number | null;
  price_min: number | null;
  price_median: number | null;
  price_max: number | null;
  impressions_30d: number;
  views_30d: number;
  cart_30d: number;
};

export type QualityGaps = {
  no_description: number;
  few_images: number;
  no_attributes: number;
  no_brand: number;
  no_price: number;
};

export type CatalogOverview = {
  category: { id: number; name: string; path: string } | null;
  total_products: number;
  rated_products: number;
  quality: { average: number | null; gaps: QualityGaps };
  attention_30d: { impressions: number; views: number; cart: number };
  companies: CompanyShare[];
};

export type QualityPart = { key: string; points: number; max: number };

/**
 * Факты карточки, из которых считается балл. Имена полей — из
 * `ProductQualityFacts` в `api-server/app/models/catalog_overview.py`.
 */
export type QualityFacts = {
  image_count: number;
  attribute_count: number;
  has_brand: boolean;
  has_price: boolean;
  /** Какой текст видит покупатель: новые блоки или старое описание. */
  text_source: "blocks" | "description";
  description_len: number;
  about_len: number;
  equipment_len: number;
  warranty_len: number;
  extra_info_len: number;
};

export type ProductQuality = {
  /** Сохранённый балл, его берёт лента. `null` — товар ещё не оценён. */
  score: number | null;
  updated_at: string | null;
  /** Версия формулы сохранённого балла; у неоценённого `null`. */
  version?: number | null;
  breakdown: QualityPart[];
  category: { id: number; name: string; average: number | null; rated_products: number } | null;
  /**
   * Балл по карточке, как она лежит сейчас: сохранённый может отстать.
   *
   * Необязательное, потому что фронт и api-server выкатываются порознь: сервер
   * без этого поля обязан давать карточку без причин, а не падение редактора.
   */
  current?: {
    score: number;
    version: number;
    breakdown: QualityPart[];
    facts: QualityFacts;
  };
};

/** Что открыли: ветку категории или весь каталог (`categoryId: null`). */
export type OverviewTarget = { categoryId: number | null; name: string };

async function readJson<T>(response: Response | null, fallback: string): Promise<T> {
  if (!response) throw new Error("Не удалось связаться с сервером.");
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    throw new Error(typeof body?.detail === "string" ? body.detail : fallback);
  }
  return (await response.json()) as T;
}

export async function fetchCatalogOverview(categoryId: number | null): Promise<CatalogOverview> {
  const query = categoryId === null ? "" : `?category_id=${categoryId}`;
  return readJson<CatalogOverview>(
    await apiFetch(`/api/admin/catalog/overview${query}`),
    "Не удалось загрузить обзор.",
  );
}

export async function fetchProductQuality(endpoint: string): Promise<ProductQuality> {
  return readJson<ProductQuality>(await apiFetch(endpoint), "Не удалось загрузить балл товара.");
}
