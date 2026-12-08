/**
 * Промокод БЛАГО в заказе: что зачеркнуть у позиции и как назвать строку
 * скидки над итогом. Один ответ на кабинет компании и на админскую карточку.
 *
 * Без рантайм-импортов: его герметично проверяет `npm run test:order-promo`,
 * а Node берёт `.ts` напрямую только пока в модуле нечего собирать. Деньги
 * форматирует вызывающий (`fmtMoney` из `lib/orders.ts`).
 *
 * Цена позиции в заказе уже со скидкой, и скидка запечена в снимок при
 * оформлении: заказ, оформленный при скидке, не меняется после её конца.
 * Процента на заказе нет, он лежит в снимке позиции (`promo_percent`).
 */

type Num = string | number | null | undefined;

function toNumber(value: Num): number | null {
  if (value === null || value === undefined) return null;
  const n = typeof value === "number" ? value : Number.parseFloat(value);
  return Number.isFinite(n) ? n : null;
}

export type PromoItem = {
  unit_price: Num;
  price_before_promo?: Num;
  product_snapshot?: { promo_percent?: number | null } | null;
};

/**
 * Цена за единицу до промокода, если её есть смысл зачеркнуть; иначе `null`.
 *
 * Зачёркивается только цена выше той, что заплачена: снимок старого заказа
 * (№98) хранит цену «до» под другим ключом, и сервер отдаёт её тем же полем.
 */
export function struckUnitPrice(item: PromoItem): number | null {
  const before = toNumber(item.price_before_promo);
  const paid = toNumber(item.unit_price);
  if (before === null || paid === null) return null;
  return before > paid ? before : null;
}

/**
 * Процент промокода в заказе: из снимков позиций со скидкой.
 *
 * `null`, если его не назвать одним числом: снимков с процентом нет, или
 * менеджер добавил позицию уже при другой скидке, и проценты разошлись.
 */
export function orderPromoPercent(items: PromoItem[]): number | null {
  let found: number | null = null;
  for (const item of items) {
    const percent = item.product_snapshot?.promo_percent;
    if (typeof percent !== "number" || !Number.isFinite(percent)) continue;
    if (found !== null && found !== percent) return null;
    found = percent;
  }
  return found;
}

export type OrderPromoInput = {
  promo_code?: string | null;
  promo_discount?: Num;
  items: PromoItem[];
};

export type OrderPromoLine = {
  /** «Промокод БЛАГО −10%» или без процента, если его не назвать одним числом. */
  label: string;
  /** Сколько рублей снял код, положительное число. */
  amount: number;
};

/**
 * Строка скидки над итогом или `null`, когда промокод ничего не снял.
 *
 * Код ложится на заказ и тогда, когда ни одна позиция компании не подешевела:
 * `promo_discount` у такого заказа пустой, и строки нет.
 */
export function orderPromoLine(order: OrderPromoInput): OrderPromoLine | null {
  const amount = toNumber(order.promo_discount);
  if (amount === null || !(amount > 0)) return null;
  const code = order.promo_code?.trim() || "БЛАГО";
  const percent = orderPromoPercent(order.items);
  return {
    label: percent !== null ? `Промокод ${code} −${percent}%` : `Промокод ${code}`,
    amount,
  };
}
