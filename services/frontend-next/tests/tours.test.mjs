import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

import { CHANGELOG, changelogFor } from "../src/lib/changelog.ts";
import {
  DEFAULT_SHOW_FOR_DAYS,
  isTourCurrent,
  pendingTours,
  stepsFor,
  TOUR_AUDIENCES,
  TOUR_ID_PATTERN,
  tourTargets,
  TOURS,
} from "../src/lib/tours.ts";

/**
 * Подсказки об обновлениях не показывают в пустоту.
 *
 * Подсказка ссылается на элементы по метке `data-tour`, и переименованная
 * или снятая метка не падает нигде: вырез просто не находит цель, и человек
 * видит карточку без выреза. Глазами это не ловится (подсказку видят один раз
 * на аккаунт, и проверяющий её уже видел), поэтому здесь: каждая метка,
 * упомянутая в реестре, обязана стоять в разметке. Заодно проверяются форма
 * идентификаторов (они уезжают в базу под CHECK миграции 203) и правила
 * отбора.
 */

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const SRC = join(ROOT, "src");

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) walk(full, out);
    else if (/\.tsx$/.test(name)) out.push(full);
  }
  return out;
}

/**
 * Все метки `data-tour="..."`, стоящие в разметке. Пункт меню рисуется в цикле, и
 * метка у него выражением: `data-tour={item.procurement ? "nav-procurement" : undefined}`,
 * поэтому считаются и строки внутри такого выражения.
 */
const MARKS = new Set();
for (const file of walk(SRC)) {
  const text = readFileSync(file, "utf8");
  for (const hit of text.matchAll(/data-tour="([a-z0-9-]+)"/g)) {
    MARKS.add(hit[1]);
  }
  for (const hit of text.matchAll(/data-tour=\{[^}]*?"([a-z0-9-]+)"[^}]*\}/g)) {
    MARKS.add(hit[1]);
  }
}

test("каждая метка, на которую ссылается подсказка, стоит в разметке", () => {
  const missing = [];
  for (const tour of TOURS) {
    for (const name of tourTargets(tour)) {
      if (!MARKS.has(name)) missing.push(`${tour.id}: data-tour="${name}"`);
    }
  }
  assert.deepEqual(missing, []);
});

test("идентификаторы подсказок уникальны и проходят CHECK базы", () => {
  const ids = TOURS.map((tour) => tour.id);
  assert.equal(new Set(ids).size, ids.length, "повтор id");
  for (const id of ids) assert.match(id, TOUR_ID_PATTERN);
  // Тот же шаблон, что в api-server: разойдясь, сайт слал бы id, который
  // сервер отбивает 422, и подсказка показывалась бы на каждом устройстве.
  const model = readFileSync(join(ROOT, "..", "api-server", "app", "models", "tours.py"), "utf8");
  assert.ok(model.includes(TOUR_ID_PATTERN.source), "шаблон id разошёлся с api-server");
});

test("у подсказки есть аудитория, дата выхода и хотя бы один шаг", () => {
  for (const tour of TOURS) {
    assert.ok(tour.audience.length > 0, `${tour.id}: пустая аудитория`);
    for (const who of tour.audience) assert.ok(TOUR_AUDIENCES.includes(who), `${tour.id}: ${who}`);
    assert.match(tour.publishedAt, /^\d{4}-\d{2}-\d{2}$/, `${tour.id}: дата не ISO`);
    assert.ok(tour.steps.length > 0, `${tour.id}: нет шагов`);
    for (const step of tour.steps) {
      assert.ok(step.title && step.body, `${tour.id}: шаг без текста`);
    }
  }
});

test("текст подсказок и записей без тире и без длинных фраз", () => {
  // Правила текста из CLAUDE.md: тире в узкой карточке переносится в начало
  // строки и читается как маркер списка; фраза длиннее ~18 слов не читается
  // с телефона.
  const texts = [];
  for (const tour of TOURS) {
    texts.push([tour.id, tour.title]);
    for (const step of tour.steps)
      texts.push(
        [`${tour.id}/${step.target}`, step.title],
        [`${tour.id}/${step.target}`, step.body],
      );
  }
  for (const entry of CHANGELOG) texts.push([entry.title, entry.title], [entry.title, entry.body]);
  const offenders = [];
  for (const [where, text] of texts) {
    if (/[—–]/.test(text)) offenders.push(`${where}: тире в «${text}»`);
    for (const sentence of text.split(/[.!?:]\s+/)) {
      const words = sentence.trim().split(/\s+/).filter(Boolean).length;
      if (words > 18) offenders.push(`${where}: ${words} слов в «${sentence}»`);
    }
  }
  assert.deepEqual(offenders, []);
});

test("каждая запись «Что нового» ссылается на существующую подсказку", () => {
  const ids = new Set(TOURS.map((tour) => tour.id));
  for (const entry of CHANGELOG) {
    assert.match(entry.date, /^\d{4}-\d{2}-\d{2}$/);
    assert.ok(entry.audience.length > 0, `${entry.title}: пустая аудитория`);
    if (entry.tour) assert.ok(ids.has(entry.tour), `${entry.title}: нет подсказки ${entry.tour}`);
  }
});

test("у каждой подсказки есть запись «Что нового», откуда её показывают повторно", () => {
  const referenced = new Set(CHANGELOG.map((entry) => entry.tour).filter(Boolean));
  for (const tour of TOURS) {
    assert.ok(referenced.has(tour.id), `${tour.id}: нет записи в changelog.ts`);
  }
});

test("шаги с действиями замкнуты: что открыли перед шагом, закрывают после группы", () => {
  // Шаг с `before` обязан иметь `after` хотя бы у последнего шага группы:
  // иначе панель, открытая подсказкой, останется висеть после «Понятно».
  for (const tour of TOURS) {
    const groups = new Map();
    for (const step of tour.steps) {
      // Открывает только нажатие: Escape в `before` наоборот закрывает.
      if (!step.before?.some((action) => "click" in action)) continue;
      const key = `${step.layout ?? "any"}/${step.requires ?? ""}/${step.group ?? step.target}`;
      groups.set(key, (groups.get(key) ?? false) || Boolean(step.after?.length));
    }
    for (const [key, closed] of groups)
      assert.ok(closed, `${tour.id}: ${key} открывает и не закрывает`);
  }
});

// --- Правила отбора -----------------------------------------------------------

const SAMPLE = {
  id: "sample-2026-09",
  publishedAt: "2026-09-25",
  audience: ["company"],
  title: "Пример",
  steps: [{ target: "x", title: "t", body: "b" }],
};

test("срок показа: с даты выхода и до истечения showForDays", () => {
  assert.equal(isTourCurrent(SAMPLE, new Date("2026-09-24T23:00:00Z")), false, "до выхода");
  assert.equal(isTourCurrent(SAMPLE, new Date("2026-09-25T00:00:00Z")), true);
  const lastDay = new Date(Date.parse("2026-09-25") + (DEFAULT_SHOW_FOR_DAYS - 1) * 86_400_000);
  assert.equal(isTourCurrent(SAMPLE, lastDay), true);
  const expired = new Date(Date.parse("2026-09-25") + DEFAULT_SHOW_FOR_DAYS * 86_400_000);
  assert.equal(isTourCurrent(SAMPLE, expired), false, "после срока");
});

test("отбор: аудитория, путь, уже решённое и дата создания аккаунта", () => {
  const now = new Date("2026-09-26T12:00:00Z");
  const base = { audience: "company", path: "/products", now, settled: new Set() };

  assert.deepEqual(
    pendingTours([SAMPLE], base).map((t) => t.id),
    ["sample-2026-09"],
  );
  assert.deepEqual(pendingTours([SAMPLE], { ...base, audience: "expert" }), [], "чужая аудитория");
  assert.deepEqual(
    pendingTours([SAMPLE], { ...base, settled: new Set(["sample-2026-09"]) }),
    [],
    "уже видел",
  );

  const routed = { ...SAMPLE, routes: ["/orders"] };
  assert.deepEqual(pendingTours([routed], base), [], "не тот экран");
  assert.equal(
    pendingTours([routed], { ...base, path: "/orders/15" }).length,
    1,
    "поддерево экрана",
  );

  const existing = { ...SAMPLE, existingAccountsOnly: true };
  assert.equal(
    pendingTours([existing], { ...base, accountCreatedAt: new Date("2026-09-26T00:00:00Z") })
      .length,
    0,
    "новому аккаунту переезд не объясняют",
  );
  assert.equal(
    pendingTours([existing], { ...base, accountCreatedAt: new Date("2025-01-01T00:00:00Z") })
      .length,
    1,
  );
  assert.equal(pendingTours([existing], base).length, 1, "дата неизвестна: показываем");
});

test("отбор: самая давняя первой", () => {
  const older = { ...SAMPLE, id: "older-2026-09", publishedAt: "2026-09-20" };
  const picked = pendingTours([SAMPLE, older], {
    audience: "company",
    path: "/",
    now: new Date("2026-09-26T12:00:00Z"),
    settled: new Set(),
  });
  assert.deepEqual(
    picked.map((t) => t.id),
    ["older-2026-09", "sample-2026-09"],
  );
});

test("шаги: раскладка и наличие метки", () => {
  const tour = {
    ...SAMPLE,
    steps: [
      { target: "a", title: "t", body: "b", layout: "desktop" },
      { target: "b", title: "t", body: "b", layout: "phone", requires: "nav-more" },
      { target: "c", title: "t", body: "b", layout: "phone", requires: "menu-open" },
      { target: "d", title: "t", body: "b" },
    ],
  };
  const present = (name) => name === "nav-more";
  assert.deepEqual(
    stepsFor(tour, { layout: "desktop", present }).map((s) => s.target),
    ["a", "d"],
  );
  assert.deepEqual(
    stepsFor(tour, { layout: "phone", present }).map((s) => s.target),
    ["b", "d"],
  );
});

test("подсказка про аккаунты есть на всех трёх деревьях: стол, панель, бургер", () => {
  const tour = TOURS.find((item) => item.id === "account-switcher-2026-09");
  assert.ok(tour);
  const desktop = stepsFor(tour, { layout: "desktop", present: () => false });
  const tabbar = stepsFor(tour, { layout: "phone", present: (n) => n === "nav-more" });
  const burger = stepsFor(tour, { layout: "phone", present: (n) => n === "menu-open" });
  for (const [name, steps] of [
    ["стол", desktop],
    ["панель", tabbar],
    ["бургер", burger],
  ]) {
    assert.ok(steps.length >= 3, `${name}: ${steps.length} шагов`);
    assert.ok(
      steps.some((s) => s.target === "logout"),
      `${name}: нет шага про «Выйти»`,
    );
  }
});

test("лента «Что нового» отбирается по кабинету и идёт новыми сверху", () => {
  const entries = [
    { date: "2026-09-01", audience: ["company"], title: "a", body: "b" },
    { date: "2026-09-25", audience: ["company", "expert"], title: "c", body: "d" },
    { date: "2026-09-10", audience: ["master"], title: "e", body: "f" },
  ];
  assert.deepEqual(
    changelogFor("company", entries).map((e) => e.title),
    ["c", "a"],
  );
  assert.deepEqual(
    changelogFor("master", entries).map((e) => e.title),
    ["e"],
  );
  assert.deepEqual(changelogFor("admin", entries), []);
});

test("комплектация: подсказка и запись только тем, кому раздел открыт", () => {
  const now = new Date("2026-11-08T10:00:00Z");
  const pick = (audience, features) =>
    pendingTours(TOURS, { audience, path: "/products", now, settled: new Set(), features }).map((tour) => tour.id);

  // Пилот на проде: компании без доступа о разделе не рассказываем.
  assert.ok(!pick("company", { procurement: false }).includes("procurement-company-2026-11"));
  assert.ok(!pick("company", undefined).includes("procurement-company-2026-11"));
  assert.ok(pick("company", { procurement: true }).includes("procurement-company-2026-11"));
  assert.ok(pick("expert", { procurement: true }).includes("procurement-expert-2026-11"));
  // У мастера и админа раздела нет вовсе.
  assert.ok(!pick("master", { procurement: true }).some((id) => id.startsWith("procurement-")));
  assert.ok(!pick("admin", { procurement: true }).some((id) => id.startsWith("procurement-")));

  const titles = (features) => changelogFor("company", undefined, features).map((entry) => entry.tour);
  assert.ok(!titles({}).includes("procurement-company-2026-11"));
  assert.ok(titles({ procurement: true }).includes("procurement-company-2026-11"));
});
