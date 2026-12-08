import assert from "node:assert/strict";
import test from "node:test";

import {
  followedToast,
  inSectionLine,
  leafName,
  matchedHint,
  placeButtonLabel,
  placedToast,
  placeHref,
  products,
  productsInSectionsTitle,
  progress,
  remainingLabel,
  retargetMessage,
  sectionConfirmMessage,
  sectionIds,
  sectionLabel,
  sectionsBannerText,
  shelfCounts,
  summaryByFolder,
  unmapMessage,
  unsuggestedTitle,
} from "../src/lib/category-placement-logic.ts";

/**
 * Раскладка товаров папки по полкам: счёт разделов и все подписи экрана.
 *
 * Подписи проверяются здесь, а не глазами: экран говорит о чужих товарах числами
 * («переедут 11, останутся 44»), и ошибка в склонении или в том, какое число куда
 * попало, выглядит на живой странице правдоподобно.
 */

const FLAT = [
  { id: 8, path: "Декор" },
  { id: 67, path: "Декор / Вазы и кашпо" },
  { id: 481, path: "Декор / Шкатулки" },
  { id: 69, path: "Декор / Текстиль" },
  { id: 390, path: "Декор / Текстиль / Постельное бельё" },
  { id: 1, path: "Ремонт" },
  { id: 24, path: "Ремонт / Обои" },
  { id: 572, path: "Ремонт / Обои / Рулонные обои" },
];

const TOTALS = { groups: 55, products: 56, in_section: 11, waiting: 11, manual: 44, following: 11 };

test("разделы — категории с подкатегориями, полки считаются по всему поддереву", () => {
  assert.deepEqual([...sectionIds(FLAT)].sort((a, b) => a - b), [1, 8, 24, 69]);
  const shelves = shelfCounts(FLAT);
  assert.equal(shelves.get(8), 3);
  assert.equal(shelves.get(69), 1);
  assert.equal(shelves.get(1), 1);
  assert.equal(shelves.has(67), false);
});

test("склонения", () => {
  assert.equal(products(1), "1 товар");
  assert.equal(products(2), "2 товара");
  assert.equal(products(5), "5 товаров");
  assert.equal(products(11), "11 товаров");
  assert.equal(products(21), "21 товар");
  assert.equal(sectionLabel(1), "Раздел, 1 полка");
  assert.equal(sectionLabel(3), "Раздел, 3 полки");
  assert.equal(sectionLabel(8), "Раздел, 8 полок");
});

test("кнопка и подсказка называют полку по последнему слову пути", () => {
  assert.equal(leafName("Декор / Вазы и кашпо"), "Вазы и кашпо");
  assert.equal(placeButtonLabel(14, "Декор / Вазы и кашпо"), "Разложить 14 в «Вазы и кашпо»");
  const cards = [
    { group_id: 1, name: "a", thumbnail: null, products: 1, matched: ["ваза"] },
    { group_id: 2, name: "b", thumbnail: null, products: 1, matched: ["ваза", "кашпо"] },
    { group_id: 3, name: "c", thumbnail: null, products: 1, matched: ["горшок"] },
    { group_id: 4, name: "d", thumbnail: null, products: 1, matched: ["пальма"] },
  ];
  assert.equal(matchedHint(cards), "Похоже на товары этой полки: ваза, кашпо, горшок");
  assert.equal(matchedHint([{ group_id: 5, name: "e", thumbnail: null, products: 1 }]), "");
});

test("прогресс считает разложенное как всё, что не ждёт", () => {
  assert.deepEqual(progress(TOTALS), { placed: 44, total: 55, percent: 80 });
  assert.deepEqual(progress({ ...TOTALS, groups: 0, waiting: 0 }), { placed: 0, total: 0, percent: 100 });
});

test("сводка складывает строки одной папки из разных разделов", () => {
  const map = summaryByFolder([
    { source_path_norm: "декор", category: { id: 8, path: "Декор" }, groups: 11, products: 12 },
    { source_path_norm: "декор", category: { id: 69, path: "Декор / Текстиль" }, groups: 2, products: 2 },
    { source_path_norm: "обои", category: { id: 24, path: "Ремонт / Обои" }, groups: 1, products: 1 },
  ]);
  assert.deepEqual(map.get("декор"), { groups: 13, products: 14, path: "Декор" });
  assert.equal(map.size, 2);
});

test("адрес раскладки кодирует папку", () => {
  const href = placeHref({ placementHref: "/catalog-import/mapping/place" }, "декор > наклейки");
  assert.ok(href.startsWith("/catalog-import/mapping/place?folder="));
  assert.equal(decodeURIComponent(href.split("folder=")[1]), "декор > наклейки");
});

test("вопросы называют последствия числами", () => {
  assert.equal(
    sectionConfirmMessage("Декор", 54, 43),
    "Товары появятся в разделе «Декор», но не на полках. Покупатели ищут товары на полках. Для 43 из 54 товаров есть подсказка.",
  );
  assert.ok(sectionConfirmMessage("Декор", null, null).endsWith("Мы подскажем, куда разложить каждый товар."));
  assert.equal(
    retargetMessage(11, 44),
    "Переедут за папкой: 11 товаров. Разложенные вами останутся на полках: 44 товара.",
  );
  assert.equal(unmapMessage(11, 0), "С витрины уйдут товары, которые следуют за папкой: 11 товаров.");
  assert.equal(
    unmapMessage(1, 21),
    "С витрины уйдут товары, которые следуют за папкой: 1 товар. Разложенные вами останутся на полках: 21 товар.",
  );
});

test("уведомления и строки пульта", () => {
  assert.equal(placedToast(14, "Декор / Вазы и кашпо"), "14 товаров на полке «Вазы и кашпо». Импорт их больше не сдвинет.");
  assert.equal(followedToast(2), "2 товара снова следуют за папкой.");
  assert.equal(
    sectionsBannerText(1, { folder: "Тест общая папка", section: "Строительство и материалы" }),
    "Папка «Тест общая папка» положена в раздел «Строительство и материалы» целиком, а не на полку внутри него.",
  );
  // Одна папка, но имени не дали: считаем, а не выдумываем.
  assert.equal(sectionsBannerText(1, null), "В 1 папке выбран общий раздел, а не полка внутри него.");
  assert.equal(sectionsBannerText(3, null), "В 3 папках выбран общий раздел, а не полка внутри него.");
  assert.equal(sectionsBannerText(21, null), "В 21 папке выбран общий раздел, а не полка внутри него.");
  assert.equal(productsInSectionsTitle(1), "1 товар лежит в общем разделе");
  assert.equal(productsInSectionsTitle(120), "120 товаров лежат в общих разделах");
  assert.equal(productsInSectionsTitle(5, 1), "5 товаров лежат в общем разделе");
  assert.equal(
    inSectionLine(5, "Строительство и материалы"),
    "5 товаров в разделе «Строительство и материалы», а не на полке. Покупатели их не найдут.",
  );
  assert.equal(
    inSectionLine(1, "Декор / Текстиль"),
    "1 товар в разделе «Текстиль», а не на полке. Покупатели их не найдут.",
  );
  assert.equal(remainingLabel(5), "Осталось разложить: 5 товаров");
  assert.equal(remainingLabel(1), "Осталось разложить: 1 товар");
  assert.equal(unsuggestedTitle(4), "Выберите полку сами: 4 товара");
});

test("в подписях нет тире", () => {
  const strings = [
    sectionConfirmMessage("Декор", 54, 43),
    sectionConfirmMessage("Декор", null, null),
    retargetMessage(11, 44),
    unmapMessage(11, 44),
    placedToast(14, "Декор / Вазы"),
    followedToast(2),
    sectionsBannerText(3, null),
    sectionsBannerText(1, { folder: "Тест", section: "Декор" }),
    productsInSectionsTitle(5),
    inSectionLine(5, "Декор"),
    remainingLabel(5),
    unsuggestedTitle(4),
    placeButtonLabel(3, "Декор / Вазы"),
    sectionLabel(3),
  ];
  for (const text of strings) assert.ok(!text.includes("—"), text);
});
