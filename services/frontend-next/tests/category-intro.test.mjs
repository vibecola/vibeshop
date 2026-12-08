import assert from "node:assert/strict";
import test from "node:test";

import { categoryFacts, categoryIntro, priceRange } from "../src/lib/public-categories-logic.ts";
import { isCountryName } from "../src/lib/product-seo.ts";

/**
 * Вводный абзац категории из фасетов Typesense. Фасеты — как у «Диванов»
 * (категория 412) на 2026-12-04.
 */

const fmt = (n) => `${String(n).replace(/\B(?=(\d{3})+(?!\d))/g, " ")} ₽`;

const facet = (field, counts, stats = {}) => ({
  field_name: field,
  counts: counts.map(([value, count]) => ({ value, count })),
  stats,
});

const sofas = [
  facet("price", [["250000", 28]], { min: 34200, max: 807050, total_values: 175 }),
  facet("unit", [["шт", 370], ["Штука", 6]]),
  facet(
    "company_name",
    [["СОН И СОВА", 196], ["AP home", 63], ["Мебель Братьев Баженовых", 41], ["EGOIST", 20]],
    { total_values: 11 },
  ),
  facet("brand", [
    ["Son and Sova", 158],
    ["Мебель Братьев Баженовых", 41],
    ["МЕБЕЛЬНАЯ ФАБРИКА АПРИОРИ ООО", 12],
    ["ASHLEY FURNITURE INDUSTRIES INC.", 8],
    ["Беларусь", 7],
    ["DIVVI", 7],
    ["POSIJU", 6],
    ["FURNY", 4],
    ["AP HOME", 4],
  ]),
  facet("has_discount", [["false", 370], ["true", 6]]),
];

test("categoryFacts: продавцы, бренды без юрлиц и стран, скидки", () => {
  const facts = categoryFacts(sofas, 376, isCountryName);
  assert.deepEqual(facts.price, { min: 34200, max: 807050, unit: null });
  assert.equal(facts.sellerCount, 11);
  assert.deepEqual(facts.sellers, ["СОН И СОВА", "AP home", "Мебель Братьев Баженовых"]);
  // «Мебель Братьев Баженовых» и «AP HOME» — это продавцы, их бренд не повторяем.
  assert.deepEqual(facts.brands, ["Son and Sova", "DIVVI", "POSIJU", "FURNY"]);
  assert.equal(facts.discounted, 6);
});

test("categoryFacts: цена за м² подписывается, смешанные единицы — без цены", () => {
  const tile = [
    facet("price", [], { min: 990, max: 5400 }),
    facet("unit", [["м2", 170], ["шт", 11]]),
  ];
  assert.deepEqual(categoryFacts(tile, 181).price, { min: 990, max: 5400, unit: "м2" });

  const mixed = [
    facet("price", [], { min: 100, max: 5400 }),
    facet("unit", [["м2", 50], ["шт", 50]]),
  ];
  assert.equal(categoryFacts(mixed, 100).price, null);
});

test("categoryIntro: полный абзац", () => {
  const facts = categoryFacts(sofas, 376, isCountryName);
  assert.equal(
    categoryIntro("Диваны", 376, facts, ["Прямые диваны", "Угловые диваны"], fmt),
    "В разделе «Диваны» — 376 товаров от 11 продавцов: СОН И СОВА, AP home, Мебель Братьев Баженовых и других. " +
      "Цены от 34 200 до 807 050 ₽. Бренды: Son and Sova, DIVVI, POSIJU, FURNY. " +
      "Подразделы: прямые диваны, угловые диваны. Со скидкой — 6 товаров.",
  );
});

test("categoryIntro: один продавец и пустые фасеты — только то, что известно", () => {
  const facts = categoryFacts([facet("company_name", [["Арлайт", 12]], { total_values: 1 })], 12);
  assert.equal(
    categoryIntro("Профили", 12, facts, [], fmt),
    "В разделе «Профили» — 12 товаров от продавца Арлайт.",
  );
});

test("priceRange: одна цена и единица", () => {
  assert.equal(priceRange({ min: 1290, max: 1290, unit: "м2" }, fmt), "1 290 ₽ за м2");
  assert.equal(priceRange({ min: 990, max: 5400, unit: null }, fmt), "от 990 до 5 400 ₽");
});

test("categoryFacts: у раздела с подразделами вилки цен нет", () => {
  assert.equal(categoryFacts(sofas, 376, isCountryName, true).price, null);
});

test("categoryIntro: подразделов в тексте не больше шести", () => {
  const facts = categoryFacts([], 10);
  const names = ["А", "Б", "В", "Г", "Д", "Е", "Ж", "З"];
  assert.match(categoryIntro("Свет", 10, facts, names, fmt), /Подразделы: а, б, в, г, д, е и ещё 2\./);
});
