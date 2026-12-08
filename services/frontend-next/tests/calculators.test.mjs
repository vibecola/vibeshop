import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import {
  calculate,
  calculatePaint,
  calculateSheet,
  calculateWallpaper,
  ceilOf,
  floorOf,
  parseCalculatorQuery,
  parseRange,
} from "../src/lib/calculators.ts";

/**
 * Веб-калькуляторы считают так же, как приложение.
 *
 * `fixtures/calculator-vectors.json` — копия
 * `era/test/features/calculators/domain/web_calculator_vectors.json`: ожидания в
 * нём записал Dart-код приложения. Порт обязан дать то же число к покупке и
 * дословно ту же разбивку «Как посчитано». Упал пример — формула в
 * `src/lib/calculators.ts` разошлась с приложением; править порт, а не файл.
 */
const vectors = JSON.parse(
  readFileSync(new URL("./fixtures/calculator-vectors.json", import.meta.url), "utf8"),
);

function room(json) {
  return {
    lengthM: json.lengthM ?? 0,
    widthM: json.widthM ?? 0,
    heightM: json.heightM ?? 2.7,
    areaM2: json.areaM2 ?? null,
    perimeterM: json.perimeterM ?? null,
    openings: (json.openings ?? []).map((o) => ({ widthM: o.widthM, heightM: o.heightM, count: o.count ?? 1 })),
  };
}

function run(vector) {
  const r = room(vector.room);
  switch (vector.kind) {
    case "wallpaper":
      return calculateWallpaper(r, vector.wallpaper ?? {});
    case "tile":
    case "floor":
      return calculateSheet(r, vector.kind, vector.sheet);
    case "paint":
      return calculatePaint(r, vector.paint);
  }
  throw new Error(`unknown kind ${vector.kind}`);
}

for (const vector of vectors.cases) {
  test(`как в приложении: ${vector.id}`, () => {
    const outcome = run(vector);
    if (vector.expect.blocker) {
      assert.equal(outcome.ok, false);
      assert.equal(outcome.blocker, vector.expect.blocker);
      return;
    }
    assert.equal(outcome.ok, true, `заблокировано: ${outcome.blocker}`);
    assert.equal(outcome.quantity, vector.expect.quantity);
    assert.deepEqual(
      outcome.breakdown.map((line) => [line.label, line.value, line.total === true]),
      vector.expect.breakdown,
    );
  });
}

test("примеров достаточно и все виды покрыты", () => {
  const kinds = new Set(vectors.cases.map((v) => v.kind));
  assert.deepEqual([...kinds].sort(), ["floor", "paint", "tile", "wallpaper"]);
  assert.ok(vectors.cases.length >= 25);
});

test("округление не считает шум двоичной дроби", () => {
  assert.equal(ceilOf((7 * 1.05) / 1.47), 5);
  assert.equal(floorOf(6.6 / 2.2), 3);
  assert.equal(ceilOf(5.2), 6);
});

test("параметры адреса: обои по ссылке агента", () => {
  const parsed = parseCalculatorQuery("wallpaper", {
    length: "4",
    width: "3",
    height: "2,7",
    roll: "1,06х10,05",
    rapport: "64",
    doors: "1",
  });
  assert.deepEqual(parsed.errors, {});
  assert.equal(parsed.touched, true);
  assert.equal(parsed.wallpaper.rollWidthM, 1.06);
  assert.equal(parsed.wallpaper.rollLengthM, 10.05);
  assert.equal(parsed.room.openings.length, 1);
  const outcome = calculate(parsed);
  assert.equal(outcome.ok, true);
  assert.equal(outcome.mode, "exact");
  assert.ok(outcome.quantity > 0);
});

test("рулон «длина x ширина» не путается местами", () => {
  const parsed = parseCalculatorQuery("wallpaper", { roll: "10.05x1.06" });
  assert.equal(parsed.wallpaper.rollWidthM, 1.06);
});

test("без размера рулона ответ — площадь, а не выдуманные рулоны", () => {
  const outcome = calculate(parseCalculatorQuery("wallpaper", { length: "4", width: "3" }));
  assert.equal(outcome.ok, true);
  assert.equal(outcome.mode, "area");
  assert.equal(outcome.quantity, null);
});

test("краска: диапазон расхода — считаем по меньшему краю", () => {
  assert.deepEqual(parseRange("8-11"), { worst: 8, best: 11 });
  assert.deepEqual(parseRange("11–8"), { worst: 8, best: 11 });
  assert.deepEqual(parseRange("10"), { worst: 10, best: null });
  assert.equal(parseRange("abc"), null);
  const parsed = parseCalculatorQuery("paint", { length: "4", width: "3", coverage: "8-11", can: "9" });
  assert.equal(parsed.paint.coverageWorstM2, 8);
  assert.equal(calculate(parsed).quantity, 2);
});

test("свои проёмы и ошибки в параметрах", () => {
  const ok = parseCalculatorQuery("tile", { openings: "0,8x2x2; 2,4х2,1", surface: "walls" });
  assert.deepEqual(ok.room.openings, [
    { widthM: 0.8, heightM: 2, count: 2 },
    { widthM: 2.4, heightM: 2.1, count: 1 },
  ]);
  assert.equal(ok.sheet.surface, "walls");

  const bad = parseCalculatorQuery("tile", {
    length: "четыре",
    surface: "roof",
    openings: "0.8",
    pack_area: "-1",
  });
  assert.deepEqual(Object.keys(bad.errors).sort(), ["length", "openings", "pack_area", "surface"]);
  assert.equal(bad.sheet.surface, "floor");
});

test("параметры чужого калькулятора не считаются касанием", () => {
  assert.equal(parseCalculatorQuery("floor", { roll: "1x10", utm_source: "x" }).touched, false);
  assert.equal(parseCalculatorQuery("floor", {}).touched, false);
  // У пола нет выбора поверхности: только пол.
  assert.equal(parseCalculatorQuery("floor", { surface: "walls" }).sheet.surface, "floor");
});

test("площадь вместо размеров: стены без периметра не считаются", () => {
  const outcome = calculate(parseCalculatorQuery("paint", { area: "12" }));
  assert.equal(outcome.ok, false);
  assert.equal(outcome.blocker, "missingPerimeter");
});

test("пример для ИИ-агента на странице совпадает с расчётом", async () => {
  const { CALCULATOR_PAGES } = await import("../src/content/calculators.ts");
  for (const page of CALCULATOR_PAGES) {
    const url = new URL(page.agentExample, "https://erablaga.ru");
    assert.equal(url.pathname, `/calculators/${page.kind}`);
    const parsed = parseCalculatorQuery(page.kind, Object.fromEntries(url.searchParams));
    assert.deepEqual(parsed.errors, {}, page.kind);
    const outcome = calculate(parsed);
    assert.equal(outcome.ok, true, page.kind);
    assert.ok(
      page.agentExampleNote.includes(outcome.summary),
      `${page.kind}: в тексте «${page.agentExampleNote}», а расчёт даёт «${outcome.summary}»`,
    );
  }
});

test("ссылки из ответа агенту помечены как агентский трафик", async () => {
  const { calculatorUtm, tagLink } = await import("../src/lib/calculator-links.ts");

  const page = new URL(tagLink("https://erablaga.ru/calculators/tile?length=4&width=3", "tile", "agent"));
  assert.equal(page.searchParams.get("length"), "4", "параметры расчёта на месте");
  assert.equal(page.searchParams.get("utm_source"), "ai_agent");
  assert.equal(page.searchParams.get("utm_medium"), "api");
  assert.equal(page.searchParams.get("utm_campaign"), "web_calculator");
  assert.equal(page.searchParams.get("utm_content"), "tile");

  const method = new URL(tagLink("https://erablaga.ru/calculators/paint#method", "paint", "agent"));
  assert.equal(method.hash, "#method", "якорь не теряется");
  assert.equal(method.searchParams.get("utm_source"), "ai_agent");

  // Ссылка на приложение строится из ссылки для сайта: метка заменяется, а не дублируется.
  const siteInstall = `https://erablaga.ru/get?${new URLSearchParams(calculatorUtm("floor", "site"))}`;
  const app = new URL(tagLink(siteInstall, "floor", "agent"));
  assert.deepEqual(app.searchParams.getAll("utm_source"), ["ai_agent"]);
  assert.deepEqual(app.searchParams.getAll("utm_medium"), ["api"]);

  // На странице метки — служебные параметры, а не «не понятые».
  const parsed = parseCalculatorQuery("tile", Object.fromEntries(page.searchParams));
  assert.deepEqual(parsed.ignored, []);
});

// ─── Найдено при проходе агентом и пользователем (2026-11-30) ───────────────

test("ошибочное значение не заменяется умолчанием: расчёта нет", async () => {
  const { evaluate } = await import("../src/lib/calculators.ts");
  const parsed = parseCalculatorQuery("wallpaper", { length: "4", width: "3", height: "270", roll: "1.06x10.05" });
  assert.ok(parsed.errors.height.includes("сантиметр"), parsed.errors.height);
  const outcome = evaluate(parsed);
  assert.equal(outcome.ok, false);
  assert.equal(outcome.blocker, "invalidInput");
});

test("единицы при числах: метры, сантиметры, литры, проценты", () => {
  const paint = parseCalculatorQuery("paint", {
    length: "4m",
    width: "300 см",
    height: "2,7 м",
    coverage: "8-11 m2/l",
    can: "2.5l",
  });
  assert.deepEqual(paint.errors, {});
  assert.equal(paint.room.lengthM, 4);
  assert.equal(paint.room.widthM, 3);
  assert.equal(paint.paint.containerLitres, 2.5);
  assert.equal(paint.paint.coverageWorstM2, 8);
  const floor = parseCalculatorQuery("floor", { length: "5", width: "4", waste: "7%", pack_area: "1,96 м²" });
  assert.deepEqual(floor.errors, {});
  assert.equal(floor.sheet.wastePercent, 7);
  assert.equal(floor.sheet.packAreaM2, 1.96);
});

test("раппорт как на этикетке: 64/32", () => {
  const parsed = parseCalculatorQuery("wallpaper", { length: "4", width: "3", roll: "1.06x10.05", rapport: "64/32" });
  assert.deepEqual(parsed.errors, {});
  assert.equal(parsed.wallpaper.rapportCm, 64);
  assert.equal(parsed.wallpaper.shiftCm, 32);
  assert.equal(calculate(parsed).summary, "7 рулонов");
});

test("синонимы имён и значений, неизвестные параметры названы", () => {
  const parsed = parseCalculatorQuery("wallpaper", {
    room_length: "4",
    room_width: "3",
    roll_width: "1.06",
    roll_length: "10.05",
    color: "beige",
    utm_source: "x",
  });
  assert.deepEqual(parsed.errors, {});
  assert.equal(parsed.params.length, "4");
  assert.equal(parsed.params.roll, "1.06x10.05");
  assert.deepEqual(parsed.ignored, ["color"]);
  const paint = parseCalculatorQuery("paint", { length: "4", width: "3", surface: "Стены", coats: "3" });
  assert.equal(paint.paint.surface, "walls");
  assert.equal(paint.paint.layers, 3);
  // Основное имя важнее синонима.
  assert.equal(parseCalculatorQuery("floor", { length: "5", room_length: "9" }).room.lengthM, 5);
});

test("синонимы адресов калькуляторов", async () => {
  const { resolveCalculatorKind } = await import("../src/lib/calculators.ts");
  assert.equal(resolveCalculatorKind("laminate"), "floor");
  assert.equal(resolveCalculatorKind("Oboi"), "wallpaper");
  assert.equal(resolveCalculatorKind("roof"), null);
});

test("допущения названы: высота по умолчанию, слои, проёмы", () => {
  const parsed = parseCalculatorQuery("paint", { length: "4", width: "3", coverage: "8", can: "9" });
  const params = parsed.assumptions.map((item) => item.param).sort();
  assert.deepEqual(params, ["height", "layers", "openings", "surface"]);
  // Потолку высота и проёмы не нужны — и не упоминаются.
  const ceiling = parseCalculatorQuery("paint", { length: "4", width: "3", surface: "ceiling", layers: "2" });
  assert.deepEqual(ceiling.assumptions, []);
});

test("пересказ исходных данных", async () => {
  const { describeInput } = await import("../src/lib/calculators.ts");
  const text = describeInput(
    parseCalculatorQuery("wallpaper", {
      length: "4",
      width: "3",
      doors: "1",
      roll: "1.06x10.05",
      rapport: "64/32",
    }),
  );
  assert.equal(
    text,
    "Комната 4 × 3 м, высота 2,7 м, 1 дверь 0,9 × 2,1 м; рулон 1,06 × 10,05 м, раппорт 64 см со смещением 32 см",
  );
});

test("числа расчёта отдельно от строк", () => {
  const outcome = calculate(parseCalculatorQuery("paint", { length: "4", width: "3", doors: "1", coverage: "8-11", can: "9" }));
  assert.equal(outcome.details.cans, 1);
  assert.equal(outcome.details.litres, 8.978);
  assert.equal(outcome.details.coverage_m2_per_l, 8);
});

test("набор ещё не закончен: «2,» — это 2, а не ошибка", () => {
  assert.deepEqual(parseCalculatorQuery("floor", { length: "2," }).errors, {});
});

// ─── Параметры в пути, для читалок без «?» (2026-12-03) ────────────────────

test("путь: длина, ширина, высота по порядку, остальное — имя-значение", async () => {
  const { parseCalculatorPath } = await import("../src/lib/calculators.ts");
  const byPath = parseCalculatorPath("tile", ["2.4", "1.7", "2.5", "surface-walls", "doors-1", "pack_area-1.5"]);
  const byQuery = parseCalculatorQuery("tile", {
    length: "2.4",
    width: "1.7",
    height: "2.5",
    surface: "walls",
    doors: "1",
    pack_area: "1.5",
  });
  assert.deepEqual(byPath.params, byQuery.params);
  assert.equal(calculate(byPath).summary, "14 упаковок");
  assert.deepEqual(byPath.ignored, []);
});

test("путь: размеры через x, синонимы, «=», значение перечисления без имени", async () => {
  const { parseCalculatorPath } = await import("../src/lib/calculators.ts");
  const wallpaper = parseCalculatorPath("wallpaper", ["4x3x2.7", "roll=1.06x10.05", "repeat:64", "shift-32"]);
  assert.equal(wallpaper.params.length, "4");
  assert.equal(wallpaper.params.height, "2.7");
  assert.equal(wallpaper.params.rapport, "64");
  assert.equal(calculate(wallpaper).ok, true);

  const floor = parseCalculatorPath("floor", ["5", "4", "ёлочка", "pack_area-1,96"]);
  assert.equal(floor.params.pattern, "herringbone");
  assert.equal(floor.params.pack_area, "1,96");

  // Next отдаёт сегмент то закодированным, то нет.
  const paint = parseCalculatorPath("paint", ["4", "3", encodeURIComponent("потолок"), "coverage-8-11", "can-9"]);
  assert.equal(paint.params.surface, "ceiling");
  assert.equal(paint.params.coverage, "8-11", "диапазон не режется на первом дефисе");
});

test("путь: лишнее и непонятное названо, а не угадано", async () => {
  const { parseCalculatorPath } = await import("../src/lib/calculators.ts");
  const parsed = parseCalculatorPath("floor", ["5", "4", "2.7", "9", "foo"]);
  assert.equal(parsed.params.height, "2.7");
  assert.equal(parsed.ignored.length, 2);
  assert.ok(parsed.ignored.some((item) => item.startsWith("9 ")));
  assert.ok(parsed.ignored.includes("foo"));

  // Имя важнее позиции: позиции занимают то, что не названо.
  const named = parseCalculatorPath("tile", ["height-3", "4", "3"]);
  assert.deepEqual([named.params.length, named.params.width, named.params.height], ["4", "3", "3"]);

  // Путь важнее «?».
  const mixed = parseCalculatorPath("floor", ["5", "4"], { length: "9", pack_area: "2" });
  assert.equal(mixed.params.length, "5");
  assert.equal(mixed.params.pack_area, "2");
});

test("адрес путём читается обратно в тот же расчёт", async () => {
  const { calculatorPath, parseCalculatorPath } = await import("../src/lib/calculators.ts");
  const cases = [
    ["wallpaper", { length: "4", width: "3", height: "2,7", roll: "1.06x10.05", rapport: "64/32", doors: "1" }],
    ["tile", { area: "18", perimeter: "17", surface: "walls", openings: "0.8x2x2;2.4x2.1", pack_area: "1.44" }],
    ["paint", { length: "4", width: "3", coverage: "8-11", can: "9", layers: "3" }],
    ["floor", { length: "5", width: "4", pattern: "diagonal", waste: "7" }],
  ];
  for (const [kind, params] of cases) {
    const path = calculatorPath(kind, params);
    assert.ok(!path.includes("?"), path);
    const url = new URL(path, "https://erablaga.ru");
    const segments = url.pathname.split("/").slice(3);
    const fromPath = calculate(parseCalculatorPath(kind, segments));
    const fromQuery = calculate(parseCalculatorQuery(kind, params));
    assert.deepEqual(fromPath, fromQuery, path);
  }
  assert.equal(
    calculatorPath("wallpaper", { length: "4", width: "3", height: "2.7", roll: "1.06x10.05" }),
    "/calculators/wallpaper/4/3/2.7/roll-1.06x10.05",
  );
});

test("ответ словами для начала страницы", async () => {
  const { answerText, evaluate, parseCalculatorPath } = await import("../src/lib/calculators.ts");
  const ok = parseCalculatorPath("floor", ["5", "4", "pack_area-1.96"]);
  const lines = answerText(ok, evaluate(ok));
  assert.equal(lines[0], "Напольного покрытия нужно: 11 упаковок.");
  assert.match(lines[1], /^Посчитано для: комната 5.×.4 м/);

  const area = parseCalculatorPath("tile", ["20", "30"]);
  assert.ok(answerText(area, evaluate(area)).some((line) => line.includes("/pack_area-")));

  const bad = parseCalculatorPath("tile", ["400", "3"]);
  const badLines = answerText(bad, evaluate(bad));
  assert.match(badLines[0], /не выполнен/);
  assert.ok(badLines.some((line) => line.startsWith("length = «400»")));

  const empty = parseCalculatorQuery("tile", {});
  assert.deepEqual(answerText(empty, evaluate(empty)), []);
});
