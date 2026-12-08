import assert from "node:assert/strict";
import test from "node:test";

import {
  applyDiscount,
  deliveryHint,
  discountRefusal,
  indexPriceKopecks,
  legacyTerms,
  outcomeView,
  closedLabel,
  commonDiscount,
  requestMeta,
  requestPill,
  telHref,
} from "../src/lib/procurement-company-logic.ts";

test("applyDiscount: процент и сумма в копейках, как final_price на сервере", () => {
  assert.equal(applyDiscount(7_490_000, "percent", 10), 6_741_000); // 74 900 ₽ -10% = 67 410 ₽
  assert.equal(applyDiscount(1_000_000, "amount", 150_000), 850_000);
  assert.equal(applyDiscount(1_000, "amount", 5_000), 0);
  assert.equal(applyDiscount(1_000, null, null), 1_000);
  assert.equal(applyDiscount(null, "percent", 10), null);
});

test("applyDiscount: половина копейки округляется к чётному, как round() в Python", () => {
  assert.equal(applyDiscount(5, "percent", 50), 2); // 2.5 -> 2
  assert.equal(applyDiscount(15, "percent", 50), 8); // 7.5 -> 8
});

test("discountRefusal: слова сервера", () => {
  const items = [
    { name: "Люстра", price_kopecks: 1_500_000 },
    { name: "Бра", price_kopecks: null },
  ];
  assert.equal(discountRefusal(items, "amount", 1_500_001), "Скидка больше цены товара «Люстра»");
  assert.equal(discountRefusal(items, "amount", 1_500_000), null);
  assert.equal(discountRefusal(items, "amount", 1_499_999), null);
  assert.equal(discountRefusal(items, "percent", 101), "Процент от 0 до 100");
  assert.equal(discountRefusal(items, "percent", 100), null);
  assert.equal(discountRefusal(items, "percent", 0), null);
  assert.equal(discountRefusal(items, "percent", 99), null);
  assert.equal(discountRefusal(items, null, null), null);
});

test("Четыре позиции из макета дают 155 ₽ скидки и итог 3 745 ₽", () => {
  const rows = [[350, 0], [650, 10], [1100, 0], [1800, 5]];
  const prices = rows.map(([price, percent]) => applyDiscount(price * 100, "percent", percent));
  assert.equal(prices[3], 171_000);
  const total = prices.reduce((sum, price) => sum + price, 0);
  assert.equal(total, 374_500);
  assert.equal(rows.reduce((sum, [price]) => sum + price * 100, 0) - total, 15_500);
});

test("deliveryHint: успеваете или позже срока", () => {
  assert.deepEqual(deliveryHint("2026-11-18", "2026-11-20", 2026), {
    tone: "ok",
    text: "Успеваете: нужно к 20 ноября",
  });
  assert.equal(deliveryHint("2026-11-20", "2026-11-20", 2026).tone, "ok");
  assert.deepEqual(deliveryHint("2026-11-21", "2026-11-20", 2026), {
    tone: "late",
    text: "Позже срока: нужно к 20 ноября",
  });
  assert.equal(deliveryHint(null, "2026-11-20", 2026), null);
  assert.equal(deliveryHint("2026-11-18", null, 2026), null);
});

test("legacyTerms: terms, иначе непустые старые поля через перевод строки", () => {
  assert.equal(legacyTerms({ terms: "Доставка за 3 дня", comment: "x" }), "Доставка за 3 дня");
  assert.equal(
    legacyTerms({ terms: "", delivery_terms: "Доставка", service_terms: " ", comment: "Звоните" }),
    "Доставка\nЗвоните",
  );
  assert.equal(legacyTerms({ terms: null }), "");
});

test("legacyTerms: пробелы по краям срезаются, как strip() на сервере", () => {
  assert.equal(legacyTerms({ terms: "  Доставка за 3 дня \n" }), "Доставка за 3 дня");
  assert.equal(
    legacyTerms({ terms: "  ", delivery_terms: " Доставка ", service_terms: null, comment: "Звоните  " }),
    "Доставка\nЗвоните",
  );
});

test("indexPriceKopecks: 0.0 из индекса значит «нет цены», а не бесплатно", () => {
  assert.equal(indexPriceKopecks(0), null);
  assert.equal(indexPriceKopecks(0.0), null);
  assert.equal(indexPriceKopecks(null), null);
  assert.equal(indexPriceKopecks(undefined), null);
  assert.equal(indexPriceKopecks(-5), null);
  assert.equal(indexPriceKopecks(74900), 7_490_000);
  assert.equal(indexPriceKopecks(10.5), 1050);
  // Строка без цены не мешает скидке суммой и остаётся без цены после скидки.
  const items = [{ name: "Бра", price_kopecks: indexPriceKopecks(0) }];
  assert.equal(discountRefusal(items, "amount", 1_000_000), null);
  assert.equal(applyDiscount(items[0].price_kopecks, "amount", 1_000_000), null);
});

test("outcomeView: у каждого итога своя плашка", () => {
  assert.deepEqual(outcomeView("won"), { label: "Выбрано", tone: "green" });
  assert.deepEqual(outcomeView("rejected"), null);
  assert.deepEqual(outcomeView("lost"), { label: "Заявка закрыта", tone: "gray" });
  assert.deepEqual(outcomeView("cancelled"), { label: "Заявка удалена", tone: "gray" });
  assert.equal(outcomeView(null), null);
});

test("Решение дизайнера скрыто от компании до выбора победителя", () => {
  const sent = { label: "Отправлено", tone: "gray" };
  assert.deepEqual(requestPill({ my_offer_status: "sent", outcome: null }), sent);
  assert.deepEqual(requestPill({ my_offer_status: "rejected", outcome: "rejected" }), sent);
  assert.equal(requestPill({ my_offer_status: null, outcome: null }), null);
  assert.deepEqual(requestPill({ my_offer_status: "accepted", outcome: "won" }), {
    label: "Выбрано", tone: "green",
  });
});

test("Лента показывает только условия текущей заявки", () => {
  const request = { city_name: "Казань", deadline: "2026-12-01", budget_kopecks: 800000, files_count: 3 };
  assert.deepEqual(requestMeta(request, (amount) => `${amount / 100} ₽`, 2026),
    ["Казань", "к 1 декабря", "до 8000 ₽", "3 файла"]);
});

test("commonDiscount: одна скидка на все позиции или null", () => {
  const p = (kind, value) => ({ discount_kind: kind, discount_value: value });
  assert.deepEqual(commonDiscount([p("percent", 10), p("percent", 10)]), { kind: "percent", value: 10 });
  assert.equal(commonDiscount([p("percent", 10), p("percent", 5)]), null);
  assert.equal(commonDiscount([p("percent", 10), p(null, null)]), null);
  assert.equal(commonDiscount([p(null, null)]), null);
  assert.equal(commonDiscount([]), null);
});

test("telHref: только цифры, плюс сохраняется", () => {
  assert.equal(telHref("+7 916 000-00-00"), "tel:+79160000000");
  assert.equal(telHref("8 (916) 000-00-00"), "tel:89160000000");
});

test("closedLabel: день по Москве, год только чужой", () => {
  assert.equal(closedLabel("2026-11-05T09:30:00Z", 2026), "5 ноября");
  // 22:30 UTC 5 ноября — в Москве уже 6-е.
  assert.equal(closedLabel("2026-11-05T22:30:00Z", 2026), "6 ноября");
  assert.equal(closedLabel("2025-12-31T10:00:00Z", 2026), "31 декабря 2025");
  assert.equal(closedLabel(null, 2026), null);
  assert.equal(closedLabel("мусор", 2026), null);
});
