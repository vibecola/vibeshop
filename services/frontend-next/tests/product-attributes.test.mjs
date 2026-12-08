import assert from "node:assert/strict";
import test from "node:test";

import { collectAttributes } from "../src/lib/product-attributes.ts";

/**
 * Карточка товара отправляет характеристики обратно при каждом сохранении.
 * После разбора наборов (NEC-591) у товара бывает несколько значений одной
 * характеристики — «Цвет: Хром» и «Цвет: Белый», — и потерять второе при
 * смене цены нельзя.
 */

const row = (name, value) => ({ id: `${name}-${value}`, name, value });

test("несколько значений одной характеристики уходят списком", () => {
  assert.deepEqual(
    collectAttributes([row("Цвет", "Хром"), row("Стиль", "Лофт"), row(" Цвет ", " Белый ")]),
    { Цвет: ["Хром", "Белый"], Стиль: "Лофт" },
  );
});

test("одно значение — строкой, как раньше; пустое имя пропускается", () => {
  assert.deepEqual(collectAttributes([row("Цвет", "Хром"), row("", "x")]), { Цвет: "Хром" });
});

test("повтор того же значения не удваивается", () => {
  assert.deepEqual(collectAttributes([row("Цвет", "Хром"), row("Цвет", "Хром")]), { Цвет: "Хром" });
});
