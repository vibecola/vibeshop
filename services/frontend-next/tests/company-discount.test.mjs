import assert from "node:assert/strict";
import test from "node:test";

import {
  addDays,
  buildDiscountBody,
  categoryProducts,
  categoryTree,
  coveredBy,
  coverageLine,
  coveringCategory,
  flattenTree,
  formOf,
  moscowDay,
  orphanCategories,
  percentFieldView,
  percentOff,
  priceOffer,
  productNote,
  sameDiscountForm,
  termLabel,
  toggleCategory,
  untilLabel,
  validateDiscountForm,
} from "../src/lib/company-discount-logic.ts";

/**
 * Промокод БЛАГО (скидка компании): что форма не отпустит на сервер, какое тело
 * уйдёт в `PUT`, что написать у товара и в итоге, как читать дерево разделов,
 * какую цену зачёркивать на витрине и как назвать срок.
 *
 * Логика живёт в модуле без рантайм-импортов, поэтому Node берёт `.ts`
 * напрямую. Момент окончания в данных — полночь по Москве следующего дня:
 * скидка «по 20 октября» кончается 21-го в 00:00 МСК, то есть 20-го в 21:00 UTC.
 */

const ENDS_ISO = "2026-10-20T21:00:00Z";
const ENDS_UNIX = Date.parse(ENDS_ISO) / 1000;
const TODAY = "2026-10-10";

const FORM = {
  percent: "10",
  mode: "all",
  dated: false,
  endsOn: "",
  excludeOnSale: true,
  categoryIds: [],
  products: [],
};

/** Правило числа как в lib/format.ts, без разрядки: здесь проверяется не оно. */
function plural(count, one, few, many) {
  const mod100 = count % 100;
  const mod10 = count % 10;
  const word =
    mod100 >= 11 && mod100 <= 14 ? many : mod10 === 1 ? one : mod10 >= 2 && mod10 <= 4 ? few : many;
  return `${count} ${word}`;
}

test("срок называется последним днём действия, а не днём окончания", () => {
  assert.equal(untilLabel(ENDS_ISO, "long"), "до 20 октября");
  assert.equal(untilLabel(ENDS_ISO, "short"), "до 20 окт");
});

test("Typesense отдаёт срок секундами, API строкой: подпись одна", () => {
  assert.equal(untilLabel(ENDS_UNIX, "long"), untilLabel(ENDS_ISO, "long"));
});

test("без срока и с мусором подписи нет", () => {
  assert.equal(untilLabel(null, "long"), null);
  assert.equal(untilLabel(undefined, "short"), null);
  assert.equal(untilLabel("не дата", "long"), null);
});

test("своя акция товара: зачёркнута старая цена", () => {
  assert.deepEqual(priceOffer({ price: 8000, oldPrice: 10000 }), { struck: 10000, percent: 20 });
});

test("has_discount=false гасит старую цену", () => {
  assert.equal(priceOffer({ price: 8000, oldPrice: 10000, hasOwnSale: false }).struck, null);
});

test("без своей акции зачёркивать нечего: промокод БЛАГО у цены не рисуется", () => {
  // Скидку компании покупатель видит только в корзине приложения. Старый
  // сервер ещё присылает company_discount_* null-ами, рядом с ценой они ничего
  // не значат, и priceOffer их не принимает вовсе.
  assert.deepEqual(priceOffer({ price: 5000, oldPrice: null }), { struck: null, percent: null });
});

test("процент меньше одного не показывается", () => {
  assert.equal(percentOff(9999, 10000), null);
  assert.equal(percentOff(4500, 5000), 10);
  assert.equal(percentOff(null, 5000), null);
});

test("сегодня считается по Москве, а не по часам браузера", () => {
  // 9 октября 22:30 UTC — в Москве уже 10-е.
  assert.equal(moscowDay(new Date("2026-10-09T22:30:00Z")), "2026-10-10");
  assert.equal(addDays("2026-10-31", 1), "2026-11-01");
  assert.equal(addDays("2026-10-10", 365), "2027-10-10");
});

test("форма: процент от 1 до 99 целым числом", () => {
  assert.deepEqual(validateDiscountForm(FORM, TODAY), {});
  for (const percent of ["", "0", "100", "1.5", "abc", "-5"]) {
    assert.equal(
      validateDiscountForm({ ...FORM, percent }, TODAY).percent,
      "Скидка должна быть целым числом от 1 до 99.",
      percent,
    );
  }
});

test("форма: день не раньше сегодня и не дальше года, и только при «До даты»", () => {
  const dated = { ...FORM, dated: true };
  assert.deepEqual(validateDiscountForm({ ...dated, endsOn: TODAY }, TODAY), {});
  assert.ok(validateDiscountForm({ ...dated, endsOn: "" }, TODAY).endsOn);
  assert.ok(validateDiscountForm({ ...dated, endsOn: "2026-10-09" }, TODAY).endsOn);
  assert.ok(validateDiscountForm({ ...dated, endsOn: "2027-10-11" }, TODAY).endsOn);
  assert.deepEqual(validateDiscountForm({ ...dated, endsOn: "2027-10-10" }, TODAY), {});
  // «Бессрочно»: прошедший день в поле не в счёт, он и не уедет.
  assert.deepEqual(validateDiscountForm({ ...FORM, endsOn: "2026-10-09" }, TODAY), {});
});

test("три карточки ложатся на два охвата сервера и флажок", () => {
  const body = (mode, extra = {}) => buildDiscountBody({ ...FORM, mode, ...extra }, TODAY).body;
  assert.deepEqual(body("all"), { percent: 10, scope: "all", ends_on: null, exclude_on_sale: false });
  assert.deepEqual(body("regular"), { percent: 10, scope: "all", ends_on: null, exclude_on_sale: true });
  assert.deepEqual(body("selected", { categoryIds: [3], excludeOnSale: false }), {
    percent: 10,
    scope: "selected",
    ends_on: null,
    exclude_on_sale: false,
    category_ids: [3],
    product_ids: [],
  });
});

test("при чтении «все с флажком» — вторая карточка, «без своей акции»", () => {
  const server = { percent: 15, scope: "all", exclude_on_sale: true, ends_on: null };
  assert.equal(formOf(server).mode, "regular");
  assert.equal(formOf({ ...server, exclude_on_sale: false }).mode, "all");
  const selected = formOf({
    ...server,
    scope: "selected",
    exclude_on_sale: false,
    ends_on: "2026-12-31",
    categories: [{ id: 3, name: "Стулья" }],
    products: [],
  });
  assert.deepEqual(
    [selected.mode, selected.excludeOnSale, selected.dated, selected.endsOn, selected.categoryIds],
    ["selected", false, true, "2026-12-31", [3]],
  );
});

test("тело PUT вне «Выбранных» не несёт списков, без «До даты» — дня", () => {
  const result = buildDiscountBody(
    {
      ...FORM,
      endsOn: "2026-10-20",
      // Человек отметил раздел, а потом вернулся к «Все товары».
      categoryIds: [5],
      products: [{ id: 7, name: "Стул", on_sale: false }],
    },
    TODAY,
  );
  assert.deepEqual(result, {
    ok: true,
    body: { percent: 10, scope: "all", ends_on: null, exclude_on_sale: false },
  });
  assert.equal(
    buildDiscountBody({ ...FORM, dated: true, endsOn: "2026-10-20" }, TODAY).body.ends_on,
    "2026-10-20",
  );
});

test("выбранное без единого раздела и товара не уходит на сервер", () => {
  const result = buildDiscountBody({ ...FORM, mode: "selected" }, TODAY);
  assert.equal(result.ok, false);
  assert.equal(result.errors.selection, "Отметьте хотя бы один раздел или товар.");
});

test("товар, который уже берёт отмеченный раздел, в теле не повторяется", () => {
  const result = buildDiscountBody(
    {
      ...FORM,
      mode: "selected",
      categoryIds: [2],
      products: [
        { id: 7, name: "Стул", on_sale: false, category_ids: [1, 2] },
        { id: 8, name: "Лампа", on_sale: true, category_ids: [4] },
        // С сервера разделы не приходят: такой товар считается отдельным.
        { id: 9, name: "Диван", on_sale: false },
      ],
    },
    TODAY,
  );
  assert.deepEqual(result.body.product_ids, [8, 9]);
  assert.equal(coveredBy({ category_ids: [1, 2] }, [2], true), 2);
  assert.equal(coveredBy({}, [2], true), null);
});

test("отметка поштучно главнее флажка: акционный товар в разделе остаётся в теле", () => {
  // Сервер: выбран поштучно ИЛИ (в разделе И НЕ (флажок И своя акция)).
  const sale = { id: 7, name: "dfdsdad", on_sale: true, category_ids: [1, 2] };
  const form = { ...FORM, mode: "selected", categoryIds: [2], products: [sale] };
  assert.deepEqual(buildDiscountBody(form, TODAY).body.product_ids, [7]);
  // Без флажка раздел берёт его сам, и повторять его незачем.
  assert.deepEqual(
    buildDiscountBody({ ...form, excludeOnSale: false }, TODAY).body.product_ids,
    [],
  );
  assert.equal(coveredBy(sale, [2], true), null);
  assert.equal(coveredBy(sale, [2], false), 2);
});

test("ошибка процента не теряется за ошибкой выбора", () => {
  const result = buildDiscountBody({ ...FORM, percent: "0", mode: "selected" }, TODAY);
  assert.equal(result.ok, false);
  assert.ok(result.errors.percent);
  assert.ok(result.errors.selection);
});

test("пометки у товара в списке выбора", () => {
  const base = { onSale: false, picked: false, sectionName: null, excludeOnSale: true };
  assert.equal(productNote(base), null);
  assert.deepEqual(productNote({ ...base, onSale: true }), { text: "Своя акция", warn: false });
  assert.deepEqual(productNote({ ...base, onSale: true, picked: true }), {
    text: "Своя акция. Скидка БЛАГО добавится к ней",
    warn: true,
  });
  assert.deepEqual(productNote({ ...base, sectionName: "Диваны" }), {
    text: "Уже входит: раздел «Диваны»",
    warn: false,
  });
  assert.deepEqual(productNote({ ...base, onSale: true, sectionName: "Диваны" }), {
    text: "Своя акция: из раздела под промокод не попадёт. Отметьте, чтобы дать скидку",
    warn: true,
  });
  assert.deepEqual(productNote({ ...base, onSale: true, picked: true, sectionName: "Диваны" }), {
    text: "Своя акция. Скидка БЛАГО добавится к ней",
    warn: true,
  });
  assert.equal(
    productNote({ ...base, onSale: true, sectionName: "Диваны", excludeOnSale: false }).text,
    "Уже входит: раздел «Диваны»",
  );
});

test("форма не «изменена», если тот же набор пришёл в другом порядке", () => {
  const a = {
    ...FORM,
    mode: "selected",
    categoryIds: [3, 5],
    products: [{ id: 1, name: "А", on_sale: false }, { id: 2, name: "Б", on_sale: false }],
  };
  const b = { ...a, categoryIds: [5, 3], products: [...a.products].reverse() };
  assert.equal(sameDiscountForm(a, b), true);
  assert.equal(sameDiscountForm(a, { ...a, excludeOnSale: false }), false);
  assert.equal(sameDiscountForm(a, { ...a, categoryIds: [3] }), false);
  assert.equal(sameDiscountForm(a, { ...a, percent: "15" }), false);
});

test("вне «Выбранных» отмеченное и флажок не делают форму изменённой", () => {
  const saved = { ...FORM };
  const back = {
    ...saved,
    excludeOnSale: false,
    categoryIds: [3],
    products: [{ id: 1, name: "А", on_sale: false }],
  };
  assert.equal(sameDiscountForm(saved, back), true);
  assert.equal(sameDiscountForm(saved, { ...back, mode: "selected" }), false);
  assert.equal(sameDiscountForm(saved, { ...saved, mode: "regular" }), false);
});

test("день без «До даты» не делает форму изменённой", () => {
  const saved = { ...FORM };
  assert.equal(sameDiscountForm(saved, { ...saved, endsOn: "2026-12-31" }), true);
  const dated = { ...FORM, dated: true, endsOn: "2026-12-31" };
  assert.equal(sameDiscountForm(dated, { ...dated, endsOn: "2026-12-30" }), false);
  assert.equal(sameDiscountForm(saved, dated), false);
});

test("срок под купоном", () => {
  assert.equal(termLabel(true, "2026-12-31"), "До 31 декабря 2026 г. включительно");
  assert.equal(termLabel(false, "2026-12-31"), "Без срока, пока вы его не снимете");
  assert.equal(termLabel(true, ""), "Последний день не выбран");
});

test("строка охвата в купоне: оценка при правке, точное число у сохранённого", () => {
  const input = {
    mode: "selected",
    categoryCount: 1,
    categoryProducts: 214,
    separateCount: 2,
    exact: null,
  };
  assert.equal(
    coverageLine(input, plural),
    "Примерно 216 товаров · 1 раздел целиком и 2 товара отдельно",
  );
  assert.equal(
    coverageLine({ ...input, exact: 201 }, plural),
    "Действует на 201 товар · 1 раздел целиком и 2 товара отдельно",
  );
  assert.equal(
    coverageLine({ ...input, separateCount: 0, exact: 0 }, plural),
    "Пока не действует ни на один товар · 1 раздел целиком",
  );
  assert.equal(coverageLine({ ...input, mode: "all" }, plural), "Все товары компании");
  assert.equal(coverageLine({ ...input, mode: "regular" }, plural), "Товары без своей акции");
  assert.equal(coverageLine({ ...input, mode: "all", exact: 2611 }, plural), "Действует на 2611 товаров");
  assert.equal(
    coverageLine({ ...input, categoryCount: 0, separateCount: 0 }, plural),
    "Выберите разделы или товары",
  );
  assert.equal(
    coverageLine({ ...input, categoryCount: 0, categoryProducts: 0 }, plural),
    "Примерно 2 товара · 2 товара отдельно",
  );
});

const OPTIONS = [
  { id: 1, name: "Мебель", parent_id: null, products_count: 30 },
  { id: 2, name: "Стулья", parent_id: 1, products_count: 10 },
  { id: 3, name: "Офисные", parent_id: 2, products_count: 4 },
  { id: 4, name: "Свет", parent_id: null, products_count: 5 },
  // Родитель не пришёл: ветка встаёт корнем, а не пропадает.
  { id: 9, name: "Сироты", parent_id: 77, products_count: 1 },
];

test("дерево категорий собирается из плоского списка", () => {
  const tree = categoryTree(OPTIONS);
  assert.deepEqual(
    tree.map((node) => node.id),
    [1, 4, 9],
  );
  assert.equal(tree[0].children[0].id, 2);
  assert.equal(tree[0].children[0].children[0].id, 3);
});

test("выбранная категория покрывает подкатегории", () => {
  assert.equal(coveringCategory(3, [1], OPTIONS), 1);
  assert.equal(coveringCategory(3, [2], OPTIONS), 2);
  assert.equal(coveringCategory(4, [1], OPTIONS), null);
  // Сама себя категория не покрывает: её отмечают напрямую.
  assert.equal(coveringCategory(1, [1], OPTIONS), null);
});

test("отметить родителя — снять отметки с его подкатегорий", () => {
  assert.deepEqual(toggleCategory([3, 4], 1, OPTIONS), [4, 1]);
  assert.deepEqual(toggleCategory([1, 4], 1, OPTIONS), [4]);
});

test("разделы для списка отбора идут по дереву, с глубиной", () => {
  assert.deepEqual(
    flattenTree(categoryTree(OPTIONS)).map((row) => `${row.depth}:${row.id}`),
    ["0:1", "1:2", "2:3", "0:4", "0:9"],
  );
});

test("товары отмеченных разделов складываются", () => {
  assert.equal(categoryProducts([1, 4], OPTIONS, false), 35);
  assert.equal(categoryProducts([77], OPTIONS, false), 0);
});

test("под флажком акционные разделом не считаются", () => {
  const options = [
    { id: 5, name: "Ремонт", parent_id: null, products_count: 1, on_sale_count: 1 },
    { id: 6, name: "Свет", parent_id: null, products_count: 10, on_sale_count: 3 },
    // Старый сервер поля не присылает: вычитать нечего.
    { id: 7, name: "Пол", parent_id: null, products_count: 4 },
  ];
  assert.equal(categoryProducts([5], options, true), 0);
  assert.equal(categoryProducts([5, 6, 7], options, true), 11);
  assert.equal(categoryProducts([5, 6, 7], options, false), 15);
});

test("поле «или своя»: набор не превращается в сегмент на полпути", () => {
  // «5» по дороге к «50»: поле в работе, текст остаётся, сегмент не горит.
  assert.deepEqual(percentFieldView("5", "5"), { fieldValue: "5", activePreset: null });
  assert.deepEqual(percentFieldView("50", "50"), { fieldValue: "50", activePreset: null });
  // Поле не в работе: совпадение с готовым размером — сегмент, поле пустое.
  assert.deepEqual(percentFieldView("15", null), { fieldValue: "", activePreset: "15" });
  assert.deepEqual(percentFieldView("37", null), { fieldValue: "37", activePreset: null });
});

test("отмеченные разделы, которых нет в дереве, перечисляются отдельно", () => {
  assert.deepEqual(orphanCategories([1, 55, 66], OPTIONS, [{ id: 55, name: "Шторы" }]), [
    { id: 55, name: "Шторы" },
    { id: 66, name: "Раздел #66" },
  ]);
  assert.deepEqual(orphanCategories([1, 4], OPTIONS, []), []);
});
