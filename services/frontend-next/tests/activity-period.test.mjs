import assert from "node:assert/strict";
import test from "node:test";

import {
  dayKey,
  dayLabel,
  groupByDay,
  periodRange,
  timeLabel,
} from "../src/lib/activity-period.ts";

/**
 * Журнал действий: период отбора и дни ленты считаются по Москве.
 *
 * Сервер режет дни в том же поясе, а админ читает ленту московским временем.
 * Граница «сегодня» по UTC в три часа ночи показывала бы вчерашние события
 * сегодняшними. `activity-period.ts` без рантайм-импортов, и Node берёт его
 * напрямую.
 */

// 16 сентября 2026, 01:30 по Москве = 15 сентября, 22:30 UTC.
const NIGHT = new Date("2026-09-15T22:30:00Z");

test("«сегодня» начинается с московской полуночи, а не с UTC", () => {
  assert.deepEqual(periodRange("today", null, null, NIGHT), {
    date_from: "2026-09-16T00:00:00+03:00",
    date_to: null,
  });
});

test("«7 дней» — это сегодня и шесть дней до него", () => {
  assert.equal(periodRange("7d", null, null, NIGHT).date_from, "2026-09-10T00:00:00+03:00");
  assert.equal(periodRange("30d", null, null, NIGHT).date_from, "2026-08-18T00:00:00+03:00");
});

test("свой период берёт день целиком с обеих сторон", () => {
  assert.deepEqual(periodRange("custom", "2026-09-01", "2026-09-16", NIGHT), {
    date_from: "2026-09-01T00:00:00+03:00",
    date_to: "2026-09-16T23:59:59.999+03:00",
  });
});

test("перепутанные границы меняются местами, а не дают пустую ленту", () => {
  assert.deepEqual(periodRange("custom", "2026-09-16", "2026-09-01", NIGHT), {
    date_from: "2026-09-01T00:00:00+03:00",
    date_to: "2026-09-16T23:59:59.999+03:00",
  });
});

test("свой период без дат не режет ничего", () => {
  assert.deepEqual(periodRange("custom", null, null, NIGHT), {
    date_from: null,
    date_to: null,
  });
});

test("день события московский", () => {
  assert.equal(dayKey("2026-09-15T22:30:00Z"), "2026-09-16");
  assert.equal(timeLabel("2026-09-15T22:30:00Z"), "01:30");
});

test("подпись дня называет сегодня и вчера словами", () => {
  assert.equal(dayLabel("2026-09-16", NIGHT), "Сегодня, 16 сентября");
  assert.equal(dayLabel("2026-09-15", NIGHT), "Вчера, 15 сентября");
  assert.equal(dayLabel("2026-09-12", NIGHT), "12 сентября");
  assert.equal(dayLabel("2025-12-31", NIGHT), "31 декабря 2025");
});

test("лента делится на дни, не меняя порядка", () => {
  const items = [
    { id: 3, created_at: "2026-09-15T22:30:00Z" },
    { id: 2, created_at: "2026-09-15T20:00:00Z" },
    { id: 1, created_at: "2026-09-15T19:00:00Z" },
  ];
  assert.deepEqual(
    groupByDay(items).map((g) => [g.key, g.items.map((i) => i.id)]),
    [
      ["2026-09-16", [3]],
      ["2026-09-15", [2, 1]],
    ],
  );
});
