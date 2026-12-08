import assert from "node:assert/strict";
import test from "node:test";

import {
  addDays,
  addMonths,
  clampDay,
  dayLabel,
  formatDay,
  isDayAllowed,
  isIsoDay,
  isMonthAllowed,
  monthGrid,
  weekdayIndex,
} from "../src/lib/calendar.ts";

/**
 * Арифметика календаря (`components/ui/DateField`).
 *
 * День — строка `YYYY-MM-DD` без пояса. Всё считается в UTC: локальный `Date`
 * у полуночи и за Уралом отдавал бы соседний день.
 */

test("сетка месяца: шесть недель с понедельника", () => {
  const grid = monthGrid(2026, 9); // октябрь 2026, 1-е — четверг
  assert.equal(grid.length, 42);
  assert.equal(grid[0], "2026-09-28");
  assert.equal(weekdayIndex(grid[0]), 0);
  assert.equal(grid[3], "2026-10-01");
  assert.equal(grid[41], "2026-11-08");
});

test("месяц, начинающийся с понедельника, не теряет первую неделю", () => {
  // Июнь 2026: 1-е — понедельник.
  assert.equal(monthGrid(2026, 5)[0], "2026-06-01");
});

test("февраль високосного года и переход через год", () => {
  assert.equal(addDays("2028-02-28", 1), "2028-02-29");
  assert.equal(addDays("2026-12-31", 1), "2027-01-01");
  assert.equal(addDays("2026-01-01", -1), "2025-12-31");
});

test("месяц вперёд не перескакивает через короткий месяц", () => {
  assert.equal(addMonths("2026-01-31", 1), "2026-02-28");
  assert.equal(addMonths("2026-03-31", -1), "2026-02-28");
  assert.equal(addMonths("2026-12-15", 1), "2027-01-15");
  assert.equal(addMonths("2028-02-29", 12), "2029-02-28");
});

test("несуществующий день — не день", () => {
  assert.equal(isIsoDay("2026-02-30"), false);
  assert.equal(isIsoDay("2026-2-3"), false);
  assert.equal(isIsoDay(""), false);
  assert.equal(isIsoDay(null), false);
  assert.equal(isIsoDay("2026-10-20"), true);
});

test("границы включительны", () => {
  assert.equal(isDayAllowed("2026-10-10", "2026-10-10", "2026-10-20"), true);
  assert.equal(isDayAllowed("2026-10-20", "2026-10-10", "2026-10-20"), true);
  assert.equal(isDayAllowed("2026-10-09", "2026-10-10", null), false);
  assert.equal(isDayAllowed("2026-10-21", undefined, "2026-10-20"), false);
  assert.equal(clampDay("2026-10-01", "2026-10-10", "2026-10-20"), "2026-10-10");
  assert.equal(clampDay("2026-11-01", "2026-10-10", "2026-10-20"), "2026-10-20");
});

test("месяц разрешён, если в нём есть хоть один разрешённый день", () => {
  assert.equal(isMonthAllowed(2026, 9, "2026-10-31", null), true);
  assert.equal(isMonthAllowed(2026, 8, "2026-10-01", null), false);
  assert.equal(isMonthAllowed(2026, 10, null, "2026-11-01"), true);
  assert.equal(isMonthAllowed(2026, 11, null, "2026-11-30"), false);
});

test("подписи дня", () => {
  assert.equal(formatDay("2026-10-05", "long"), "5 октября 2026");
  assert.equal(formatDay("2026-10-05", "short"), "5 окт 2026");
  assert.equal(formatDay("2026-10-05", "numeric"), "05.10.2026");
  assert.equal(dayLabel("2026-10-20"), "вторник, 20 октября 2026");
});
