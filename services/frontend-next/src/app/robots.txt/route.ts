import { SITE_ORIGIN } from "@/lib/env";
import { DISALLOWED, PUBLIC_PAGES, PUBLIC_PREFIXES } from "@/lib/public-pages";

/**
 * robots.txt — порт services/frontend/routers/seo.py.
 *
 * Роут-хендлер, а не конвенция `robots.ts`: у неё нет ни директивы `Host`, ни
 * `Allow: /$`, а оба здесь по делу — первая для Яндекса, вторая закрывает
 * ровно корень, не открывая всё дерево под ним.
 *
 * Именных секций для AI-краулеров (GPTBot, PerplexityBot, ClaudeBot и пр.)
 * здесь сознательно нет. Робот подчиняется ровно одной группе — самой
 * специфичной — и остальные игнорирует целиком, поэтому «User-agent: GPTBot /
 * Allow: /» не разрешал бы цитирование, а выводил бы бота из-под всех Disallow
 * блока `*` и открывал ему кабинеты. В `*` нет «Disallow: /», так что публичная
 * поверхность и без того открыта всем.
 */
export const dynamic = "force-static";

/** Параметры, которые не меняют страницу: метки кампаний и кликов. */
const CLEAN_PARAMS = [
  "utm_source&utm_medium&utm_campaign&utm_content&utm_term",
  "yclid&ysclid&gclid&fbclid",
];

export function GET() {
  const lines = [
    "User-agent: *",
    ...Object.keys(PUBLIC_PAGES).map(
      (path) => `Allow: ${path === "/" ? "/$" : path}`,
    ),
    ...PUBLIC_PREFIXES.map((prefix) => `Allow: ${prefix}`),
    ...DISALLOWED.map((path) => `Disallow: ${path}`),
    // Метки рекламы и рассылок Яндекс склеивает с адресом без них: иначе
    // `/?utm_source=…` — отдельная страница, дубль в «Исключённых» и обход
    // впустую. Директива межсекционная, Яндекс читает её в любой группе, так
    // что отдельная группа `User-agent: Yandex` с копией всех правил не нужна.
    // Google её не знает и пропускает. Метки калькуляторов
    // (`utm_source=ai_agent`) — те же utm_*.
    ...CLEAN_PARAMS.map((params) => `Clean-param: ${params}`),
    "",
    "# Обучающий-только краулер — блокируем (на цитирование не влияет)",
    "User-agent: CCBot",
    "Disallow: /",
    "",
    `Sitemap: ${SITE_ORIGIN}/sitemap.xml`,
    // Директива Яндекса — для RU-проекта не лишняя.
    `Host: ${SITE_ORIGIN.split("//", 2)[1] ?? SITE_ORIGIN}`,
    "",
  ];

  return new Response(lines.join("\n"), {
    headers: {
      "Content-Type": "text/plain; charset=utf-8",
      "Cache-Control": "public, max-age=3600",
    },
  });
}
