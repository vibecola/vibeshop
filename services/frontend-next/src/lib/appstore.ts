/**
 * Редиректы в магазины приложений с сохранением UTM-меток.
 *
 * Порт services/frontend/routers/appstore.py. Все кнопки «Скачать» на сайте
 * ведут не в магазин напрямую, а на /get, /get/ios или /get/android с
 * UTM-метками: сначала клик проходит через нас, потом происходит редирект.
 * Роут пробрасывает метки в магазин в его собственном формате (Google Play —
 * `referrer=`, App Store — `ct=`/`pt=`) и best-effort шлёт событие в Umami:
 * сам редирект JS выполнить не успевает, до трекера на странице дело не
 * доходит.
 *
 * Именно 302, а не 301: адрес магазина и набор меток меняются, а 301 браузеры
 * кэшируют навсегда.
 */
import { UMAMI_SCRIPT_URL, UMAMI_WEBSITE_ID } from "@/lib/env";
import { visitorIp } from "@/lib/visitor-ip";

// У Apple нет UTM: кампания задаётся парой pt (provider token аккаунта) и ct
// (кампания в App Store Connect → App Analytics → Campaigns). Значения
// фиксированные — ct должен совпадать с уже заведённой там кампанией, иначе
// установки в отчёт не попадут, поэтому utm-метки сюда не подставляем.
export const APP_STORE_URL =
  "https://apps.apple.com/app/apple-store/id6761910488" +
  "?pt=128759944&ct=website_download&mt=8";
export const GOOGLE_PLAY_URL =
  "https://play.google.com/store/apps/details?id=com.blagoustroy.app";

const UTM_KEYS = [
  "utm_source",
  "utm_medium",
  "utm_campaign",
  "utm_content",
  "utm_term",
  "utm_id",
] as const;
const UTM_VALUE_MAX_LEN = 100;
const UMAMI_TIMEOUT_MS = 1500;

/** Взять из запроса только utm_*-параметры, всё остальное отбросить. */
export function collectUtm(url: URL): Record<string, string> {
  const utm: Record<string, string> = {};
  for (const key of UTM_KEYS) {
    const value = (url.searchParams.get(key) ?? "").trim();
    if (value) utm[key] = value.slice(0, UTM_VALUE_MAX_LEN);
  }
  return utm;
}

/**
 * Play отдаёт метки приложению через Install Referrer API.
 *
 * Referrer — это одна строка в формате query, поэтому utm-набор кодируется
 * целиком и кладётся в единственный параметр.
 */
export function googlePlayUrl(utm: Record<string, string>): string {
  const inner = new URLSearchParams(utm).toString();
  if (!inner) return GOOGLE_PLAY_URL;
  return `${GOOGLE_PLAY_URL}&${new URLSearchParams({ referrer: inner }).toString()}`;
}

/** Адрес /api/send того же Umami, чей script.js подключён в разметке. */
function umamiSendUrl(): string {
  const override = process.env.UMAMI_SEND_URL;
  if (override) return override;
  if (!UMAMI_SCRIPT_URL) return "";
  try {
    const parts = new URL(UMAMI_SCRIPT_URL);
    return `${parts.origin}/api/send`;
  } catch {
    return "";
  }
}

export type Platform = "ios" | "android" | "desktop";

/**
 * Событие в Umami. Аналитика не должна ломать редирект — глушим всё.
 *
 * Ждём отправку, а не отпускаем промис: обработчик роута завершается вместе с
 * ответом, и незавершённый fetch в serverless-среде просто обрывается. Полторы
 * секунды таймаута — верхняя граница задержки редиректа, она же стоит в
 * питоновской версии.
 */
export async function trackClick(
  request: Request,
  platform: Platform,
  utm: Record<string, string>,
): Promise<void> {
  const sendUrl = umamiSendUrl();
  if (!sendUrl || !UMAMI_WEBSITE_ID) return;

  const url = new URL(request.url);
  const ip = visitorIp(request.headers);
  const payload = {
    website: UMAMI_WEBSITE_ID,
    ...(ip ? { ip } : {}),
    hostname: url.hostname,
    url: url.search ? `${url.pathname}${url.search}` : url.pathname,
    referrer: request.headers.get("referer") ?? "",
    name: "app-download-click",
    data: { platform, ...utm },
  };

  try {
    await fetch(sendUrl, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        // Без User-Agent Umami отвечает 400 и событие теряется.
        "User-Agent":
          request.headers.get("user-agent") || "BuildShop-Redirect/1.0",
        ...(request.headers.get("x-forwarded-for")
          ? { "X-Forwarded-For": request.headers.get("x-forwarded-for")! }
          : {}),
      },
      body: JSON.stringify({ type: "event", payload }),
      signal: AbortSignal.timeout(UMAMI_TIMEOUT_MS),
      cache: "no-store",
    });
  } catch {
    // Трекер недоступен или отвечает медленно — редирект это не отменяет.
  }
}

/** 302 без кэша: смена ссылки или меток должна применяться сразу. */
export function storeRedirect(url: string): Response {
  return new Response(null, {
    status: 302,
    headers: { Location: url, "Cache-Control": "no-store" },
  });
}

/**
 * «Скачать приложение» с публичной страницы: `/get` сам разведёт платформу по
 * User-Agent. `content` — место кнопки, по нему в отчёте видно, какая кнопка
 * привела установку.
 *
 * Не короткая ссылка `/a/` или `/p/`: переход по ссылке своего же домена ОС в
 * приложение не отдаёт, а короткая ссылка на сайте переадресует обратно на ту
 * же страницу. Кнопка вела бы по кругу.
 */
export function installHref(content: string): string {
  const params = new URLSearchParams({
    utm_source: "site",
    utm_medium: "web",
    utm_campaign: "app_install",
    utm_content: content,
  });
  return `/get?${params.toString()}`;
}

export function isIos(userAgent: string): boolean {
  return /iPhone|iPad|iPod/.test(userAgent);
}
