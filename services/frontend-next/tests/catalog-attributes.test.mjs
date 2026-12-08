import assert from "node:assert/strict";
import test from "node:test";

import {
  attributeCount,
  categoriesByAttribute,
  indexById,
  inheritedFor,
  matchesQuery,
  normalizeHex,
  readyColorValues,
  SEEN_LIMIT,
  suggest,
  treeView,
} from "../src/lib/catalog-attributes-logic.ts";

/**
 * Экран характеристик категорий: поиск, подбор и наследование.
 *
 * Логика живёт в модуле без рантайм-импортов, поэтому Node 24 берёт `.ts`
 * напрямую, без сборки. Данные ниже повторяют то, что лежит в базе: «Цвет» и
 * «Цвет изделия» — одно и то же, заведённое двумя поставщиками.
 */

function attr(id, name, kind, productCount = 0) {
  return { id, name, value_type: kind, kind, unit: null, product_count: productCount };
}

function node(id, name, parentId, attributes = []) {
  return {
    id,
    name,
    parent_id: parentId,
    depth: 1,
    is_leaf: false,
    is_verified: true,
    product_count: 0,
    attributes: attributes.map((a, i) => ({
      attribute_id: a.id,
      name: a.name,
      value_type: a.kind,
      kind: a.kind,
      unit: null,
      filter_type: "checkbox",
      is_required: true,
      sort_order: i,
      values_total: 0,
      values_canonical: 0,
      filled_count: 0,
    })),
  };
}

const COLOR = attr(1, "Цвет", "color", 3166);
const COLOR_ITEM = attr(2, "Цвет изделия", "color", 3020);
const TEMP = attr(3, "Цветовая температура, К", "color", 1752);
const WIDTH = attr(4, "Ширина", "number", 900);
const DICTIONARY = [COLOR, COLOR_ITEM, TEMP, WIDTH];

const FURNITURE = node(10, "Мебель", null, [COLOR]);
const LIVING = node(11, "Мебель для гостиной", 10);
const SOFAS = node(12, "Диваны и кресла", 11, [WIDTH]);
const LIGHT = node(20, "Освещение", null);
const NODES = [FURNITURE, LIVING, SOFAS, LIGHT];
const INDEX = indexById(NODES);

test("запрос ищет по началу слов, а не по подстроке целиком", () => {
  assert.equal(matchesQuery("Цвет", "цвет товара"), true);
  assert.equal(matchesQuery("Ширина", "цвет товара"), false);
  assert.equal(matchesQuery("Жёсткость", "жесткость"), true);
});

test("короткий запрос ищет по вхождению", () => {
  assert.equal(matchesQuery("Цвет изделия", "цв"), true);
  assert.equal(matchesQuery("Ширина", "цв"), false);
  assert.equal(matchesQuery("Цвет", "  "), false);
});

test("уже используемое идёт первым, найденное в товарах — вторым", () => {
  const found = suggest("цвет товара", DICTIONARY, categoriesByAttribute(NODES), new Set());
  assert.deepEqual(found.used.map((s) => [s.attribute.id, s.categories]), [[1, 1]]);
  assert.deepEqual(found.seen.map((a) => a.id), [2, 3]);
  assert.equal(found.canCreate, true);
});

test("стоящее в наборе категории не предлагается", () => {
  const found = suggest("цвет", DICTIONARY, categoriesByAttribute(NODES), new Set([1]));
  assert.deepEqual(found.used, []);
  assert.equal(found.seen.some((a) => a.id === 1), false);
});

test("создать нельзя, если такое имя уже есть в любом регистре", () => {
  const usage = categoriesByAttribute(NODES);
  assert.equal(suggest("цвет", DICTIONARY, usage, new Set()).canCreate, false);
  assert.equal(suggest("  ЦВЕТ ", DICTIONARY, usage, new Set()).canCreate, false);
});

test("точное совпадение не теряется за пределом списка", () => {
  const many = Array.from({ length: 12 }, (_, i) => attr(100 + i, `Цвет ${i}`, "color", 1000 - i));
  const exact = attr(99, "Цвет", "color", 0);
  const found = suggest("цвет", [...many, exact], new Map(), new Set());
  assert.equal(found.seen.length, SEEN_LIMIT);
  assert.equal(found.seen[0].id, 99);
});

test("категория получает то, что задано у групп выше", () => {
  const inherited = inheritedFor(SOFAS, INDEX);
  assert.deepEqual(inherited.map((i) => [i.attribute.attribute_id, i.fromId]), [[1, 10]]);
  assert.equal(attributeCount(SOFAS, INDEX), 2);
});

test("ближняя группа побеждает дальнюю", () => {
  const living = node(11, "Мебель для гостиной", 10, [COLOR]);
  const nodes = [FURNITURE, living, SOFAS];
  const inherited = inheritedFor(SOFAS, indexById(nodes));
  assert.deepEqual(inherited.map((i) => i.fromId), [11]);
});

test("поиск по дереву показывает путь до найденного и раскрывает его", () => {
  const view = treeView(NODES, INDEX, "диван", new Set());
  assert.deepEqual([...view.visible].sort(), [10, 11, 12]);
  assert.deepEqual([...view.open].sort(), [10, 11]);
});

test("без поиска видно всё, раскрытость решает человек", () => {
  const view = treeView(NODES, INDEX, "", new Set([10]));
  assert.equal(view.visible, null);
  assert.deepEqual([...view.open], [10]);
});

test("hex приводится к одному виду, мусор отбрасывается", () => {
  assert.equal(normalizeHex("#abc123"), "#ABC123");
  assert.equal(normalizeHex("abc123"), "#ABC123");
  assert.equal(normalizeHex("  #ABC123  "), "#ABC123");
  assert.equal(normalizeHex("#12345"), null);
  assert.equal(normalizeHex("zzzzzz"), null);
  assert.equal(normalizeHex(""), null);
});

test("на сервер уходят только дописанные значения цвета", () => {
  // Сервер отвечает 400 на цветовое значение без базового цвета, а hex
  // проверяет по #RRGGBB. Недописанная строка не должна доехать до запроса.
  const rows = [
    { key: "a", name: " Венге ", hex: "#3b2f2f", baseColorId: 13 },
    { key: "b", name: "", hex: "#FFFFFF", baseColorId: 1 },
    { key: "c", name: "Дуб", hex: "#12345", baseColorId: 12 },
    { key: "d", name: "Орех", hex: "#8B5A2B", baseColorId: null },
  ];

  assert.deepEqual(readyColorValues(rows), [
    { display_value: "Венге", color_hex: "#3B2F2F", base_color_id: 13 },
  ]);
});

test("одно имя значения не уходит дважды", () => {
  const rows = [
    { key: "a", name: "Венге", hex: "#3B2F2F", baseColorId: 13 },
    { key: "b", name: "венге", hex: "#000000", baseColorId: 2 },
  ];

  assert.deepEqual(
    readyColorValues(rows).map((value) => value.color_hex),
    ["#3B2F2F"],
  );
});

// ── словарь значений ────────────────────────────────────────────────────────

import { dictionaryView, valueKey, valueParts } from "../src/lib/catalog-attributes-logic.ts";

function val(id, display, productCount, canonical = false, hex = null) {
  return { id, display_value: display, color_hex: hex, numeric_value: null, is_canonical: canonical, product_count: productCount };
}

test("ключ значения: регистр, пробелы и ё не различаются — как mydb.attr_value_key", () => {
  assert.equal(valueKey("  ЧЁРНЫЙ   матовый "), "черный матовый");
  assert.equal(valueKey("Черный"), valueKey("чёрный"));
});

test("«;» режет всегда, «/» — только у цвета", () => {
  assert.deepEqual(valueParts("Хром; белый", "enum"), ["Хром", "белый"]);
  assert.deepEqual(valueParts("Столовая/кухня", "enum"), ["Столовая/кухня"]);
  assert.deepEqual(valueParts("Светло-серый/серый", "color"), ["Светло-серый", "серый"]);
});

test("словарь делит на канон и неразобранное и подсказывает, во что сойдётся", () => {
  const view = dictionaryView(
    [
      val(1, "Хром", 46, true, "#D6DBDF"),
      val(2, "Белый", 1176, true, "#FFFFFF"),
      val(3, "Хром;белый", 31),
      val(4, "хром", 5),
      val(5, "Краастный", 2),
      val(6, "Хром;краастный", 1),
      val(7, "Пустое", 0),
    ],
    "color",
    "",
  );

  assert.deepEqual(view.canon.map((v) => v.display_value), ["Хром", "Белый"]);
  // Ноль товаров — отдельной строкой, не в очереди: разбирать там нечего.
  assert.equal(view.idle, 1);
  assert.deepEqual(view.pending.map((p) => p.value.display_value), ["Хром;белый", "хром", "Краастный", "Хром;краастный"]);

  const byId = new Map(view.pending.map((p) => [p.value.id, p.hint]));
  assert.deepEqual(byId.get(3), {
    kind: "parts",
    parts: [{ text: "Хром", canon: "Хром", canonId: 1 }, { text: "белый", canon: "Белый", canonId: 2 }],
  });
  assert.deepEqual(byId.get(4), { kind: "same", canon: "Хром", canonId: 1 });
  assert.deepEqual(byId.get(5), { kind: "none" });
  // Набор, где часть не нашлась, — тоже набор: видно, чего не хватает.
  assert.deepEqual(byId.get(6), {
    kind: "parts",
    parts: [{ text: "Хром", canon: "Хром", canonId: 1 }, { text: "краастный", canon: null, canonId: null }],
  });
  assert.equal(view.pendingProducts, 31 + 5 + 2 + 1);
});

test("поиск по словарю — по ключу, мимо регистра и ё", () => {
  const view = dictionaryView([val(1, "Чёрный", 3, true), val(2, "Белый", 1, true), val(3, "черный;белый", 2)], "color", "ЧЕР");
  assert.deepEqual(view.canon.map((v) => v.id), [1]);
  assert.deepEqual(view.pending.map((p) => p.value.id), [3]);
});

test("словарь показывает решения: что сведено в канон, что не значение, где нейронка не уверена", () => {
  const mappings = [
    { id: 7, raw_key: "краасный", action: "map", canonical_value_ids: [1], decided_by: "ai", product_count: 3, created_at: "" },
    { id: 8, raw_key: "рубиновый бархат", action: "map", canonical_value_ids: [1, 2], decided_by: "human", product_count: 1, created_at: "" },
    { id: 9, raw_key: "любой", action: "not_value", canonical_value_ids: [], decided_by: "human", product_count: 5, created_at: "" },
    { id: 10, raw_key: "3-4", action: "skip", canonical_value_ids: [], decided_by: "ai", product_count: 0, created_at: "" },
  ];
  const view = dictionaryView(
    [val(1, "Красный", 10, true), val(2, "Бордовый", 4, true), val(3, "3-4", 2), val(4, "лофт", 1)],
    "color",
    "",
    mappings,
  );

  assert.deepEqual(view.canon.find((c) => c.id === 1).aliases, [
    { raw_key: "краасный", product_count: 3, decided_by: "ai", also: [] },
    { raw_key: "рубиновый бархат", product_count: 1, decided_by: "human", also: ["Бордовый"] },
  ]);
  assert.deepEqual(view.canon.find((c) => c.id === 2).aliases, [
    { raw_key: "рубиновый бархат", product_count: 1, decided_by: "human", also: ["Красный"] },
  ]);
  assert.deepEqual(view.notValues, [{ raw_key: "любой", product_count: 5, decided_by: "human", also: [] }]);
  assert.deepEqual(
    view.pending.map((p) => [p.value.display_value, p.skipped]),
    [["3-4", true], ["лофт", false]],
  );
});

test("без решений словарь работает как раньше", () => {
  const view = dictionaryView([val(1, "Красный", 10, true)], "color", "");
  assert.deepEqual(view.canon[0].aliases, []);
  assert.deepEqual(view.notValues, []);
});

import { notValueConfirm } from "../src/lib/catalog-attributes-logic.ts";

test("подтверждение «не значение» говорит, сколько товаров потеряют значение и что это не отменить с экрана", () => {
  const c = notValueConfirm("Любой", 65);
  assert.equal(c.title, "«Любой» — не значение?");
  assert.match(c.message, /у 65 товаров/);
  assert.match(c.message, /импорт больше не запишет/);
  assert.match(c.message, /Отменить это на экране нельзя/);
  assert.equal(c.confirmLabel, "Убрать у товаров");
  assert.equal(c.danger, true);
});

test("число товаров склоняется", () => {
  assert.match(notValueConfirm("x", 1).message, /у 1 товара /);
  assert.match(notValueConfirm("x", 3).message, /у 3 товаров/);
  assert.match(notValueConfirm("x", 21).message, /у 21 товара /);
});

// ── новый вид экрана: готовность, сводка, подсказка «похоже на» ─────────────

import { categorySummary, filledIn, readiness } from "../src/lib/catalog-attributes-logic.ts";

function withFill(n, productCount, filled, attrs = {}) {
  return {
    ...n,
    is_leaf: true,
    product_count: productCount,
    filled,
    attributes: n.attributes.map((a) => ({ ...a, ...(attrs[a.attribute_id] ?? {}) })),
  };
}

test("заполненность унаследованной строки берётся по товарам листа", () => {
  // «Цвет» задан у «Мебели», а у «Диванов» свой набор — только «Ширина».
  const sofas = withFill(SOFAS, 377, { 1: 300, 4: 0 });
  const index = indexById([FURNITURE, LIVING, sofas, LIGHT]);
  assert.equal(filledIn(sofas, 1), 300);
  assert.equal(filledIn(sofas, 4), 0);
  assert.deepEqual(readiness(sofas, index), { total: 2, filled: 1 });
});

test("без поля filled у сервера унаследованное неизвестно, своё — из filled_count", () => {
  const sofas = { ...SOFAS, attributes: SOFAS.attributes.map((a) => ({ ...a, filled_count: 12 })) };
  assert.equal(filledIn(sofas, 4), 12);
  assert.equal(filledIn(sofas, 1), null);
});

test("категория без набора — готовность неизвестна, а не ноль", () => {
  assert.equal(readiness(LIGHT, INDEX), null);
});

test("сводка: пустые и списки без канона; число канона не требует", () => {
  const sofas = withFill(SOFAS, 377, { 1: 0, 4: 0 }, { 4: { kind: "number" } });
  const index = indexById([FURNITURE, LIVING, sofas, LIGHT]);
  assert.deepEqual(categorySummary(sofas, index), { total: 2, filled: 0, empty: 2, withoutCanon: 1 });
});

test("подсказка «похоже на»: основа канона в написании, из нескольких — длиннее", () => {
  const view = dictionaryView(
    [
      val(1, "Графитовый", 5, true),
      val(2, "Светлый", 1, true),
      val(3, "Светлое дерево", 1, true),
      val(4, "Дуб графит", 2),
      val(5, "Светлое дерево дуб", 1),
      val(6, "Ясень тирамису", 2),
      val(7, "Хром", 1, true),
      val(8, "Хромированный", 1),
    ],
    "color",
    "",
  );
  const hint = new Map(view.pending.map((p) => [p.value.id, p.hint]));
  assert.deepEqual(hint.get(4), { kind: "similar", canon: "Графитовый", canonId: 1 });
  assert.deepEqual(hint.get(5), { kind: "similar", canon: "Светлое дерево", canonId: 3 });
  assert.deepEqual(hint.get(6), { kind: "none" });
  // «Хром» — четыре буквы: основа есть, и она находится
  assert.deepEqual(hint.get(8), { kind: "similar", canon: "Хром", canonId: 7 });
});

test("канон находится по сведённому в него написанию", () => {
  const mappings = [
    { id: 1, raw_key: "шампань", action: "map", canonical_value_ids: [1], decided_by: "human", product_count: 2, created_at: "" },
  ];
  const view = dictionaryView([val(1, "Золотой", 69, true), val(2, "Белый", 5, true)], "color", "шамп", mappings);
  assert.deepEqual(view.canon.map((c) => c.display_value), ["Золотой"]);
});

test("фильтр «Без набора» оставляет пустые категории с товарами и путь до них", () => {
  const lamps = { ...node(21, "Лампочки", 20), is_leaf: true, product_count: 182, depth: 2 };
  const idle = { ...node(22, "Пустая", 20), is_leaf: true, product_count: 0, depth: 2 };
  const sofas = { ...SOFAS, is_leaf: true, product_count: 377 };
  const nodes = [FURNITURE, LIVING, sofas, LIGHT, lamps, idle];
  const view = treeView(nodes, indexById(nodes), "", new Set(), true);
  assert.deepEqual([...view.visible].sort((a, b) => a - b), [20, 21]);
  assert.deepEqual([...view.open], [20]);
});
