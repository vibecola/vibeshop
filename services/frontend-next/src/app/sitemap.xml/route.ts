import { currentSitemap } from "@/lib/sitemap";

/**
 * sitemap.xml — порт services/frontend/routers/seo.py. Сборка и кэш — в
 * `lib/sitemap.ts`, прогрев после старта — в `instrumentation.ts`.
 *
 * Роут-хендлер, а не конвенция `sitemap.ts`, как и у robots.txt.
 *
 * **Карта не пререндерится, и это главное.** С `revalidate` Next собирал её
 * при `next build`, где api-server нет: в образ ложилась карта из одних
 * страниц `public-pages.ts`, и после каждого деплоя час, до первого запроса
 * после истечения, краулер получал её вместо тысяч адресов. Яндекс так и
 * записал себе 9 адресов 20 сентября 2026. Поэтому `force-dynamic`, а свежесть
 * держит кэш модуля.
 */
export const dynamic = "force-dynamic";

/**
 * Сколько ждать холодную сборку. С запасом меньше таймаута nginx (30 с): не
 * успели — честный 503 с `Retry-After`, а не 504 с обрывом соединения. Сборка
 * при этом не бросается и докладывает карту в кэш для следующего запроса.
 */
const COLD_WAIT_MS = 20_000;

export async function GET() {
  const map = await currentSitemap(COLD_WAIT_MS);
  if (!map) {
    return new Response("", {
      status: 503,
      headers: { "Retry-After": "60", "Cache-Control": "no-store" },
    });
  }
  return new Response(map.body, {
    status: 200,
    headers: {
      "Content-Type": "application/xml; charset=utf-8",
      // Неполную карту не держит и краулер: иначе он запомнит её на час сам.
      "Cache-Control": map.complete ? "public, max-age=3600" : "no-store",
    },
  });
}
