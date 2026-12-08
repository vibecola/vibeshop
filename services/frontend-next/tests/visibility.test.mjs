import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { PRODUCT_SHELF_LABEL, productShelf } from "../src/lib/visibility.ts";

/**
 * Плашка товара говорит, видят ли его покупатели, а не нажата ли публикация
 * (NEC-412).
 *
 * Кабинет перевели на `is_public` в первом заходе, а две админские плитки так и
 * писали «Опубликован» по `is_published`: карточка того же товара отвечала
 * «Покупатели не видят этот товар». `visibility.ts` без рантайм-импортов, и
 * Node берёт его напрямую.
 */

const ON_SHELF = {
  category_id: 5,
  is_published: true,
  is_public: true,
  is_nationwide: false,
  city_ids: [1],
};

test("опубликованный и видимый товар стоит на витрине", () => {
  assert.equal(productShelf(ON_SHELF), "on_shelf");
});

test("индекс скрыл товар: категория, проверка или скрытый профиль", () => {
  assert.equal(productShelf({ ...ON_SHELF, is_public: false }), "hidden");
});

test("без города и без всей России товар не виден, хотя is_public у него true", () => {
  assert.equal(productShelf({ ...ON_SHELF, city_ids: [] }), "hidden");
  assert.equal(productShelf({ ...ON_SHELF, city_ids: [], is_nationwide: true }), "on_shelf");
});

test("молчание индекса не приговор: без поля нельзя сказать «не видят»", () => {
  const { is_public, is_nationwide, city_ids, ...bare } = ON_SHELF;
  assert.equal(productShelf(bare), "on_shelf");
});

test("кабинет закрыл витрину целиком: все опубликованные не видны", () => {
  assert.equal(productShelf(ON_SHELF, true), "hidden");
});

test("черновик и ждущий категории важнее скрытости", () => {
  assert.equal(productShelf({ ...ON_SHELF, is_published: false, is_public: false }), "draft");
  assert.equal(productShelf({ ...ON_SHELF, category_id: 0, is_public: false }), "no_category");
});

test("ни одна подпись не называет состояние словом «Опубликован»", () => {
  for (const label of Object.values(PRODUCT_SHELF_LABEL)) {
    assert.doesNotMatch(label, /опубликован/i);
  }
});

test("вкладки админки делят опубликованное по видимости, с городом", () => {
  const source = readFileSync(new URL("../src/lib/admin-products.ts", import.meta.url), "utf8");
  assert.doesNotMatch(
    source,
    /status === "published"\) filters\.push\("is_published:true"\)/,
    "«На витрине» снова считает нажатую кнопку, а не видимость",
  );
  assert.match(source, /is_public:true && \(is_nationwide:true \|\| city_ids:>0\)/);
  assert.match(source, /companiesWithoutCity\(\)/);
});

test("плитки товара не решают про витрину сами по is_published", () => {
  const tiles = [
    "src/app/products/ProductCard.tsx",
    "src/components/admin/ProductCard.tsx",
    "src/app/admin/room-categories/CategoryProductsSheet.tsx",
  ];
  for (const path of tiles) {
    const source = readFileSync(new URL(`../${path}`, import.meta.url), "utf8");
    assert.match(source, /productShelf\(/, `${path}: плашка должна идти через productShelf`);
    assert.doesNotMatch(source, /"Опубликован"/, `${path}: «Опубликован» на плитке вернулся`);
  }
});
