import { apiGetAuthed } from "./api";
import type { Product } from "./product";
import { productLoadEndpoint, type ProductScope } from "./product-scope";

/**
 * Товар, с которого начинают новый вариант группы: `?from=` у формы нового
 * товара.
 *
 * Варианты одной группы отличаются одной-двумя характеристиками, а всё
 * остальное у них общее. Пустая форма заставляла набирать бренд, описание,
 * комплектацию и гарантию заново ради того, чтобы поменять объём.
 *
 * Берётся сохранённый товар с сервера, а не то, что было на экране: образец
 * обязан существовать, а несохранённую форму переход всё равно спрашивает.
 * Товар чужой группы образцом не становится: адрес мог быть собран руками, и
 * тогда форма молча подставила бы поля совсем другого товара.
 */
export async function loadVariantTemplate(
  scope: ProductScope,
  groupId: number | null,
  fromParam: string | undefined,
): Promise<Product | null> {
  if (!groupId || !fromParam || !/^\d+$/.test(fromParam)) return null;
  const result = await apiGetAuthed<Product>(productLoadEndpoint(scope, fromParam));
  if (result.status !== "authenticated") return null;
  return result.data.product_group_id === groupId ? result.data : null;
}
