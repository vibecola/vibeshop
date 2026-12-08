/**
 * Характеристики категорий — типы и запросы экрана `/admin/catalog-attributes`.
 *
 * Источник: `GET /api/admin/catalog-attributes/tree` (дерево и справочник),
 * `PUT /api/categories/{id}/attributes`, `POST /api/attributes/`,
 * `PATCH /api/attributes/{id}` в api-server. Разбор решений —
 * `services/api-server/docs/plans/2026-09-11-category-attributes-screen-v2-design.md`.
 *
 * Логика без сети — наследование, поиск, подбор — в `catalog-attributes-logic.ts`:
 * её проверяет `node --test`, а этот файл тянет браузерный `auth-client`.
 *
 * Клиентский модуль: `next/headers` сюда не импортируется, всё через `apiFetch`.
 */

import { apiFetch } from "./auth-client";

/** Как приложение рисует характеристику. */
export type AttributeKind = "number" | "enum" | "color" | "bool" | "text";

/** Как значение хранится и нормализуется. */
export type AttributeValueType = "number" | "enum" | "color" | "bool" | "text";

export type CategoryAttributeNode = {
  attribute_id: number;
  name: string;
  value_type: AttributeValueType;
  kind: AttributeKind;
  unit: string | null;
  filter_type: string;
  is_required: boolean;
  sort_order: number;
  values_total: number;
  values_canonical: number;
  /**
   * Написаний, ждущих решения: не канон, а у живых товаров есть. Словарь общий
   * на каталог, поэтому и число общее. Сервер без этого поля — ноль.
   */
  values_pending?: number;
  /** Товаров категории, у которых характеристика заполнена. */
  filled_count: number;
};

export type CatalogCategoryNode = {
  id: number;
  name: string;
  parent_id: number | null;
  depth: number;
  is_leaf: boolean;
  is_verified: boolean;
  product_count: number;
  attributes: CategoryAttributeNode[];
  /**
   * Товаров узла с хоть одним значением — по каждой характеристике, что у них
   * есть (ключ — id характеристики строкой). Нужна для строк, унаследованных от
   * группы: их `filled_count` посчитан по товарам группы, а не листа.
   */
  filled?: Record<string, number>;
};

export type AttributeSummary = {
  id: number;
  name: string;
  value_type: AttributeValueType;
  unit: string | null;
  is_filterable: boolean;
  filter_type: string;
};

/**
 * Запись справочника с числом товаров — подсказка «встречается в товарах».
 * Приходит вместе с деревом (`dictionary` у `/api/admin/catalog-attributes/tree`).
 */
export type DictionaryAttribute = {
  id: number;
  name: string;
  value_type: AttributeValueType;
  kind: AttributeKind;
  unit: string | null;
  product_count: number;
};

export class CatalogAttributesError extends Error {
  status?: number;

  constructor(message: string, status?: number) {
    super(message);
    this.name = "CatalogAttributesError";
    this.status = status;
  }
}

async function detail(response: Response, fallback: string): Promise<string> {
  const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
  return typeof body?.detail === "string" ? body.detail : fallback;
}

async function expectOk(response: Response | null, fallback: string): Promise<Response> {
  if (!response) throw new CatalogAttributesError("Не удалось связаться с сервером.");
  if (!response.ok) {
    throw new CatalogAttributesError(await detail(response, fallback), response.status);
  }
  return response;
}

export type CatalogTree = {
  categories: CatalogCategoryNode[];
  dictionary: DictionaryAttribute[];
};

/** Дерево и весь справочник одним запросом: подбор ищет по справочнику на экране. */
export async function fetchCatalogTree(): Promise<CatalogTree> {
  const response = await expectOk(
    await apiFetch("/api/admin/catalog-attributes/tree"),
    "Не удалось загрузить дерево категорий.",
  );
  const data = (await response.json().catch(() => null)) as Partial<CatalogTree> | null;
  return {
    categories: Array.isArray(data?.categories) ? data.categories : [],
    dictionary: Array.isArray(data?.dictionary) ? data.dictionary : [],
  };
}

/**
 * Справочник характеристик для добавления в набор.
 *
 * `limit=0` у api-server означает «без ограничения»: справочник читают целиком,
 * потому что поиск по нему идёт на экране, а не запросом на каждую букву.
 */
export async function fetchAttributes(): Promise<AttributeSummary[]> {
  const response = await expectOk(
    await apiFetch("/api/attributes/?limit=0"),
    "Не удалось загрузить справочник характеристик.",
  );
  const data = (await response.json().catch(() => null)) as AttributeSummary[] | null;
  return Array.isArray(data) ? data : [];
}

export async function saveCategoryAttributes(
  categoryId: number,
  attributes: { attribute_id: number; is_required: boolean; sort_order: number }[],
): Promise<void> {
  await expectOk(
    await apiFetch(`/api/categories/${categoryId}/attributes`, {
      method: "PUT",
      body: { attributes },
    }),
    "Не удалось сохранить набор характеристик.",
  );
}

export async function createAttribute(input: {
  name: string;
  value_type: AttributeValueType;
  unit: string | null;
  filter_type: string;
}): Promise<AttributeSummary> {
  const response = await expectOk(
    await apiFetch("/api/attributes/", {
      method: "POST",
      body: {
        name: input.name,
        value_type: input.value_type,
        // Единица живёт отдельно от имени. В базе рядом стоят «Ширина, мм» и
        // «Ширина» — два объекта, потому что единицу вписали в название.
        unit: input.unit || null,
        // Объявленная характеристика по определению участвует в фильтрах: иначе
        // `/categories/{id}/filters` её не отдаст, и экран пообещал бы фильтр,
        // которого в приложении не будет.
        is_filterable: true,
        filter_type: input.filter_type,
      },
    }),
    "Не удалось создать характеристику.",
  );
  return (await response.json()) as AttributeSummary;
}

/**
 * Смена типа характеристики — на весь каталог, а не для одной категории.
 *
 * Тип фильтра, участие в фильтрах и снятие единицы у не-числа сервер
 * выставляет сам (`_with_type_consequences` в api-server), поэтому едут только
 * тип и единица.
 */
export async function changeAttributeType(attributeId: number, choice: KindChoice): Promise<void> {
  await expectOk(
    await apiFetch(`/api/attributes/${attributeId}`, {
      method: "PATCH",
      body: {
        value_type: choice.kind,
        unit: choice.kind === "number" ? choice.unit : null,
      },
    }),
    "Не удалось сменить тип.",
  );
}

// --- Цвета ---

/** Базовый цвет из общего справочника `mydb.color_palette`. */
export type ColorPaletteEntry = {
  id: number;
  name: string;
  hex_code: string;
  sort_order: number;
};

/**
 * Значение цветовой характеристики в том виде, в каком его принимает сервер.
 *
 * `base_color_id` обязателен: без него `create_value` отвечает 400. Он же
 * подсказывает hex по умолчанию, чтобы образец не набирали вслепую.
 */
export type ColorValueInput = {
  display_value: string;
  color_hex: string;
  base_color_id: number;
};

/** Справочник базовых цветов. Ручка публичная, гейта на ней нет. */
export async function fetchColorPalette(): Promise<ColorPaletteEntry[]> {
  const response = await expectOk(
    await apiFetch("/api/attributes/color-palette"),
    "Не удалось загрузить базовые цвета.",
  );
  const data = (await response.json().catch(() => null)) as ColorPaletteEntry[] | null;
  return Array.isArray(data) ? data : [];
}

/** Новый базовый цвет в общий справочник: он один на весь каталог. */
export async function createPaletteColor(input: {
  name: string;
  hex_code: string;
  sort_order: number;
}): Promise<ColorPaletteEntry> {
  const response = await expectOk(
    await apiFetch("/api/attributes/color-palette", { method: "POST", body: input }),
    "Не удалось добавить базовый цвет.",
  );
  return (await response.json()) as ColorPaletteEntry;
}

/**
 * Значение цветовой характеристики.
 *
 * Создаётся и сразу отмечается каноном (`markValueCanonical`): выгрузка для
 * нейронки (`/internal/catalog-spec`) отдаёт только канон, и без отметки
 * вписанный руками цвет до неё не дошёл бы.
 */
export async function createColorValue(
  attributeId: number,
  input: ColorValueInput,
): Promise<{ id: number }> {
  const response = await expectOk(
    await apiFetch("/api/attributes/values", {
      method: "POST",
      body: { attribute_id: attributeId, ...input },
    }),
    `Не удалось добавить значение «${input.display_value}».`,
  );
  return (await response.json()) as { id: number };
}

/** Значение характеристики с числом товаров — ответ `/values/usage`. */
export type AttributeValueUsage = {
  id: number;
  display_value: string;
  color_hex: string | null;
  numeric_value: string | number | null;
  is_canonical: boolean;
  product_count: number;
};

/**
 * Словарь значений по убыванию числа товаров. С `categoryId` товары считаются
 * только в этой ветке: у «Покрытия» обоев и дверей свои значения, и в карточке
 * обоев незачем показывать эмаль.
 */
export async function fetchValueUsage(
  attributeId: number,
  categoryId: number | null,
): Promise<AttributeValueUsage[]> {
  const query = categoryId === null ? "" : `?category_id=${categoryId}`;
  const response = await expectOk(
    await apiFetch(`/api/attributes/${attributeId}/values/usage${query}`),
    "Не удалось загрузить значения характеристики.",
  );
  return (await response.json()) as AttributeValueUsage[];
}

/** Решение по написанию — строка `attribute_value_mappings` (NEC-591). */
export type ValueMapping = {
  id: number;
  raw_key: string;
  action: "map" | "not_value" | "skip";
  canonical_value_ids: number[];
  decided_by: "mechanic" | "ai" | "human";
  product_count: number;
  created_at: string;
};

/**
 * Решения, касающиеся характеристики: её написания и те, что сведены в её
 * канон из других характеристик.
 */
export async function fetchMappings(attributeId: number): Promise<ValueMapping[]> {
  const response = await expectOk(
    await apiFetch(`/api/admin/attribute-normalization/mappings?attribute_id=${attributeId}`),
    "Не удалось загрузить решения по значениям.",
  );
  return (await response.json()) as ValueMapping[];
}

/** Пример товара с неразобранным написанием — из очереди разбора. */
export type QueueExample = { product_id: number; name: string; category: string | null };

/**
 * Примеры товаров у неразобранных написаний характеристики, по id значения.
 *
 * Берутся из той же очереди, что читает нейронка: «Дуб муссон» без «Акустической
 * панели Сканди» не решить, а в словаре только числа. Первые двести по числу
 * товаров — дальше примеров не будет, решать можно и без них.
 */
export async function fetchQueueExamples(attributeId: number): Promise<Map<number, QueueExample[]>> {
  const response = await expectOk(
    await apiFetch(`/api/admin/attribute-normalization/queue?attribute_id=${attributeId}&limit=200`),
    "Не удалось загрузить примеры товаров.",
  );
  const items = (await response.json()) as { value_id: number; examples: QueueExample[] }[];
  return new Map(items.map((item) => [item.value_id, item.examples]));
}

export type ValueDecision = {
  value_id: number;
  action: "map" | "not_value" | "skip" | "canonize";
  canonical_value_ids?: number[];
};

/**
 * Решение по значению. Применяется к товарам сразу и дальше — при каждой
 * записи импортом и в кабинете. Возвращает, сколько товаров перевешено.
 */
export async function decideValue(decision: ValueDecision): Promise<{ products: number }> {
  const response = await expectOk(
    await apiFetch("/api/admin/attribute-normalization/decide", { method: "POST", body: decision }),
    "Не удалось сохранить решение.",
  );
  return (await response.json()) as { products: number };
}

/** Внести значение в канон или убрать из него. */
export async function setValueCanonical(valueId: number, canonical: boolean): Promise<void> {
  await expectOk(
    await apiFetch(`/api/attributes/values/${valueId}`, {
      method: "PATCH",
      body: { is_canonical: canonical },
    }),
    canonical ? "Не удалось внести значение в канон." : "Не удалось убрать значение из канона.",
  );
}

export async function markValueCanonical(valueId: number): Promise<void> {
  await expectOk(
    await apiFetch(`/api/attributes/values/${valueId}`, {
      method: "PATCH",
      body: { is_canonical: true },
    }),
    "Не удалось внести значение в список для нейронки.",
  );
}

export type CategoryIndex = Map<number, CatalogCategoryNode>;

export const KIND_LABELS: Record<AttributeKind, string> = {
  number: "Число",
  enum: "Строка",
  color: "Цвет",
  bool: "Да или нет",
  text: "Текст",
};

/** Как каждый вид рисуется в приложении. Подпись видна рядом с характеристикой. */
export const KIND_HINTS: Record<AttributeKind, string> = {
  number: "Ползунок от и до в фильтре",
  enum: "Галочки в фильтре",
  color: "Кружки с цветом в фильтре",
  bool: "Один переключатель",
  text: "В фильтры не попадает",
};

/** Тип фильтра, который получает характеристика этого вида. */
export const FILTER_TYPE_BY_KIND: Record<AttributeKind, string> = {
  number: "range",
  enum: "checkbox",
  color: "color",
  bool: "toggle",
  text: "checkbox",
};

/**
 * Типы, которые экран характеристик категорий задаёт. `bool` и `text` остаются
 * в справочнике, но в требования не идут: «Диммируемый» укладывается в строку
 * «да / нет», а `text` в фильтры не попадает вовсе.
 */
export const SPEC_KINDS: AttributeKind[] = ["number", "enum", "color"];

export function isSpecKind(kind: AttributeKind): boolean {
  return SPEC_KINDS.includes(kind);
}

/** «Число · см», «Строка», «Цвет». */
export function kindLabel(kind: AttributeKind, unit: string | null): string {
  return unit ? `${KIND_LABELS[kind]} · ${unit}` : KIND_LABELS[kind];
}

/**
 * Выбор типа: единица бывает только у числа, значения только у цвета.
 *
 * `values` — то, что человек вписал руками в выборе типа. У остальных типов
 * его нет: числа нейронка возьмёт из карточки, строки подберёт по описанию, а
 * hex знает только человек.
 */
export type KindChoice = {
  kind: AttributeKind;
  unit: string | null;
  values?: ColorValueInput[];
};

