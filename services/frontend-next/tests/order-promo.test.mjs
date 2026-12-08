import assert from "node:assert/strict";
import test from "node:test";

import { orderPromoLine, orderPromoPercent, struckUnitPrice } from "../src/lib/order-promo.ts";

/**
 * Промокод БЛАГО в заказе: что зачеркнуть у позиции и какой строкой назвать
 * скидку над итогом — в кабинете компании и в админской карточке одинаково.
 */

const promoItem = (before, paid, percent = 10) => ({
  unit_price: paid,
  price_before_promo: before,
  product_snapshot: { promo_percent: percent },
});
const plainItem = (paid) => ({ unit_price: paid, price_before_promo: null, product_snapshot: {} });

test("зачёркивается цена до промокода, если она выше заплаченной", () => {
  assert.equal(struckUnitPrice(promoItem("5000.00", "4500.00")), 5000);
  assert.equal(struckUnitPrice(plainItem("5000.00")), null);
  // Равная или ниже — не скидка, и зачёркивать нечего.
  assert.equal(struckUnitPrice(promoItem("4500.00", "4500.00")), null);
  assert.equal(struckUnitPrice({ unit_price: null, price_before_promo: "5000" }), null);
});

test("старый заказ: цена «до» без кода и процента всё равно зачёркивается", () => {
  const item = { unit_price: "9000", price_before_promo: "10000", product_snapshot: {} };
  assert.equal(struckUnitPrice(item), 10000);
  assert.equal(orderPromoPercent([item]), null);
});

test("процент берётся из снимков позиций со скидкой", () => {
  assert.equal(orderPromoPercent([plainItem("100"), promoItem("5000", "4500", 10)]), 10);
  assert.equal(orderPromoPercent([plainItem("100")]), null);
  // Позицию добавили при другой скидке: одним числом процент не назвать.
  assert.equal(orderPromoPercent([promoItem("5000", "4500", 10), promoItem("100", "85", 15)]), null);
});

test("строка над итогом: код, процент и сумма", () => {
  const line = orderPromoLine({
    promo_code: "БЛАГО",
    promo_discount: "1000.00",
    items: [promoItem("5000", "4500", 10), plainItem("1200")],
  });
  assert.deepEqual(line, { label: "Промокод БЛАГО −10%", amount: 1000 });
});

test("без процента в снимках строка остаётся, но без процента", () => {
  const line = orderPromoLine({ promo_code: "БЛАГО", promo_discount: "500", items: [plainItem("1")] });
  assert.deepEqual(line, { label: "Промокод БЛАГО", amount: 500 });
});

test("код ввели, но скидки нет: строки нет", () => {
  assert.equal(orderPromoLine({ promo_code: "БЛАГО", promo_discount: null, items: [] }), null);
  assert.equal(orderPromoLine({ promo_code: "БЛАГО", promo_discount: "0.00", items: [] }), null);
  assert.equal(orderPromoLine({ promo_code: null, promo_discount: undefined, items: [] }), null);
});

test("в подписях нет длинного тире", () => {
  const line = orderPromoLine({ promo_code: "БЛАГО", promo_discount: "1", items: [promoItem("2", "1")] });
  assert.ok(!line.label.includes("—"));
});
