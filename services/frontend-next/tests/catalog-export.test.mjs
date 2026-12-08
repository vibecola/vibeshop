import assert from "node:assert/strict";
import test from "node:test";

import {
  categoryNote,
  downloadedToast,
  downloadState,
  EXPORT_MAX_PRODUCTS,
  exportableProducts,
  exportQuery,
  fileNameFromDisposition,
  filterCategories,
  selectedProducts,
} from "../src/lib/catalog-export-logic.ts";

/**
 * Выгрузка каталога: счёт выбранного, запрос к серверу и подписи шторки.
 *
 * Число на кнопке — обещание «в файле будет столько»; счёт по плоскому списку
 * с родителями и детьми легко ошибается вдвое, и на экране это правдоподобно.
 */

const OVERVIEW = {
  total: 120,
  uncategorized: 20,
  without_sku: 0,
  uncategorized_without_sku: 0,
  categories: [
    { id: 1, path: "Свет", products: 10, without_sku: 0, is_verified: true },
    { id: 2, path: "Свет / Люстры", products: 30, without_sku: 0, is_verified: true },
    { id: 3, path: "Светильники уличные", products: 5, without_sku: 0, is_verified: false },
    { id: 4, path: "Мебель / Ёлочные игрушки", products: 55, without_sku: 0, is_verified: true },
  ],
};

const n = (overview, selection) => selectedProducts(overview, selection).products;
const count = (products, withoutSku = 0) => ({ products, withoutSku });

const picked = (categoryIds, uncategorized = false) => ({
  mode: "picked",
  categoryIds,
  uncategorized,
});

test("весь каталог — итог сервера", () => {
  assert.equal(n(OVERVIEW, { mode: "all" }), 120);
});

test("категория берётся с подкатегориями, родитель и ребёнок не считаются дважды", () => {
  assert.equal(n(OVERVIEW, picked([1])), 40);
  assert.equal(n(OVERVIEW, picked([1, 2])), 40);
  assert.equal(n(OVERVIEW, picked([2])), 30);
});

test("«Свет» не захватывает «Светильники»: подкатегория — только после разделителя", () => {
  assert.equal(n(OVERVIEW, picked([1, 3])), 45);
});

test("товары без категории добавляются отдельно", () => {
  assert.equal(n(OVERVIEW, picked([2], true)), 50);
  assert.equal(n(OVERVIEW, picked([], true)), 20);
});

test("запрос к серверу", () => {
  assert.equal(exportQuery({ mode: "all" }), "");
  assert.equal(exportQuery(picked([1, 2])), "?category_id=1&category_id=2&uncategorized=false");
  // Пустой список сервер понял бы как «все»: «ни одной» — это ноль.
  assert.equal(exportQuery(picked([], true)), "?category_id=0&uncategorized=true");
});

test("поиск без учёта регистра и «ё»", () => {
  assert.deepEqual(
    filterCategories(OVERVIEW.categories, " елочные ").map((c) => c.id),
    [4],
  );
  assert.equal(filterCategories(OVERVIEW.categories, "").length, 4);
});

test("кнопка: пустой выбор, пусто, слишком много, обычный случай", () => {
  assert.deepEqual(downloadState(count(0), picked([])), {
    label: "Скачать файл",
    disabled: true,
    hint: "Отметьте хотя бы одну категорию.",
  });
  assert.equal(downloadState(count(0), { mode: "all" }).hint, "В выбранном нет товаров.");
  const tooMany = downloadState(count(EXPORT_MAX_PRODUCTS + 1), { mode: "all" });
  assert.equal(tooMany.disabled, true);
  assert.match(tooMany.hint, /частями/);
  assert.deepEqual(downloadState(count(1), { mode: "all" }), {
    label: "Скачать 1 товар",
    disabled: false,
    hint: null,
  });
  assert.equal(downloadState(count(3), { mode: "all" }).label, "Скачать 3 товара");
  assert.equal(downloadState(count(2611), { mode: "all" }).label, "Скачать 2 611 товаров");
});

test("имя файла из заголовка", () => {
  assert.equal(
    fileNameFromDisposition('attachment; filename="catalog-7-2026-09-17.xlsx"', "x.xlsx"),
    "catalog-7-2026-09-17.xlsx",
  );
  assert.equal(fileNameFromDisposition(null, "x.xlsx"), "x.xlsx");
});

test("уведомление после скачивания", () => {
  assert.equal(downloadedToast(61, 0), "Файл скачан: 61 товар");
  assert.equal(
    downloadedToast(61, 2),
    "Файл скачан: 61 товар. Не вошли товары без артикула: 2 — добавьте его в карточке.",
  );
});

test("товары без артикула в файл не входят и не считаются", () => {
  // Компания 22: единственный товар категории заведён в кабинете без артикула.
  const overview = {
    total: 2,
    uncategorized: 1,
    without_sku: 1,
    uncategorized_without_sku: 0,
    categories: [{ id: 16, path: "Ремонт", products: 1, without_sku: 1, is_verified: true }],
  };
  assert.deepEqual(selectedProducts(overview, picked([16])), { products: 0, withoutSku: 1 });
  assert.deepEqual(selectedProducts(overview, { mode: "all" }), { products: 1, withoutSku: 1 });

  const blocked = downloadState(count(0, 1), picked([16]));
  assert.equal(blocked.disabled, true);
  assert.match(blocked.hint, /У этого товара нет артикула/);
  assert.match(downloadState(count(0, 3), picked([16])).hint, /У этих товаров/);

  const partial = downloadState(count(5, 2), { mode: "all" });
  assert.equal(partial.disabled, false);
  assert.equal(partial.label, "Скачать 5 товаров");
  assert.match(partial.hint, /Не войдут товары без артикула: 2/);

  assert.equal(categoryNote(overview.categories[0]), "без артикула 1 — не войдут");
  assert.equal(
    categoryNote({ id: 1, path: "x", products: 3, without_sku: 0, is_verified: false }),
    "На проверке",
  );
  assert.equal(exportableProducts(overview.categories[0]), 0);
});
