import assert from "node:assert/strict";
import test from "node:test";

import {
  FILTER_KEYS,
  hasFilters,
  patchQuery,
  readState,
  requestQuery,
} from "../src/app/admin/orders/filters.ts";

/**
 * Отбор ленты заказов живёт в адресе, и на этом держатся три правила, которые
 * по коду экрана не видны:
 *
 *  * правка отбора возвращает на первую страницу. Иначе «показать отменённые»
 *    с седьмой страницы открывало бы седьмую страницу списка из трёх строк, то
 *    есть пустоту, и это читалось бы как «ничего не нашлось»;
 *  * окно сводки и открытая карточка отбором НЕ являются. Окно меняет только
 *    числа сверху, карточка — вообще не фильтр, и сбрасывать из-за них
 *    страницу значило бы терять место в списке на каждом открытом заказе;
 *  * чужое значение в адресе молча заменяется своим. Ссылку правят руками, и
 *    `?status=каша` должна открывать ленту без фильтра, а не пустой экран.
 *
 * Файл без рантайм-импортов React, поэтому Node берёт его напрямую.
 */

test("пустой адрес — отбор по умолчанию", () => {
  const state = readState("");
  assert.equal(state.q, "");
  assert.equal(state.status, null);
  assert.equal(state.companyId, null);
  assert.equal(state.active, null);
  assert.equal(state.sort, "updated");
  assert.equal(state.page, 1);
  assert.equal(state.days, 30);
  assert.equal(state.includeTest, false);
  assert.equal(hasFilters(state), false);
});

test("адрес читается целиком", () => {
  const state = readState(
    "q=Иван&status=new&type=delivery&company=12&active=1&overdue=1&stuck=1&from=2026-09-01&to=2026-09-19&test=1&sort=amount&page=3&days=7&order=88",
  );
  assert.equal(state.q, "Иван");
  assert.equal(state.status, "new");
  assert.equal(state.type, "delivery");
  assert.equal(state.companyId, 12);
  assert.equal(state.active, true);
  assert.equal(state.overdueCallback, true);
  assert.equal(state.stuck, true);
  assert.equal(state.dateFrom, "2026-09-01");
  assert.equal(state.dateTo, "2026-09-19");
  assert.equal(state.includeTest, true);
  assert.equal(state.sort, "amount");
  assert.equal(state.page, 3);
  assert.equal(state.days, 7);
  assert.equal(state.openOrder, 88);
});

test("«только завершённые» — это не «фильтра нет»", () => {
  assert.equal(readState("active=0").active, false);
  assert.equal(readState("active=1").active, true);
  assert.equal(readState("").active, null);
});

test("чужое значение в адресе заменяется своим, а не ломает экран", () => {
  const state = readState("status=каша&type=самолёт&sort=цена&company=ноль&days=5&page=0");
  assert.equal(state.status, null);
  assert.equal(state.type, null);
  assert.equal(state.sort, "updated");
  assert.equal(state.companyId, null);
  // Окно не из списка — 30 дней: сервер принял бы и 5, но переключателя с таким
  // делением на экране нет, и подпись «за 5 дней» рядом с ним соврала бы.
  assert.equal(state.days, 30);
  assert.equal(state.page, 1);
});

test("дата принимается только целиком: половина её ничего не значит", () => {
  assert.equal(readState("from=2026-09").dateFrom, null);
  assert.equal(readState("from=вчера").dateFrom, null);
  assert.equal(readState("from=2026-09-01").dateFrom, "2026-09-01");
});

test("правка отбора возвращает на первую страницу", () => {
  const next = patchQuery("status=new&page=7", { status: "cancelled" });
  const state = readState(next);
  assert.equal(state.status, "cancelled");
  assert.equal(state.page, 1);
});

test("листание, окно сводки и открытая карточка страницу не сбрасывают", () => {
  assert.equal(readState(patchQuery("status=new&page=7", { page: 8 })).page, 8);
  assert.equal(readState(patchQuery("status=new&page=7", { days: 90 })).page, 7);
  assert.equal(readState(patchQuery("status=new&page=7", { order: 42 })).page, 7);
});

test("снятое условие уходит из адреса, а не остаётся пустым", () => {
  const next = patchQuery("status=new&company=3", { status: null, company: null });
  assert.equal(next.includes("status"), false);
  assert.equal(next.includes("company"), false);
});

test("выключенный флажок — это отсутствие параметра", () => {
  assert.equal(patchQuery("test=1", { test: false }), "");
  assert.equal(patchQuery("", { test: true }), "test=1");
});

test("окно сводки и открытая карточка отбором не считаются", () => {
  assert.equal(hasFilters(readState("days=90&order=12")), false);
  assert.equal(hasFilters(readState("status=new")), true);
  assert.equal(hasFilters(readState("q=Иван")), true);
  assert.equal(hasFilters(readState("sort=amount")), true);
});

test("«Сбросить» снимает отбор, но оставляет окно сводки и открытый заказ", () => {
  const params = new URLSearchParams("status=new&company=3&page=4&days=90&order=12&test=1");
  for (const key of FILTER_KEYS) params.delete(key);
  const state = readState(params.toString());
  assert.equal(hasFilters(state), false);
  assert.equal(state.days, 90);
  assert.equal(state.openOrder, 12);
});

test("в запрос не уходит ни одно пустое условие", () => {
  const query = requestQuery(readState(""));
  const sent = Object.entries(query).filter(([, value]) => value !== null && value !== false);
  assert.deepEqual(
    sent.map(([key]) => key).sort(),
    ["page", "sort"],
  );
});

test("отбор едет на сервер под именами ручки, а не экрана", () => {
  const query = requestQuery(readState("q=  Иван  &company=12&active=0&overdue=1&stuck=1&from=2026-09-01"));
  assert.equal(query.q, "Иван");
  assert.equal(query.company_id, 12);
  assert.equal(query.active, false);
  assert.equal(query.overdue_callback, true);
  assert.equal(query.stuck, true);
  assert.equal(query.date_from, "2026-09-01");
});

test("пробелы в поиске — это пустой поиск", () => {
  assert.equal(requestQuery(readState("q=%20%20")).q, null);
  assert.equal(hasFilters(readState("q=%20%20")), false);
});
