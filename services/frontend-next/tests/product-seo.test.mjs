import assert from "node:assert/strict";
import test from "node:test";

import {
  brandOrCountry,
  productMetaDescription,
  productPlainText,
  productSchemaDescription,
  productTitle,
  specSummary,
} from "../src/lib/product-seo.ts";

/**
 * Заголовок и описание товара для выдачи. Примеры — товары, на которых аудит
 * 2026-12-04 нашёл дубли и описания «цена. продавец.».
 */

const chair = {
  name: "Стул Анастасия барный",
  sku: "7699",
  priceText: "35 054 ₽",
  stock: "on_order",
  description:
    "<p>Барный стул Анастасия из массива дуба покрыт маслом OSMO. Каркас собран на шкантах и клею.</p><p>В основе — сиденье 45 см.</p>",
  aboutProduct: "",
  attributes: [
    { name: "Ширина сиденья", value: "45 см" },
    { name: "Страна-производитель", value: "Беларусь" },
  ],
  axes: [],
  companyName: "ДВЕРЯГИН",
};

test("title: без осей различает варианты артикулом", () => {
  assert.equal(productTitle(chair), "Стул Анастасия барный, арт. 7699 — Благоустрой");
  assert.notEqual(productTitle(chair), productTitle({ ...chair, sku: "7697" }));
});

test("title: оси варианта важнее артикула и не повторяют название", () => {
  const sofa = {
    ...chair,
    name: "Диван Варио серый",
    axes: [
      { name: "Цвет", current: "серый" },
      { name: "Ширина", current: "220 см" },
    ],
  };
  assert.equal(productTitle(sofa), "Диван Варио серый, 220 см — Благоустрой");
});

test("title: длинное название не получает артикул, а суффикс уходит первым", () => {
  const psu = {
    ...chair,
    name: "Блок питания ARJ-SP-40250-PFC-R (10W, 27-40V, 250mA) (Arlight, IP44 Пластик, 5 лет)",
    sku: "028174",
  };
  assert.equal(productTitle(psu), psu.name);
});

test("description: начинается с товара, цена и продавец в конце", () => {
  const text = productMetaDescription(chair);
  assert.ok(!/^\d/.test(text), text);
  assert.ok(text.startsWith("Барный стул Анастасия из массива дуба"), text);
  assert.ok(text.endsWith("Цена 35 054 ₽, под заказ, продавец — ДВЕРЯГИН."), text);
  assert.ok(text.length <= 160, `${text.length}: ${text}`);
});

test("description: без текста — характеристики, а не голая цена", () => {
  const bare = { ...chair, description: "", name: "Ограждение стеклянное 3050×2350" };
  const text = productMetaDescription(bare);
  assert.ok(text.startsWith("Ширина сиденья: 45 см; страна-производитель: Беларусь."), text);
});

test("description: нет ни текста, ни характеристик — название", () => {
  const bare = { ...chair, description: "", attributes: [], priceText: null, companyName: "ПроЗа Юг" };
  assert.equal(
    productMetaDescription(bare),
    "Стул Анастасия барный. Цена по запросу, под заказ, продавец — ПроЗа Юг.",
  );
});

test("description: длинное первое предложение режется по слову и укладывается в 160", () => {
  const long = { ...chair, description: "Очень ".repeat(60) + "длинный текст без точки" };
  const text = productMetaDescription(long);
  assert.ok(text.length <= 160, `${text.length}`);
  assert.match(text, /… Цена 35 054 ₽/);
});

test("schema description: только текст, без цены и продавца", () => {
  const text = productSchemaDescription(chair);
  assert.ok(text.startsWith("Барный стул Анастасия"), text);
  assert.ok(!text.includes("₽") && !text.includes("ДВЕРЯГИН"), text);
  assert.equal(productSchemaDescription({ ...chair, description: "", attributes: [] }), null);
});

test("plain text: теги, сущности и точки абзацев", () => {
  assert.equal(
    productPlainText("<p>Цвет&nbsp;&laquo;дуб&raquo;.</p><p>Размер 45&#160;см</p>"),
    "Цвет «дуб». Размер 45 см.",
  );
});

test("specSummary: длинные значения пропускаются, «;» становится запятой", () => {
  assert.equal(
    specSummary([
      { name: "Материал", value: "дуб;ясень" },
      { name: "Описание", value: "x".repeat(60) },
      { name: "Цвет", value: "натуральный" },
    ]),
    "Материал: дуб, ясень; цвет: натуральный",
  );
});

test("brandOrCountry: страна в поле бренда — это страна", () => {
  assert.deepEqual(brandOrCountry("Беларусь"), { brand: null, country: "Беларусь" });
  assert.deepEqual(brandOrCountry(" Arlight "), { brand: "Arlight", country: null });
  assert.deepEqual(brandOrCountry(""), { brand: null, country: null });
});

test("description: длинное имя продавца не вытесняет текст о товаре", () => {
  const text = productMetaDescription({
    ...chair,
    companyName: "Сеть салонов дверей и интерьерных решений ДВЕРЯГИН",
  });
  assert.ok(text.endsWith("Цена 35 054 ₽, под заказ."), text);
  assert.ok(!text.includes("ДВЕРЯГИН"), text);
});
