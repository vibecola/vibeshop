import assert from "node:assert/strict";
import test from "node:test";

import { photoStage } from "../src/lib/photo-queue-logic.ts";

/**
 * Подпись шага «фото» в карточке источника.
 *
 * 21 сентября 2026 карточка Арлайта сутки показывала «Загружаем фото: 0 из
 * 62 884», хотя к прогону никто не прикасался: он стоял в очереди за чужими.
 * «Загружаем» при нуле читалось как «сломалось», и разбираться шли не туда.
 */

// Пробелы разрядов — неразрывные, как их ставит toLocaleString("ru-RU").
const n = (value) => value.toLocaleString("ru-RU");

test("прогон, к которому воркер ещё не приступил, — в очереди", () => {
  assert.equal(
    photoStage({ total: 62884, uploaded: 0, pending: 62884, running: 0 }),
    `Фото в очереди · 0 из ${n(62884)}`,
  );
});

test("воркер качает фото прогона — загружаем", () => {
  assert.equal(
    photoStage({ total: 62884, uploaded: 1240, pending: 61640, running: 4 }),
    `Загружаем фото: ${n(1240)} из ${n(62884)}`,
  );
});

test("начатый прогон, остаток которого ждёт повторно, — снова в очереди", () => {
  assert.equal(
    photoStage({ total: 62876, uploaded: 27146, pending: 35730, running: 0 }),
    `Фото в очереди · ${n(27146)} из ${n(62876)}`,
  );
});

test("все фото дошли, ждать нечего — не очередь", () => {
  assert.equal(
    photoStage({ total: 10, uploaded: 10, pending: 0, running: 0 }),
    `Загружаем фото: 10 из 10`,
  );
});

test("ответ без pending/running (старый импортёр) — как раньше", () => {
  assert.equal(
    photoStage({ total: 62884, uploaded: 0 }),
    `Загружаем фото: 0 из ${n(62884)}`,
  );
});

test("без счётчиков вовсе — просто загружаем", () => {
  assert.equal(photoStage(null), "Загружаем фото");
  assert.equal(photoStage({ total: 0 }), "Загружаем фото");
});
