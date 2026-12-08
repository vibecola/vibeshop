import assert from "node:assert/strict";
import test from "node:test";

import { findNameHolders, hiddenProducts } from "../src/lib/admin-categories-logic.ts";
import {
  donutSlices,
  gapRows,
  qualityReason,
  qualityTone,
} from "../src/lib/admin-catalog-overview-logic.ts";

/**
 * Кто уже держит имя категории.
 *
 * Имя категории уникально на весь каталог, и с миграции 167 — без учёта
 * регистра (`uq_categories_name_lower`). До неё «Клей» и «клей» были для базы
 * разными, и этим обходили отказ: так в каталоге появились «клей», «наклейки»
 * и «лепной декор» со строчной буквы. Держателем при этом может быть строка,
 * которой в дереве не видно: ожидающее предложение чужой компании.
 *
 * Проверка предупреждает до отправки и повторяет правило сервера, а не спорит
 * с ним: разойдясь, форма обещала бы одно, а сервер делал другое.
 */

const CATEGORIES = [
  { id: 8, name: "Декор", parent_id: null },
  { id: 567, name: "лепной декор", parent_id: 8 },
  { id: 261, name: "Трековые светильники", parent_id: 7 },
];

const SUGGESTIONS = [
  {
    id: 421,
    name: "Лепной декор",
    company_name: "Эстетика Пространства",
    created_at: "2026-06-29T13:07:51Z",
  },
  {
    id: 425,
    name: "Постеры",
    company_name: "Эстетика Пространства",
    created_at: "2026-06-29T13:07:51Z",
  },
  { id: 403, name: "Калитка", company_name: null, created_at: null },
];

test("видимая категория с таким же именем находится", () => {
  const found = findNameHolders("Трековые светильники", CATEGORIES, SUGGESTIONS);

  assert.deepEqual(found, [{ kind: "category", id: 261, name: "Трековые светильники" }]);
});

test("ожидающее предложение находится вместе с компанией", () => {
  const found = findNameHolders("Постеры", CATEGORIES, SUGGESTIONS);

  assert.deepEqual(found, [
    {
      kind: "suggestion",
      id: 425,
      name: "Постеры",
      company: "Эстетика Пространства",
      createdAt: "2026-06-29T13:07:51Z",
    },
  ]);
});

test("разный регистр это то же имя", () => {
  const found = findNameHolders("КАЛИТКА", CATEGORIES, SUGGESTIONS);

  assert.equal(found.length, 1);
  assert.equal(found[0].id, 403);
  assert.equal(found[0].company, null);
});

test("пробелы по краям не делают имя новым", () => {
  const found = findNameHolders("  Постеры  ", CATEGORIES, SUGGESTIONS);

  assert.equal(found.length, 1);
  assert.equal(found[0].id, 425);
});

test("держателей может быть двое: категория и предложение в разных регистрах", () => {
  const found = findNameHolders("Лепной декор", CATEGORIES, SUGGESTIONS);

  assert.deepEqual(
    found.map((h) => [h.kind, h.id]),
    [
      ["category", 567],
      ["suggestion", 421],
    ],
  );
});

test("категория не считает держателем саму себя", () => {
  const found = findNameHolders("лепной декор", CATEGORIES, SUGGESTIONS, [567]);

  assert.deepEqual(
    found.map((h) => h.id),
    [421],
  );
});

test("пустое имя не даёт держателей", () => {
  assert.deepEqual(findNameHolders("   ", CATEGORIES, SUGGESTIONS), []);
});

test("незанятое имя не даёт держателей", () => {
  assert.deepEqual(findNameHolders("Бра настенные", CATEGORIES, SUGGESTIONS), []);
});

/**
 * Товары, которых нет на витрине, но которые держат категорию.
 *
 * Дерево показывало одно число — опубликованные товары. Удаление держит другой
 * набор: все живые, включая снятые с публикации. Отсюда «0 тов.» на экране при
 * отказе сервера «в ней есть товары». Разницу и показывает это число.
 */

test("скрытые товары это разница между живыми и витриной", () => {
  assert.equal(hiddenProducts(1, 3), 2);
});

test("витрина больше живых не даёт отрицательного числа", () => {
  // Дерево и счётчик живых приезжают одним ответом, но после сохранения экран
  // чинит узел на месте и может подержать в руках устаревшую пару чисел.
  assert.equal(hiddenProducts(5, 2), 0);
});

test("недостающее число считается нулём, а не NaN", () => {
  // Ответ на POST и PATCH короче узла дерева: счётчиков в нём нет вовсе.
  assert.equal(hiddenProducts(2, undefined), 0);
  assert.equal(hiddenProducts(undefined, 2), 2);
});

test("равные числа означают, что скрытых нет", () => {
  assert.equal(hiddenProducts(4, 4), 0);
});

/**
 * Обзор каталога: кольцо долей компаний, пробелы карточек и тон балла.
 *
 * Кольцо читается как «кто сколько занял», и это правда только если секторов
 * немного, а доли считаются от одного числа: от всех товаров ветки. Остаток
 * складывается в «Остальные», а не красится шестым, седьмым и восьмым цветом.
 */

const company = (id, products) => ({ company_id: id, name: `Компания ${id}`, products });

test("пять компаний и меньше рисуются каждая своим сектором", () => {
  const slices = donutSlices([company(1, 6), company(2, 3), company(3, 1)], 10);
  assert.deepEqual(
    slices.map((s) => [s.key, s.value, s.share, s.slot]),
    [["1", 6, 0.6, 0], ["2", 3, 0.3, 1], ["3", 1, 0.1, 2]],
  );
});

test("шестая компания и дальше складываются в «Остальные»", () => {
  const companies = [9, 8, 7, 6, 5, 4, 3].map((n, i) => company(i + 1, n));
  const slices = donutSlices(companies, 42);
  assert.equal(slices.length, 6);
  const rest = slices[5];
  assert.equal(rest.key, "rest");
  assert.equal(rest.slot, null);
  assert.equal(rest.value, 7);
  assert.equal(rest.label, "Остальные компании");
  // Доли всех секторов от одного числа и в сумме дают целое.
  const sum = slices.reduce((acc, s) => acc + s.share, 0);
  assert.ok(Math.abs(sum - 1) < 1e-9);
});

test("пустая ветка даёт пустое кольцо, а не деление на ноль", () => {
  assert.deepEqual(donutSlices([], 0), []);
});

test("пробелы сортируются по числу, доля от оценённых", () => {
  const rows = gapRows(
    { no_description: 3, few_images: 8, no_attributes: 0, no_brand: 5, no_price: 1 },
    10,
  );
  assert.deepEqual(rows.map((r) => r.key), [
    "few_images", "no_brand", "no_description", "no_price", "no_attributes",
  ]);
  assert.equal(rows[0].share, 0.8);
  assert.equal(rows[0].label, "Одно фото или ни одного");
});

test("без оценённых товаров доля пробела неизвестна, а не ноль", () => {
  const rows = gapRows(
    { no_description: 0, few_images: 0, no_attributes: 0, no_brand: 0, no_price: 0 },
    0,
  );
  assert.ok(rows.every((r) => r.share === null));
});

test("тон балла: до 40 слабо, до 70 средне, от 70 хорошо", () => {
  assert.equal(qualityTone(0), "weak");
  assert.equal(qualityTone(39.99), "weak");
  assert.equal(qualityTone(40), "fair");
  assert.equal(qualityTone(69.9), "fair");
  assert.equal(qualityTone(70), "good");
  assert.equal(qualityTone(100), "good");
});

test("нет балла — нет тона", () => {
  assert.equal(qualityTone(null), null);
});

/**
 * Причины очков. Балл объясняет формулу на живых товарах, поэтому строка
 * обязана назвать факт, из которого очки вышли, а не повторить подсказку.
 */
const FACTS = {
  image_count: 0,
  attribute_count: 0,
  has_brand: false,
  has_price: false,
  text_source: "description",
  description_len: 0,
  about_len: 0,
  equipment_len: 0,
  warranty_len: 0,
  extra_info_len: 0,
};

test("причина фото и характеристик называет число", () => {
  assert.equal(qualityReason("images", { ...FACTS, image_count: 1 }), "Фото в карточке: 1.");
  assert.equal(qualityReason("images", FACTS), "Фото нет.");
  assert.equal(qualityReason("attributes", { ...FACTS, attribute_count: 4 }), "Характеристик в карточке: 4.");
});

test("короткий блок назван незасчитанным, а не пустым", () => {
  assert.match(qualityReason("warranty", { ...FACTS, warranty_len: 12 }), /не засчитан/);
  assert.equal(qualityReason("warranty", FACTS), "Блок пуст.");
  assert.equal(qualityReason("equipment", { ...FACTS, equipment_len: 80 }), "Длина 80 зн.");
});

test("описание, скрытое блоками, названо вместе с блоками, которые его скрыли", () => {
  const reason = qualityReason("description", {
    ...FACTS,
    text_source: "blocks",
    description_len: 600,
    equipment_len: 80,
  });
  assert.match(reason, /Засчитан «О товаре»: пусто/);
  assert.match(reason, /не видит: заполнены «Комплектация»/);
});

test("без блоков засчитано старое описание", () => {
  assert.equal(
    qualityReason("description", { ...FACTS, description_len: 520 }),
    "Засчитано описание: 520 зн.",
  );
});
