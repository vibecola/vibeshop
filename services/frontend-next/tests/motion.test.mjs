import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

/**
 * Шкала движения не расползается обратно по экранам.
 *
 * Проверка герметичная и нужна ровно потому, что расползание не видно глазом:
 * лишние 20 мс и своя кривая на одном экране выглядят нормально, а рядом с
 * соседним экраном — как два разных интерфейса. До появления шкалы в кабинете
 * жили шесть длительностей и шесть кривых, из которых две были одной и той же,
 * записанной по-разному.
 */

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const SRC = join(ROOT, "src");
const GLOBALS = join(SRC, "app", "globals.css");

/** Имена шкалы и числа, которые обязаны за ними стоять. */
const DURATIONS = ["fast", "base", "slow", "drift"];
const EASINGS = ["settle", "sheet"];

/**
 * Файлы, которым сырые значения разрешены. Список короткий намеренно: каждая
 * строка здесь — дырка в проверке, и у неё обязана быть причина.
 */
const EXEMPT = {
  // Объявление самой шкалы: где-то значения обязаны стоять числами.
  "src/app/globals.css": "здесь шкала и объявлена",
  // Критические стили, которые уезжают в документ строкой и обязаны работать
  // ДО того, как загрузится globals.css. Взять `var()` в этот момент неоткуда:
  // неизвестная переменная делает всё объявление недействительным, и заставка
  // осталась бы без анимации, а баннер — без выезда.
  "src/components/site/PwaSplash.tsx": "критический стиль до загрузки CSS",
  "src/components/site/CookieConsent.tsx": "критический стиль до загрузки CSS",
  // Публичная главная. Длительность её карусели связана с числом в
  // `PhoneSlider` (страховка на случай, если `transitionend` не придёт), и
  // перевод на шкалу двигал бы обе стороны сразу. Кабинета это не касается.
  "src/app/(public)/home.css": "тайминги слайдера связаны с JS-страховкой",
};

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) walk(full, out);
    else if (/\.(tsx?|css)$/.test(name)) out.push(full);
  }
  return out;
}

const FILES = walk(SRC).map((full) => ({
  path: relative(ROOT, full).split("\\").join("/"),
  text: readFileSync(full, "utf8"),
}));

const CHECKED = FILES.filter((f) => !(f.path in EXEMPT));

test("шкала объявлена одним местом и целиком", () => {
  const css = readFileSync(GLOBALS, "utf8");

  for (const name of DURATIONS) {
    assert.match(css, new RegExp(`--duration-${name}:\\s*\\d+ms;`), `--duration-${name}`);
    // Namespace `--duration-*` у Tailwind нет: `duration-*` принимает только
    // числа. Без утилиты имя есть в переменной, но не в разметке.
    assert.match(
      css,
      new RegExp(`@utility duration-${name}\\s*\\{[^}]*var\\(--duration-${name}\\)`),
      `утилита duration-${name}`,
    );
  }
  for (const name of EASINGS) {
    assert.match(css, new RegExp(`--ease-${name}:\\s*cubic-bezier\\(`), `--ease-${name}`);
  }
});

test("запасные числа в lib/motion.ts совпадают со шкалой", () => {
  // Единственное место, где длительности записаны дважды. Второй записи не
  // избежать: она нужна на кадр, в котором стилей ещё нет. Значит, за ней
  // следит проверка.
  const css = readFileSync(GLOBALS, "utf8");
  const ts = readFileSync(join(SRC, "lib", "motion.ts"), "utf8");

  for (const name of DURATIONS) {
    const inCss = css.match(new RegExp(`--duration-${name}:\\s*(\\d+)ms;`));
    const inTs = ts.match(new RegExp(`\\b${name}:\\s*(\\d+),`));
    assert.ok(inCss && inTs, `${name}: не нашлось в одном из файлов`);
    assert.equal(
      inTs[1],
      inCss[1],
      `${name}: ${inTs[1]} в motion.ts против ${inCss[1]} в globals.css`,
    );
  }
});

test("экраны берут длительность и кривую из шкалы, а не своим числом", () => {
  const offenders = [];
  for (const { path, text } of CHECKED) {
    for (const [re, what] of [
      [/duration-\[[^\]]*\]/g, "своя длительность"],
      [/\bduration-\d+\b/g, "длительность числом"],
      [/ease-\[[^\]]*\]/g, "своя кривая"],
      [/cubic-bezier\(/g, "кривая значением"],
    ]) {
      for (const hit of text.match(re) ?? []) offenders.push(`${path}: ${what} — ${hit}`);
    }
  }
  assert.deepEqual(offenders, []);
});

test("в CSS кабинета у переходов нет своих секунд", () => {
  const offenders = [];
  for (const { path, text } of CHECKED) {
    if (!path.endsWith(".css")) continue;
    // Ключевые кадры проверка не трогает: вспышка обновлённой строки заказа и
    // вращение спиннера — не переход интерфейса, шкала им ничего не должна.
    for (const decl of text.match(/transition[^;{}]*;/g) ?? []) {
      for (const hit of decl.match(/[\d.]+m?s(?![\w-])/g) ?? []) {
        offenders.push(`${path}: ${hit} в «${decl.replace(/\s+/g, " ")}»`);
      }
    }
  }
  assert.deepEqual(offenders, []);
});

test("«меньше движения» спрашивают в одном месте", () => {
  const css = readFileSync(GLOBALS, "utf8");
  assert.match(css, /@media \(prefers-reduced-motion: reduce\)/);
  // 0.01ms, а не 0: при нулевой длительности `transitionend` не приходит
  // вовсе, и код, который его ждёт, встаёт навсегда.
  assert.match(css, /transition-duration: 0\.01ms !important;/);
  // `!important` достаёт до переходов, выставленных из JS в `style.transition`
  // (доводка шторки). Без него политика мимо них проходит.
  assert.match(css, /animation-duration: 0\.01ms !important;/);

  const offenders = [];
  for (const { path, text } of CHECKED) {
    if (path === "src/lib/motion.ts") continue;
    // Утилита `motion-reduce:` больше не нужна: политика одна на документ, и
    // приписка на элементе означала бы, что у неё есть исключения.
    for (const hit of text.match(/motion-reduce:[a-z-]+/g) ?? []) {
      offenders.push(`${path}: ${hit}`);
    }
    // Свой медиазапрос — это второе мнение о том, кто просил о покое.
    // Упоминания в комментариях (без двоеточия) проверку не трогают.
    for (const hit of text.match(/prefers-reduced-motion:/g) ?? []) {
      offenders.push(`${path}: свой запрос «${hit}» вместо lib/motion.ts`);
    }
  }
  assert.deepEqual(offenders, []);
});

test("вибро-такты берут из lib/haptics.ts", () => {
  // Проверка живёт здесь, а не в своём файле, потому что это вторая шкала того
  // же отклика: она подчиняется тому же `prefers-reduced-motion`, что и
  // переходы, и правило у неё одно с ними — числа стоят в шкале, а не в
  // обработчике. Разойтись ей ещё легче, чем длительности: лишние 8 мс на
  // одном экране не видно даже на ревью, такт слышит палец.
  const offenders = [];
  for (const { path, text } of FILES) {
    if (path === "src/lib/haptics.ts") continue;
    if (/navigator\.vibrate/.test(text)) {
      offenders.push(`${path}: свой вызов вибрации вместо haptic() из lib/haptics.ts`);
    }
  }
  assert.deepEqual(offenders, []);
});

test("список исключений не оторвался от файлов", () => {
  // Переименовали файл — исключение молча перестаёт указывать на что-либо, а
  // дырка в проверке остаётся открытой в никуда.
  for (const path of Object.keys(EXEMPT)) {
    assert.ok(
      FILES.some((f) => f.path === path),
      `${path} в списке исключений, но такого файла нет`,
    );
  }
});
