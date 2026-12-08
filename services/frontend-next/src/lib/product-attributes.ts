/**
 * Характеристики карточки товара → тело запроса.
 *
 * Отдельно от `AttributesEditor.tsx`, чтобы проверять `node --test` без сборки
 * (`tests/product-attributes.test.mjs`): здесь только `import type`.
 */

import type { AttributeRow } from "@/components/product/AttributesEditor";

/**
 * Строки → тело запроса. Безымянные строки отбрасываются.
 *
 * Одна характеристика может встретиться несколько раз: после разбора наборов
 * (NEC-591) у товара бывает «Цвет: Хром» и «Цвет: Белый». Такие значения уходят
 * списком — карточка отправляет характеристики при каждом сохранении, и при
 * `Record<имя, строка>` выжило бы последнее, а сервер удалил бы остальные.
 * Одно значение по-прежнему уходит строкой.
 */
export function collectAttributes(rows: AttributeRow[]): Record<string, string | string[]> {
  const byName = new Map<string, string[]>();
  for (const row of rows) {
    const name = row.name.trim();
    if (!name) continue;
    const value = row.value.trim();
    const values = byName.get(name) ?? [];
    if (!values.includes(value)) values.push(value);
    byName.set(name, values);
  }
  const attrs: Record<string, string | string[]> = {};
  for (const [name, values] of byName) {
    attrs[name] = values.length === 1 ? values[0] : values;
  }
  return attrs;
}
