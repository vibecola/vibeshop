import assert from "node:assert/strict";
import test from "node:test";

import {
  averageDailyActiveShare,
  avgConcurrent,
  change,
  changeLabel,
  durationLabel,
  minutesLabel,
  periodSummary,
} from "../src/lib/app-audience-math.ts";

/**
 * Аудитория приложения: сводка периода и сравнение с прошлым.
 *
 * Главное правило — `null` не превращается в ноль. Сутки до миграции 028
 * сервиса аналитики не несут активных минут и сессий, и среднее по периоду
 * считается только по дням, где число есть.
 */

const day = (overrides = {}) => ({
  devices: 10,
  active_minutes: 1440, // ровно один человек весь день
  sessions: 20,
  session_seconds: 20 * 300,
  session_median_seconds: 240,
  devices_28d: 100,
  peak_concurrent: 3,
  ...overrides,
});

test("дневная доля делит сумму за 28 завершённых суток на 28 и общий охват", () => {
  const rows = [
    day({ day: "2026-10-26", devices: 900 }),
    day({ day: "2026-10-27", devices: 280, devices_28d: 2_000 }),
    day({ day: "2026-11-23", devices: 140, devices_28d: 1_000 }),
    day({ day: "2026-11-24", devices: 900, devices_28d: 3_000 }),
  ];
  assert.equal(averageDailyActiveShare(rows, "2026-10-27", "2026-11-23"), 0.015);
  assert.equal(averageDailyActiveShare(rows.slice(0, 2), "2026-10-27", "2026-11-23"), null);
  rows[2].devices_28d = 0;
  assert.equal(averageDailyActiveShare(rows, "2026-10-27", "2026-11-23"), null);
});

test("средний онлайн — человеко-минуты на минуты периода", () => {
  assert.equal(avgConcurrent(1440, 1440), 1);
  assert.equal(avgConcurrent(30, 60), 0.5);
  assert.equal(avgConcurrent(null, 1440), null);
});

test("сводка периода усредняет только дни, где число посчитано", () => {
  const s = periodSummary([
    day(),
    day({ active_minutes: null, sessions: null, session_seconds: null, devices_28d: null, peak_concurrent: null }),
    day({ active_minutes: 2880, sessions: 40, session_seconds: 40 * 600, devices: 20, peak_concurrent: 7 }),
  ]);
  assert.equal(s.days, 3);
  // DAU — по всем трём дням: devices есть всегда.
  assert.equal(s.avgDevices, (10 + 10 + 20) / 3);
  // Минуты и сессии — по двум дням, где они есть.
  assert.equal(s.avgConcurrent, (1440 + 2880) / (2 * 1440));
  assert.equal(s.totalActiveMinutes, 4320);
  assert.equal(s.sessionsPerDay, 30);
  assert.equal(s.avgSessionSeconds, (20 * 300 + 40 * 600) / 60);
  assert.equal(s.sessionsPerDevice, 60 / 30);
  // MAU — с последних суток, где он есть (у среднего дня NULL).
  assert.equal(s.lastMau, 100);
  assert.equal(s.peakMax, 7);
});

test("пустой период и период без сессий дают null, а не ноль", () => {
  assert.equal(periodSummary([]).avgDevices, null);
  const s = periodSummary([day({ active_minutes: null, sessions: null, session_seconds: null })]);
  assert.equal(s.avgConcurrent, null);
  assert.equal(s.sessionsPerDay, null);
  assert.equal(s.avgSessionSeconds, null);
  assert.equal(s.avgDevices, 10);
});

test("сравнение с прошлым периодом: нет базы — нет процента", () => {
  assert.equal(change(50, 5), 9);
  assert.equal(change(5, 0), null);
  assert.equal(change(5, null), null);
  assert.equal(change(null, 5), null);
  assert.equal(changeLabel(9), "+900%");
  assert.equal(changeLabel(-0.25), "−25%");
  assert.equal(changeLabel(0.001), "0%");
  assert.equal(changeLabel(null), "—");
});

test("длительности читаются по-человечески", () => {
  assert.equal(durationLabel(45), "меньше минуты");
  assert.equal(durationLabel(60), "1 мин");
  assert.equal(durationLabel(7 * 60 + 20), "7 мин");
  assert.equal(durationLabel(65 * 60), "1 ч 05 мин");
  assert.equal(durationLabel(null), "—");
  assert.equal(minutesLabel(12), "12 мин");
  assert.equal(minutesLabel(200), "3 ч 20 мин");
});
