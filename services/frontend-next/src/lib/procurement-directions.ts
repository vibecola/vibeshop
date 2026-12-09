/**
 * Направления компании в комплектации: описание своими словами, разбор нейросетью
 * и теги-категории, по которым компании приходят заявки, даже без товаров в каталоге.
 * Формы ответов — `api-server/app/models/company_directions.py`.
 */

import { pluralWord } from "./format";
import { read, type CategoryOption } from "./procurement";
import { COMPANY_API } from "./procurement-company";

const API = `${COMPANY_API}/directions`;

export const MAX_ABOUT_LENGTH = 3000;
export const MAX_DIRECTIONS = 20;
export const MAX_TAGS_PER_DIRECTION = 20;

export type DirectionKind = "product" | "custom" | "service";

export type DirectionTag = { category_id: number; label: string; category_name: string };

export type Direction = {
  title: string;
  kind: DirectionKind;
  quote: string | null;
  tags: DirectionTag[];
  /** Опубликованные товары компании в категориях направления. */
  catalog_products: number;
};

export type DirectionsReach = { will_see: number; sees_now: number };

export type DirectionsState = {
  about_text: string | null;
  service_area: string | null;
  delivery_area: string | null;
  directions: Direction[];
  updated_at: string | null;
};

export type DirectionsParse = {
  directions: Direction[];
  reach: DirectionsReach;
  service_area: string | null;
  delivery_area: string | null;
  /** `false`: нейросеть не ответила, направления придётся собрать руками. */
  recognized: boolean;
};

type DirectionInput = Pick<Direction, "title" | "kind" | "quote"> & {
  tags: Pick<DirectionTag, "category_id" | "label">[];
};

function toInput(direction: Direction): DirectionInput {
  return {
    title: direction.title,
    kind: direction.kind,
    quote: direction.quote,
    tags: direction.tags.map(({ category_id, label }) => ({ category_id, label })),
  };
}

export function loadDirections(): Promise<DirectionsState> {
  return read(API, "Не удалось загрузить направления");
}

export function loadDirectionCategories(): Promise<CategoryOption[]> {
  return read(`${API}/categories`, "Не удалось загрузить категории");
}

export function parseDirections(text: string): Promise<DirectionsParse> {
  return read(`${API}/parse`, "Не удалось разобрать описание", { method: "POST", body: { text } });
}

export function previewDirections(
  directions: Direction[],
): Promise<{ directions: Direction[]; reach: DirectionsReach }> {
  return read(`${API}/preview`, "Не удалось пересчитать заявки", {
    method: "POST",
    body: { directions: directions.map(toInput) },
  });
}

export function saveDirections(body: {
  about_text: string;
  service_area: string | null;
  delivery_area: string | null;
  directions: Direction[];
}): Promise<DirectionsState> {
  return read(API, "Не удалось сохранить направления", {
    method: "PUT",
    body: { ...body, directions: body.directions.map(toInput) },
  });
}

/** Плашка источника у направления: что у компании за ним стоит. */
export function directionSource(direction: Direction): { label: string; tone: "catalog" | "text" } {
  if (direction.catalog_products > 0) {
    const n = direction.catalog_products;
    const word = pluralWord(n, "товар", "товара", "товаров");
    return { label: `Есть в каталоге · ${n} ${word}`, tone: "catalog" };
  }
  return { label: direction.kind === "service" ? "Услуга" : "Только по описанию", tone: "text" };
}
