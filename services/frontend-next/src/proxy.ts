import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

import { PUBLIC_PAGES, PUBLIC_PREFIXES } from "@/lib/public-pages";

/**
 * `X-Robots-Tag` на всё, что не входит в публичную поверхность.
 *
 * Порт `mark_noindex` из `services/frontend/main.py`. Правило там было
 * отрицательным — «непублично всё, кроме перечисленного», — и переносить его
 * положительным списком в `headers()` не вышло: тридцать с лишним адресов
 * админки, десяток кабинетных, и каждая новая страница закрыта ровно до тех
 * пор, пока кто-нибудь не вспомнит дописать строку. Забытая строка ничем себя
 * не выдаёт: страница работает, заголовка на ней нет. Так и потерялся
 * `/admin/typesense/reindex`, пока список вёлся руками.
 *
 * Поэтому владелец заголовка один и он здесь, а список публичного один и он в
 * `public-pages.ts` — тот же, из которого собираются `sitemap.xml` и
 * `robots.txt`. Разойтись им теперь негде: страница, выпавшая из карты сайта,
 * тем же движением закрывается от индексации.
 *
 * Почему middleware, а не `headers()`: `redirects()` в `next.config.ts`
 * срабатывает РАНЬШЕ `headers()`, и заголовок не доезжает до ответа-редиректа
 * вовсе. А редиректы здесь как раз непубличные — `/admin`, `/company`,
 * `/main-beta`, легаси-адреса кабинета мастера. Middleware стоит перед ними и
 * успевает.
 */

/**
 * Публичное поимённо.
 *
 * `PUBLIC_PAGES` — страницы, которые лежат в карте сайта. Рядом четыре
 * файла SEO и значок: они не страницы, но закрывать их от краулера незачем, и
 * `mark_noindex` их тоже пропускал.
 */
const INDEXABLE_EXACT: ReadonlySet<string> = new Set([
  ...Object.keys(PUBLIC_PAGES),
  "/robots.txt",
  "/sitemap.xml",
  "/llms.txt",
  "/llms-full.txt",
  "/favicon.ico",
]);

/**
 * Публичные разделы и статика.
 *
 * Разделы (`PUBLIC_PREFIXES`, сейчас это статьи и товары) приходят из того же
 * `public-pages.ts`, что и страницы: у раздела столько адресов, сколько записей,
 * и перечислить их поимённо нельзя.
 *
 * Статику — шрифты, иконки и картинки — раздаёт nginx из тома, до Next такой
 * запрос в проде не доходит, но в деве доходит через рерайт, и правило здесь
 * ради того, чтобы дев отвечал так же, как прод. `/_next/` в этот список не
 * входит и не нуждается: он снят матчером ниже, и картинки, прошедшие через
 * оптимизатор, остаются открытыми для поиска по картинкам ровно как `/static/`.
 */
const INDEXABLE_PREFIXES: readonly string[] = [...PUBLIC_PREFIXES, "/static/"];

export function proxy(request: NextRequest) {
  const response = NextResponse.next();
  const path = request.nextUrl.pathname;

  const indexable =
    INDEXABLE_EXACT.has(path) ||
    INDEXABLE_PREFIXES.some((prefix) => path.startsWith(prefix));

  if (!indexable) {
    response.headers.set("X-Robots-Tag", "noindex, nofollow");
  }

  return response;
}

export const config = {
  // Всё, кроме внутренних путей сборки. Их краулер не запрашивает, а гонять
  // через middleware каждый чанк — плата ни за что.
  matcher: ["/((?!_next/).*)"],
};
