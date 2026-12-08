import assert from "node:assert/strict";
import test from "node:test";

import {
  buildCategoryTree,
  categoryTrail,
  neighbourPage,
  productCount,
} from "../src/lib/public-categories-logic.ts";

const pathOf = (id, name) => `/catalog/kategoriya/${name}-${id}`;

const catalog = [
  { id: "cat_1", name: "Полы", parent_id: null, sort_order: 2 },
  { id: "cat_2", name: "Освещение", sort_order: 1, thumbnail_url: "https://x/2.webp" },
  { id: "cat_10", name: "Ламинат", parent_id: "cat_1", sort_order: 2 },
  { id: "cat_11", name: "Инженерная доска", parent_id: "cat_1", sort_order: 1 },
  { id: "cat_12", name: "Пробка", parent_id: "cat_1", sort_order: 3 },
  { id: "cat_20", name: "Люстры", parent_id: "cat_3" },
  { id: "room_5", name: "Кухня" },
];
const facets = [
  { value: "1", count: 30 },
  { value: "2", count: 5 },
  { value: "10", count: 20 },
  { value: "11", count: 10 },
  { value: "20", count: 4 },
];

test("buildCategoryTree: только категории с товарами, в порядке каталога", () => {
  const tree = buildCategoryTree(catalog, facets, pathOf);
  // «Пробка» без товаров и документ комнаты в дерево не попали.
  assert.deepEqual([...tree.byId.keys()].sort((a, b) => a - b), [1, 2, 10, 11, 20]);
  assert.deepEqual(tree.byId.get(1).children, [11, 10]);
  assert.equal(tree.byId.get(1).count, 30);
  assert.equal(tree.byId.get(2).thumbnail, "https://x/2.webp");
  assert.equal(tree.byId.get(11).path, "/catalog/kategoriya/Инженерная доска-11");
});

test("buildCategoryTree: сирота без родителя в дереве становится корнем", () => {
  const tree = buildCategoryTree(catalog, facets, pathOf);
  // Родителя cat_3 нет в каталоге — «Люстры» не теряются.
  assert.deepEqual(tree.roots, [20, 2, 1]);
});

test("categoryTrail: от корня до категории, пусто для неизвестной", () => {
  const tree = buildCategoryTree(catalog, facets, pathOf);
  assert.deepEqual(
    categoryTrail(tree, 10).map((c) => c.name),
    ["Полы", "Ламинат"],
  );
  assert.deepEqual(categoryTrail(tree, 12), []);
  assert.deepEqual(categoryTrail(tree, null), []);
});

test("categoryTrail: цикл в parent_id не зацикливает", () => {
  const tree = buildCategoryTree(
    [
      { id: "cat_1", name: "А", parent_id: "cat_2" },
      { id: "cat_2", name: "Б", parent_id: "cat_1" },
    ],
    [
      { value: "1", count: 1 },
      { value: "2", count: 1 },
    ],
    pathOf,
  );
  assert.ok(categoryTrail(tree, 1).length <= 2);
});

test("productCount: склонение и разряды через неразрывный пробел", () => {
  assert.equal(productCount(1), "1\u00a0товар");
  assert.equal(productCount(3), "3\u00a0товара");
  assert.equal(productCount(11), "11\u00a0товаров");
  assert.equal(productCount(21), "21\u00a0товар");
  assert.equal(productCount(112), "112\u00a0товаров");
  assert.equal(productCount(26378), "26\u00a0378\u00a0товаров");
});

test("neighbourPage: стабильна для товара и не выходит за раздел", () => {
  assert.equal(neighbourPage(18342, 5, 9), 1);
  const page = neighbourPage(18342, 900, 9);
  assert.equal(page, neighbourPage(18342, 900, 9));
  assert.ok(page >= 1 && page <= 100);
});
