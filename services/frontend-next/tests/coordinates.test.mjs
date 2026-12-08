import assert from "node:assert/strict";
import test from "node:test";

import { mapLink, parseCoordinates } from "../src/lib/coordinates.ts";

/**
 * Координаты точки продаж руками — для адресов, у которых DaData знает дом,
 * но не знает, где он стоит. Человек вставляет то, что скопировал в картах:
 * пару из карточки места («широта, долгота») или ссылку (у Яндекса в ней
 * долгота первой). Перепутанный порядок — самая вероятная ошибка, и она
 * молча увела бы точку в Иран, где у сервера нет города.
 */

const ROSTOV = { lat: 47.290363, lon: 39.527542 };

function ok(input) {
  const result = parseCoordinates(input);
  assert.equal(result?.ok, true, `${input}: ${JSON.stringify(result)}`);
  return result;
}

test("пустое поле — не ошибка", () => {
  assert.equal(parseCoordinates(""), null);
  assert.equal(parseCoordinates("   "), null);
});

test("пара из карточки Яндекса", () => {
  const r = ok("47.290363, 39.527542");
  assert.deepEqual({ lat: r.lat, lon: r.lon, swapped: r.swapped }, { ...ROSTOV, swapped: false });
  assert.equal(ok("47.290363 39.527542").lon, ROSTOV.lon);
  assert.equal(ok("47.290363;39.527542").lon, ROSTOV.lon);
  assert.equal(ok("47.290363° 39.527542°").lon, ROSTOV.lon);
});

test("десятичная запятая", () => {
  const r = ok("47,290363 39,527542");
  assert.equal(r.lat, ROSTOV.lat);
  assert.equal(r.lon, ROSTOV.lon);
});

test("перепутанный порядок разворачивается, если иначе точка вне России", () => {
  const r = ok("39.527542, 47.290363");
  assert.equal(r.lat, ROSTOV.lat);
  assert.equal(r.lon, ROSTOV.lon);
  assert.equal(r.swapped, true);
});

test("ссылка Яндекса: долгота первой, нажатая точка важнее центра", () => {
  const r = ok(
    "https://yandex.ru/maps/?ll=39.600000%2C47.300000&whatshere%5Bpoint%5D=39.527542%2C47.290363&z=17",
  );
  assert.equal(r.lat, ROSTOV.lat);
  assert.equal(r.lon, ROSTOV.lon);
  assert.equal(ok("https://yandex.ru/maps/?pt=39.527542,47.290363&z=17").lat, ROSTOV.lat);
  assert.equal(ok("https://yandex.ru/maps/39/rostov/?ll=39.527542%2C47.290363&z=16").lat, ROSTOV.lat);
});

test("ссылка Google: широта первой", () => {
  const r = ok("https://www.google.com/maps/@47.290363,39.527542,17z");
  assert.equal(r.lat, ROSTOV.lat);
  assert.equal(r.lon, ROSTOV.lon);
});

test("короткая ссылка — внятный отказ", () => {
  for (const link of ["https://yandex.ru/maps/-/CDqZ2Kq9", "https://maps.app.goo.gl/abc123"]) {
    const r = parseCoordinates(link);
    assert.equal(r?.ok, false, link);
    assert.match(r.error, /короткой ссылке/);
  }
});

test("мусор и точки вне России отклоняются", () => {
  assert.equal(parseCoordinates("Ростов, 2-й км")?.ok, false);
  assert.equal(parseCoordinates("47.29")?.ok, false);
  assert.match(parseCoordinates("40.7128, -74.0060").error, /вне России/);
  assert.equal(parseCoordinates("95, 200")?.ok, false);
});

test("ссылка проверки ведёт в ту же точку", () => {
  assert.equal(mapLink(ROSTOV.lat, ROSTOV.lon), "https://yandex.ru/maps/?pt=39.527542,47.290363&z=17&l=map");
});
