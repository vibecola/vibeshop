/**
 * Одна ссылка на оба магазина: платформа определяется по User-Agent.
 *
 * Десктоп отправляем на /download — там есть обе кнопки, и эта страница уже
 * живёт здесь же.
 */
import {
  APP_STORE_URL,
  collectUtm,
  googlePlayUrl,
  isIos,
  storeRedirect,
  trackClick,
} from "@/lib/appstore";

// Ответ зависит от User-Agent и query — кэшировать нечего, а пререндер выдал бы
// всем одну платформу.
export const dynamic = "force-dynamic";

export async function GET(request: Request) {
  const utm = collectUtm(new URL(request.url));
  const userAgent = request.headers.get("user-agent") ?? "";

  if (isIos(userAgent)) {
    await trackClick(request, "ios", utm);
    return storeRedirect(APP_STORE_URL);
  }
  if (userAgent.includes("Android")) {
    await trackClick(request, "android", utm);
    return storeRedirect(googlePlayUrl(utm));
  }

  await trackClick(request, "desktop", utm);
  const query = new URLSearchParams(utm).toString();
  return storeRedirect(query ? `/download?${query}` : "/download");
}
