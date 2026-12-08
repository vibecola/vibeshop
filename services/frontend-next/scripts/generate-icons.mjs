#!/usr/bin/env node
/**
 * Собрать карту SVG-контуров под иконки, реально используемые в компоненте Icon.
 *
 *     npm run icons:generate   # пересобрать src/components/icons/paths.generated.ts
 *     npm run icons:check      # проверить, что файл не отстал от исходников
 *
 * Зачем не шрифт. Имя иконки в шрифтовом варианте лежит в разметке текстом
 * (`<span class="material-symbols-outlined">download</span>`), а значок рисует
 * лигатура. Не доехал шрифт — через таймаут font-display на экране слово
 * `download`; перевела страницу гуглопереводчик — то же самое. У инлайнового
 * SVG имени в разметке нет вовсе: приезжает геометрия вместе с документом.
 *
 * Откуда контуры. Пакет @material-symbols/svg-400 — официальная выгрузка того
 * же набора, из которого собран шрифт. Не material-symbols-400.ttf из
 * services/frontend: шрифт это производная от этих SVG, идти из него обратно
 * значит писать свою геометрию (флип оси Y, unitsPerEm, fill-rule), а ошибки в
 * ней выглядят не как падение сборки, а как чуть кривая иконка. Плюс тот
 * каталог — последняя нитка к старой половине фронта, и он уедет.
 *
 * Пакет намеренно НЕ в package.json: он весит 13 МБ на 7798 файлов, а Dockerfile
 * делает `npm ci` без --omit=dev, то есть devDependency осела бы в слое deps
 * каждой сборки. Скрипт ставит его по требованию во временный каталог ОС, а
 * артефактом и источником правды для рантайма служит закоммиченный
 * paths.generated.ts. Поэтому --check работает офлайн: он сверяет исходники с
 * файлом и не трогает пакет.
 */

import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

/** Версия закреплена точно: перерисовка значка в апстриме должна приезжать
 *  бампом здесь и быть видной в дифе, а не молча со свежим npm-кэшем. */
const PACKAGE = "@material-symbols/svg-400";
const VERSION = "0.46.0";
/** outlined без -fill: тот же стиль, что рисовал шрифт. */
const STYLE = "outlined";

/**
 * Кэш пакета намеренно вне дерева проекта. Внутри (node_modules/.cache) он
 * добавляет 20 тысяч файлов в каталог, за которым следят вотчер дев-сервера,
 * индексатор редактора и антивирус, — и каталог оказывался занят настолько,
 * что его нельзя было даже переименовать при живом `next dev`.
 */
const CACHE = path.join(os.tmpdir(), "buildshop-material-symbols");
const OUT = path.join(ROOT, "src/components/icons/paths.generated.ts");
const SRC = path.join(ROOT, "src");

/**
 * Имена, которые статически из кода не вычитать: они приходят из данных. У
 * категорий каталога в mydb есть поле icon, которое админ заполняет руками, и
 * выбор категории в карточке товара рисует его SVG. Список тот же, что
 * DB_ICONS в tools/subset_material_symbols.py. Имя, которого здесь нет, не
 * ломает экран: CategoryPicker через isIconName рисует вместо него category.
 */
const EXTRA = ["handyman"];

// --- сбор имён из исходников ------------------------------------------------

/**
 * Файл участвует в сборе, только если он подключил систему иконок. Так в карту
 * не попадают имена из кабинета, заказов и админки — там ещё шрифт, и их
 * контуры были бы мёртвым весом в бандле.
 *
 * FontIcons — исключение, и именно поэтому здесь оговорка. Он лежит в том же
 * каталоге, но относится к шрифтовой ветке: preload сабсета и вывод из
 * перевода. Его импортируют CabinetShell и AdminShell, у которых в теле страниц
 * ещё лигатуры, — без оговорки генератор считал бы за подключение системы
 * иконок сам факт preload'а шрифта.
 *
 * Меню кабинета и админки — третий случай. Сайдбар (`CabinetChrome`) рисует
 * значки инлайновым SVG, а имена лежат в таблицах `CabinetNavItem[]` в трёх
 * оболочках, которые сами ничего из `components/icons` не импортируют. Без этой
 * ветки их контуры в карту не попали бы, а `icon: IconName` перестал бы
 * собираться — то есть тип поймал бы не опечатку, а собственный генератор.
 */
const USES_ICONS = /from\s+"[^"]*components\/icons(?!\/FontIcons)[^"]*"|<Icon[\s/>]|\bCabinetNavItem\b/;

/**
 * Юридические документы — исключение. Значок там записан лигатурой внутри
 * готовой строки HTML, и подменяет её на SVG уже inlineHtmlIcons на рендере.
 * Сами файлы система иконок не импортируют, но имена в карте им нужны — иначе
 * подменять будет нечем, и документ тихо останется на шрифте.
 */
const LEGAL = /[\\/]content[\\/]legal[\\/]/;
const LEGAL_PATTERN = /<span class="material-symbols-outlined"[^>]*>([a-z0-9_]+)<\/span>/g;

/**
 * Три вида записи, и все три в этом коде есть: `<Icon name="download" />`,
 * таблицы `icon: "photo_camera"` / `<ListItem icon="tune">` и выбор выражением
 * `<Icon name={open ? "close" : "menu"} />`. Третий стоил бы карте пропущенной
 * ветки: имя из невыбранной ветки не встречается больше нигде.
 *
 * Ключ во втором шаблоне — любое слово, кончающееся на `icon` (`icon`,
 * `placeholderIcon`), а не ровно `icon`. Дело не в удобстве: сузить ключ до
 * `placeholder` нельзя — под него попал бы `placeholder="45000"` у поля ввода,
 * и генератор пошёл бы искать контур с таким именем.
 *
 * Второй шаблон не видит объявления с типом — `let icon: IconName = "sync"`:
 * между ключом и строкой стоит аннотация. Отсюда четвёртый. Пропуск здесь
 * выглядит как ошибка типа в файле, который правили не сейчас: значение по
 * умолчанию присвоено один раз, а перезаписи ниже собрались все.
 */
const PATTERNS = [
  /<Icon\b[^>]*?\bname="([a-z0-9_]+)"/g,
  /\b\w*[iI]con\s*[:=]\s*"([a-z0-9_]+)"/g,
  /<Icon\b[^>]*?\bname=\{([^}]*)\}/g,
  /\b\w*[iI]con\s*:\s*IconName\s*=\s*"([a-z0-9_]+)"/g,
];

function* walk(dir) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) yield* walk(full);
    else if (/\.(ts|tsx)$/.test(entry.name)) yield full;
  }
}

function collectNames() {
  const names = new Set(EXTRA);
  for (const file of walk(SRC)) {
    if (file === OUT) continue;
    const text = fs.readFileSync(file, "utf8");
    if (LEGAL.test(file)) {
      for (const match of text.matchAll(LEGAL_PATTERN)) names.add(match[1]);
      continue;
    }
    if (!USES_ICONS.test(text)) continue;
    for (const pattern of PATTERNS) {
      for (const match of text.matchAll(pattern)) {
        // У выражения в фигурных скобках берём все строковые литералы: обе
        // ветки тернара, все варианты словаря. Кроме того, с чем сравнивают:
        // в `owner.kind === "actor" ? "category" : "groups"` значок — ветки,
        // а «actor» — значение поля, и контура с таким именем нет.
        if (match[0].includes("={")) {
          for (const literal of match[1].matchAll(/(?<![!=]==\s*)"([a-z0-9_]+)"/g)) {
            names.add(literal[1]);
          }
        } else {
          names.add(match[1]);
        }
      }
    }
  }
  return [...names].sort();
}

// --- чтение пакета ----------------------------------------------------------

function ensurePackage() {
  const dir = path.join(CACHE, "node_modules", PACKAGE);
  const installed = path.join(dir, "package.json");
  if (fs.existsSync(installed) && JSON.parse(fs.readFileSync(installed, "utf8")).version === VERSION) {
    verify(dir);
    return dir;
  }
  fs.mkdirSync(CACHE, { recursive: true });
  process.stderr.write(`Ставлю ${PACKAGE}@${VERSION} в ${CACHE} (13 МБ, около минуты)...\n`);
  // npm.cmd напрямую, а не через shell: с shell аргументы склеиваются строкой
  // без экранирования, и node справедливо ругается депрекацией.
  const npm = process.platform === "win32" ? "npm.cmd" : "npm";
  execFileSync(npm, ["i", "--no-save", "--no-audit", "--no-fund", "--prefix", CACHE, `${PACKAGE}@${VERSION}`], {
    stdio: ["ignore", "ignore", "inherit"],
  });
  verify(dir);
  return dir;
}

/**
 * Оборванная распаковка выглядит как обычная установка: package.json на месте,
 * версия та, а хвост каталога по алфавиту отсутствует. Так и попалось —
 * «нет иконки auto_awesome» на 7346 файлах вместо 7798, и полчаса ушло на
 * поиск переименования, которого не было.
 */
function verify(dir) {
  const count = fs.readdirSync(path.join(dir, STYLE)).length;
  if (count < 7000) {
    throw new Error(
      `В ${PACKAGE}@${VERSION} распаковано ${count} файлов ${STYLE} — установка оборвана. ` +
        `Удалите ${CACHE} и повторите.`,
    );
  }
}

/**
 * В файле пакета один <path> без атрибута fill и viewBox="0 -960 960 960" —
 * та же система координат, что у глифа в шрифте. Берём только d: остальное
 * ставит компонент, одинаково для всех иконок.
 */
function readPath(dir, name) {
  const file = path.join(dir, STYLE, `${name}.svg`);
  if (!fs.existsSync(file)) {
    throw new Error(`Нет иконки "${name}" в ${PACKAGE}@${VERSION} (${STYLE}). Опечатка в имени?`);
  }
  const svg = fs.readFileSync(file, "utf8");
  const viewBox = svg.match(/viewBox="([^"]+)"/)?.[1];
  if (viewBox !== "0 -960 960 960") {
    throw new Error(`У "${name}" неожиданный viewBox "${viewBox}" — компонент рисует с общим 0 -960 960 960`);
  }
  const paths = [...svg.matchAll(/<path[^>]*\bd="([^"]+)"/g)].map((m) => m[1]);
  if (paths.length !== 1) {
    throw new Error(`У "${name}" ${paths.length} контуров — компонент рисует один <path>`);
  }
  return paths[0];
}

// --- генерация --------------------------------------------------------------

const HEADER_VERSION = /@source-version (\S+)/;

function render(names, dir) {
  const rows = names.map((name) => `  ${name}: ${JSON.stringify(readPath(dir, name))},`).join("\n");
  const kb = Math.round(rows.length / 1024);
  return `// СГЕНЕРИРОВАНО scripts/generate-icons.mjs — руками не править.
// Пересобрать: npm run icons:generate
//
// Контуры взяты из ${PACKAGE}@${VERSION}, стиль ${STYLE}. Версия записана здесь
// намеренно: перерисовка значка в апстриме должна быть видна в дифе.
// @source-version ${VERSION}
//
// Карта одна на все иконки, а не экспорт на каждую. Экспорт на иконку дал бы
// tree-shaking, но тогда компонент принимал бы контур, а не имя, и опечатка в
// имени перестала бы быть ошибкой типов. ${names.length} контуров это ~${kb} КБ в общем
// чанке против 93 КБ шрифта отдельным запросом, и чанк кэшируется на весь сайт.

export const ICON_PATHS = {
${rows}
} as const;

export type IconName = keyof typeof ICON_PATHS;
`;
}

// --- точка входа ------------------------------------------------------------

const check = process.argv.includes("--check");
const names = collectNames();

if (check) {
  if (!fs.existsSync(OUT)) {
    console.error("Нет src/components/icons/paths.generated.ts. Запустите: npm run icons:generate");
    process.exit(1);
  }
  const current = fs.readFileSync(OUT, "utf8");
  const version = current.match(HEADER_VERSION)?.[1];
  const have = [...current.matchAll(/^ {2}([a-z0-9_]+): "/gm)].map((m) => m[1]);

  const missing = names.filter((n) => !have.includes(n));
  const extra = have.filter((n) => !names.includes(n));
  const problems = [];
  if (version !== VERSION) problems.push(`файл собран из версии ${version}, скрипт закрепляет ${VERSION}`);
  if (missing.length) problems.push(`в коде есть, в карте нет: ${missing.join(", ")}`);
  if (extra.length) problems.push(`в карте есть, в коде не используется: ${extra.join(", ")}`);

  if (problems.length) {
    console.error(`paths.generated.ts отстал от исходников:\n  ${problems.join("\n  ")}`);
    console.error("Пересобрать: npm run icons:generate");
    process.exit(1);
  }
  console.log(`Карта иконок актуальна: ${names.length} шт., ${PACKAGE}@${VERSION}.`);
} else {
  const dir = ensurePackage();
  fs.writeFileSync(OUT, render(names, dir), "utf8");
  console.log(`src/components/icons/paths.generated.ts: ${names.length} иконок из ${PACKAGE}@${VERSION}.`);
}
