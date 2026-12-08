import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

/**
 * Индексируется ровно публичная поверхность и ничего кроме.
 *
 * Проверка герметичная и нужна ровно потому, что промах не виден: страница
 * работает, а заголовка на ней нет, и узнают об этом по чужому запросу в
 * выдаче через месяц. Так и потерялся `/admin/typesense/reindex`, пока список
 * непубличных путей вёлся руками в `next.config.ts`.
 *
 * Барьеров два, и они разной природы. `Disallow` в robots.txt запрещает
 * читать; `X-Robots-Tag` запрещает индексировать прочитанное. Один без другого
 * дырявый: закрытую от чтения страницу краулер всё равно может показать в
 * выдаче по одному URL, а noindex на ней он при этом не увидит. Поэтому оба
 * собираются из одного списка — `src/lib/public-pages.ts`.
 */

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = (...parts) => readFileSync(join(ROOT, ...parts), "utf8");

const PUBLIC_PAGES_SRC = read("src", "lib", "public-pages.ts");
const MIDDLEWARE_SRC = read("src", "proxy.ts");
const NEXT_CONFIG_SRC = read("next.config.ts");

/** Достаёт строковые литералы из объявления между `начало` и первым `];`/`};`. */
function literals(source, opening, closing) {
  const from = source.indexOf(opening);
  assert.notEqual(from, -1, `не нашёл объявление ${opening.trim()}`);
  const to = source.indexOf(closing, from);
  assert.notEqual(to, -1, `не нашёл конец объявления ${opening.trim()}`);
  const body = source.slice(from + opening.length, to);
  // Строки в комментариях внутри блока не считаются: они там объясняют, а не
  // объявляют. Комментарии в этих файлах развёрнутые, и без чистки в список
  // попали бы упомянутые в них адреса.
  const code = body.replace(/\/\/.*$/gm, "");
  return [...code.matchAll(/"([^"]*)"/g)].map(([, value]) => value);
}

const PUBLIC_PAGES = literals(
  PUBLIC_PAGES_SRC,
  "export const PUBLIC_PAGES: Record<string, string> = {",
  "};",
).filter((value) => value.startsWith("/"));

const DISALLOWED = literals(
  PUBLIC_PAGES_SRC,
  "export const DISALLOWED = [",
  "];",
);

const PUBLIC_PREFIXES = literals(
  PUBLIC_PAGES_SRC,
  "export const PUBLIC_PREFIXES = [",
  "]",
);

const INDEXABLE_EXACT = literals(
  MIDDLEWARE_SRC,
  "const INDEXABLE_EXACT: ReadonlySet<string> = new Set([",
  "]);",
);

const INDEXABLE_PREFIXES = literals(
  MIDDLEWARE_SRC,
  "const INDEXABLE_PREFIXES: readonly string[] = [",
  "];",
);

const ROBOTS_SRC = read("src", "app", "robots.txt", "route.ts");

/** Файлы SEO и значок: не страницы, но и закрывать их не за что. */
const SEO_FILES = ["/robots.txt", "/sitemap.xml", "/llms.txt", "/llms-full.txt", "/favicon.ico"];

/** Совпадение по правилам robots.txt: префикс, слеш на конце — поддерево. */
function disallows(path) {
  return DISALLOWED.some((rule) => path === rule || path.startsWith(rule));
}

test("списков публичного два и они не спорят", () => {
  assert.ok(PUBLIC_PAGES.length >= 5, "публичная поверхность подозрительно пуста");
  for (const path of PUBLIC_PAGES) {
    assert.ok(
      !disallows(path),
      `${path} лежит в карте сайта и одновременно закрыт Disallow: краулеру ` +
        `обещано одно, запрещено другое`,
    );
  }
});

test("middleware пускает в индекс ровно публичную поверхность", () => {
  // Спред `...Object.keys(PUBLIC_PAGES)` литералов не даёт, и это правильно:
  // список берётся из одного места. Здесь сверяется только добавка к нему.
  assert.ok(
    MIDDLEWARE_SRC.includes("...Object.keys(PUBLIC_PAGES)"),
    "middleware обязан брать публичные страницы из public-pages.ts, а не " +
      "перечислять их своим списком",
  );
  assert.deepEqual(
    INDEXABLE_EXACT,
    SEO_FILES,
    "сверх PUBLIC_PAGES middleware открывает не то, что ожидалось",
  );
});

test("публичные разделы открыты одним списком и не спорят с Disallow", () => {
  for (const prefix of PUBLIC_PREFIXES) {
    // Без слеша префикс открыл бы и соседей по имени (`/articlesX`), и корень
    // раздела, которого может не быть.
    assert.ok(prefix.startsWith("/") && prefix.endsWith("/"), `${prefix}: нужен слеш с двух сторон`);
    assert.ok(
      !disallows(prefix),
      `${prefix} открыт как публичный раздел и одновременно закрыт Disallow`,
    );
  }
  assert.ok(
    MIDDLEWARE_SRC.includes("...PUBLIC_PREFIXES"),
    "middleware обязан брать публичные разделы из public-pages.ts, а не " +
      "перечислять их своим списком",
  );
  assert.deepEqual(
    INDEXABLE_PREFIXES,
    ["/static/"],
    "сверх PUBLIC_PREFIXES middleware открывает по префиксу не то, что ожидалось",
  );
  assert.ok(
    ROBOTS_SRC.includes("PUBLIC_PREFIXES.map"),
    "robots.txt не разрешает публичные разделы: Allow для них собирается из того же списка",
  );
});

test("middleware смотрит на все пути, кроме внутренних путей сборки", () => {
  const matcher = MIDDLEWARE_SRC.match(/matcher:\s*\[([\s\S]*?)\]/);
  assert.ok(matcher, "у middleware нет matcher, значит он молчит везде");
  const patterns = [...matcher[1].matchAll(/"([^"]*)"/g)].map(([, v]) => v);
  assert.deepEqual(
    patterns,
    ["/((?!_next/).*)"],
    "matcher сузили: каждый снятый путь — это страница без X-Robots-Tag",
  );
});

/** Код без комментариев: упомянуть заголовок в объяснении можно, ставить нельзя. */
const NEXT_CONFIG_CODE = NEXT_CONFIG_SRC.replace(/\/\*[\s\S]*?\*\//g, "").replace(
  /\/\/.*$/gm,
  "",
);

test("владелец X-Robots-Tag один", () => {
  assert.ok(
    !NEXT_CONFIG_CODE.includes("X-Robots-Tag"),
    "X-Robots-Tag снова ставится и в next.config.ts: два владельца одного " +
      "заголовка расходятся молча, и разойдутся они в сторону открытой страницы",
  );
  assert.ok(
    MIDDLEWARE_SRC.includes("X-Robots-Tag"),
    "middleware перестал ставить X-Robots-Tag",
  );
});

test("редиректы закрыты robots.txt: заголовок до них не доходит", () => {
  // `redirects()` в Next срабатывает раньше и `headers()`, и middleware, так
  // что ответ-редирект не получает X-Robots-Tag ни от кого. Проверено живьём:
  // /admin, /company, /main-beta и легаси-адреса мастера отвечают 307/308 без
  // заголовка. Единственный барьер у них — Disallow, и он обязан их покрывать.
  const from = NEXT_CONFIG_SRC.indexOf("async redirects()");
  assert.notEqual(from, -1, "в next.config.ts не стало redirects()");
  const to = NEXT_CONFIG_SRC.indexOf("\n  },", from);
  const block = NEXT_CONFIG_SRC.slice(from, to);
  const sources = [...block.matchAll(/source:\s*"([^"]+)"/g)].map(([, v]) => v);

  assert.ok(sources.length > 0, "не разобрал ни одного редиректа");
  for (const source of sources) {
    // `:param` в шаблоне заменяем на образец сегмента: закрывает Disallow
    // префикс или нет, от значения параметра не зависит.
    const path = source.replace(/:[A-Za-z][A-Za-z0-9]*/g, "x");
    assert.ok(
      disallows(path),
      `${source} отвечает редиректом, заголовок до него не доходит, и в ` +
        `DISALLOWED его нет: адрес может осесть в выдаче`,
    );
  }
});
