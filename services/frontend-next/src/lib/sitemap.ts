import { SITE_ORIGIN } from "./env";
import { listPublicArticlePaths } from "./public-articles";
import { listPublicCategoryPaths } from "./public-categories";
import { PUBLIC_PAGES } from "./public-pages";
import { listPublicProductPaths } from "./public-products";

/**
 * Сборка `sitemap.xml` и её кэш. Отдаёт её `app/sitemap.xml/route.ts`, а
 * прогревает `instrumentation.ts` запросом к себе после старта сервера.
 *
 * Статьи, категории и товары приходят из поиска, поэтому карта собирается на
 * сервере и живёт в кэше модуля час, а не собирается один раз на сборку.
 *
 * **Неудача поиска не кэшируется.** Не ответил раздел — отдаём прошлую удачную
 * карту, а если её нет (первый запрос после запуска), то страницы без него, и
 * следующий запрос пробует снова. Запечь неудачу на час значило бы повторить
 * ту же дыру уже без деплоя.
 *
 * **Прогрев на старте.** Холодная сборка — сотня с лишним запросов к поиску,
 * и до декабря 2026 первый после выката запрос карты упирался в таймаут nginx
 * (30 с) и получал 504. Теперь страницы разделов идут параллельно
 * (`listPublicPaths`), сервер сам запрашивает карту, едва поднявшись, и
 * краулер приходит уже к готовой.
 *
 * **У статей и товаров нет `lastmod`, и это не пропуск.** В индексе поиска есть
 * только дата публикации, а запись правят и после неё. Дата публикации в поле
 * «последнее изменение» была бы враньём краулеру, а поймав на нём, он
 * перестаёт верить полю по всему сайту, включая честные даты страниц.
 */

export const SITEMAP_TTL_MS = 60 * 60 * 1000;

export type Sitemap = { body: string; builtAt: number; complete: boolean };

/** Последняя карта, в которой ответили все разделы. */
let lastGood: Sitemap | null = null;
/** Сборка в полёте: краулер, соседний запрос и прогрев не запускают по второй. */
let building: Promise<Sitemap | null> | null = null;

/** Собирает карту. `complete` — ответили все разделы, и её можно кэшировать. */
async function build(): Promise<Sitemap> {
  const pages = Object.entries(PUBLIC_PAGES).map(
    ([path, lastmod]) =>
      `<url><loc>${SITE_ORIGIN}${path}</loc><lastmod>${lastmod}</lastmod></url>`,
  );
  // Адреса собраны только из латиницы, цифр и дефиса (`public-url.ts`),
  // экранировать в них для XML нечего. Категории — перед товарами: краулер
  // читает карту сверху, а страница раздела ведёт к товарам сама.
  const [articles, categories, products] = await Promise.all([
    listPublicArticlePaths(),
    listPublicCategoryPaths(),
    listPublicProductPaths(),
  ]);
  const records = [...(articles ?? []), ...(categories ?? []), ...(products ?? [])].map(
    (path) => `<url><loc>${SITE_ORIGIN}${path}</loc></url>`,
  );

  const body =
    '<?xml version="1.0" encoding="UTF-8"?>' +
    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' +
    `${pages.join("")}${records.join("")}</urlset>`;
  return {
    body,
    builtAt: Date.now(),
    complete: articles !== null && categories !== null && products !== null,
  };
}

/** Пересобрать карту; удачную запомнить. Неудача оставляет прошлую на месте. */
export function refreshSitemap(): Promise<Sitemap | null> {
  building ??= build()
    .then((map) => {
      if (map.complete) lastGood = map;
      return lastGood ?? map;
    })
    .catch(() => lastGood)
    .finally(() => {
      building = null;
    });
  return building;
}

/**
 * Карта для ответа.
 *
 * Свежая — сразу. Устаревшая — тоже сразу, а пересборка идёт за спиной, как
 * ISR. Карты нет вовсе (холодный старт, прогрев ещё не закончил) — ждём сборку
 * не дольше `waitMs`: `null` значит «не успели», и роут отвечает 503 с
 * `Retry-After`, который поисковик понимает как «зайди позже», а не 504 от
 * nginx, похожий на поломку.
 */
export async function currentSitemap(waitMs: number): Promise<Sitemap | null> {
  if (lastGood) {
    if (Date.now() - lastGood.builtAt >= SITEMAP_TTL_MS) void refreshSitemap();
    return lastGood;
  }
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timeout = new Promise<null>((resolve) => {
    timer = setTimeout(() => resolve(null), waitMs);
  });
  try {
    return await Promise.race([refreshSitemap(), timeout]);
  } finally {
    clearTimeout(timer);
  }
}
