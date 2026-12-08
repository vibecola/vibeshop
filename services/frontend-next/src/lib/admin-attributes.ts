/**
 * Справочник характеристик — экран `/admin/attributes`.
 *
 * Порт инлайнового скрипта из `templates/admin/attributes.html`. Экран отвечает
 * на вопрос «что у нас вообще заведено»: плоский список из трёхсот с лишним
 * характеристик, у каждой вид значения, единица и участие в фильтрах.
 *
 * Это не второй `/admin/catalog-attributes`. Там дерево и вопрос «что нужно вот
 * на этой полке», здесь весь справочник целиком. Общее у них — сама
 * характеристика, и она описана один раз, в `lib/catalog-attributes.ts`:
 * `AttributeSummary`, чтение справочника, подписи видов и тип фильтра для
 * каждого вида. Второе описание тех же полей разошлось бы с первым.
 */

import { apiFetch } from "./auth-client";
import {
  FILTER_TYPE_BY_KIND,
  KIND_LABELS,
  type AttributeSummary,
  type AttributeValueType,
} from "./catalog-attributes";

export { fetchAttributes } from "./catalog-attributes";
export type { AttributeSummary } from "./catalog-attributes";

/** `AttributeBase.unit` в api-server: `max_length=20`. */
export const ATTRIBUTE_UNIT_MAX = 20;

/**
 * Типы фильтра в порядке показа.
 *
 * Собраны из `FILTER_TYPE_BY_KIND`, а не выписаны заново: там уже сказано, какой
 * тип фильтра получает каждый вид характеристики, и свой список здесь был бы
 * вторым ответом на тот же вопрос. Старый select знал только три из них и
 * дорисовывал четвёртый скрытой опцией, когда встречал его в данных: `toggle`
 * у переключателей («диммируемый», «влагозащита») в списке не значился вовсе.
 */
export const FILTER_TYPES: string[] = Array.from(
  new Set([
    FILTER_TYPE_BY_KIND.enum,
    FILTER_TYPE_BY_KIND.number,
    FILTER_TYPE_BY_KIND.color,
    FILTER_TYPE_BY_KIND.bool,
  ]),
);

/** Подпись вида значения. `KIND_LABELS` знает все пять, включая «Да или нет». */
export function valueTypeLabel(type: AttributeValueType): string {
  return KIND_LABELS[type] ?? type;
}

/** Цвет плашки вида. Только оформление: смысл несёт подпись рядом. */
export const VALUE_TYPE_CLASS: Record<AttributeValueType, string> = {
  color: "bg-pink-100 text-pink-700",
  enum: "bg-violet-100 text-violet-700",
  number: "bg-blue-100 text-blue-700",
  bool: "bg-emerald-100 text-emerald-700",
  text: "bg-gray-100 text-gray-600",
};

export class AdminAttributesError extends Error {}

/**
 * Правка одной характеристики.
 *
 * Единица снимается только вместе с видом значения, и это не украшение.
 * `AttributeUpdate` требует «хотя бы одно поле», а пустую единицу за поле не
 * считает: `any([name, value_type, unit, is_filterable is not None, filter_type])`
 * на `{"unit": null}` даёт ложь, и сервер отвечает 422. Поэтому при снятии
 * единицы рядом едет текущий вид значения: он не меняется, проверку «нельзя
 * менять тип, пока есть значения» не задевает, и запрос перестаёт быть пустым.
 * Старый экран этого не знал и на очистку единицы показывал «Ошибка сохранения»
 * с откатом поля.
 */
export async function updateAttribute(
  attribute: AttributeSummary,
  patch: { is_filterable?: boolean; filter_type?: string; unit?: string | null },
): Promise<AttributeSummary> {
  const body: Record<string, unknown> = { ...patch };
  if ("unit" in patch && !patch.unit) body.value_type = attribute.value_type;

  const response = await apiFetch(`/api/attributes/${attribute.id}`, {
    method: "PATCH",
    body,
  });
  if (!response) throw new AdminAttributesError("Не удалось связаться с сервером.");
  if (!response.ok) {
    const data = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    throw new AdminAttributesError(
      typeof data?.detail === "string" ? data.detail : "Не удалось сохранить характеристику.",
    );
  }
  return (await response.json()) as AttributeSummary;
}
