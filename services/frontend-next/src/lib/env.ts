/**
 * Конфигурация сервиса.
 *
 * Значений два, и они принципиально разные:
 *
 * - INTERNAL_API_BASE_URL — адрес api-server внутри docker-сети. По нему ходят
 *   серверные компоненты: TLS не нужен, наружу запрос не выходит, nginx не
 *   участвует. Тот же приём, что AUTH_API_BASE_URL у services/frontend.
 * - SITE_ORIGIN — публичный адрес сайта. Нужен для canonical, OG-картинок и
 *   JSON-LD: там обязаны стоять абсолютные адреса, по которым краулер реально
 *   постучится, а http://api-server:8000 снаружи не резолвится.
 *
 * Путать их дорого: положив внутренний адрес в canonical, страница уедет в
 * индекс с нерабочим URL.
 */

function required(name: string, value: string | undefined, fallback: string): string {
  const resolved = (value ?? "").trim() || fallback;
  return resolved.replace(/\/+$/, "");
}

export const INTERNAL_API_BASE_URL = required(
  "INTERNAL_API_BASE_URL",
  process.env.INTERNAL_API_BASE_URL,
  "http://127.0.0.1:8000",
);

// По умолчанию — дев-адрес сайта целиком, то есть nginx на 8002, а не порт
// самого Next: ссылки должны вести на тот origin, где живёт кука сессии,
// иначе переход по ним теряет вход.
export const SITE_ORIGIN = required(
  "SITE_ORIGIN",
  process.env.SITE_ORIGIN,
  "http://127.0.0.1:8002",
);

export const IS_DEV = process.env.NODE_ENV !== "production";

/**
 * Версия для `?v=` в ссылках на /static.
 *
 * Файлы лежат в общем томе frontend-static под неизменными именами, и nginx
 * решает по этой самой подписи, как их кэшировать: с `?v=` — год и
 * `immutable`, без неё — `no-cache` с ревалидацией на каждый визит. Значение
 * то же, что у services/frontend (там оно считается в globals.py): аргумент
 * сборки `ASSET_VERSION` из GIT_SHA, иначе — метка сборки образа.
 *
 * Пустой строкой в собранном образе быть не может — Dockerfile подставляет
 * отметку времени сборки. Раньше могла, и это стоило дорого: пустое значение
 * снимало подпись со всех ссылок разом, а nginx тогда отдавал /static
 * `immutable` на 30 дней независимо от неё, так что заменённая картинка не
 * доезжала до побывавшего на сайте посетителя целый месяц.
 *
 * Считать здесь что-то своё — например, случайное число на рендер — нельзя:
 * оно сбрасывало бы кэш статики у всех при каждом запросе.
 */
export const ASSET_VERSION = (process.env.ASSET_VERSION ?? "").trim();

/** `?v=…` для ссылки на статику, либо пустая строка. */
export function assetQuery(): string {
  return ASSET_VERSION ? `?v=${encodeURIComponent(ASSET_VERSION)}` : "";
}

// Аналитика. Значения по умолчанию совпадают с
// services/frontend/globals.py, чтобы дев-контур вёл себя одинаково на обеих
// половинах сайта. Пустой UMAMI_WEBSITE_ID выключает скрипт — страница от
// этого не ломается. Sentry на Next-половине настраивается отдельно через
// src/instrumentation-client.ts и src/instrumentation.ts.
export const UMAMI_SCRIPT_URL =
  process.env.UMAMI_SCRIPT_URL ?? "http://127.0.0.1:3001/script.js";
export const UMAMI_WEBSITE_ID =
  process.env.UMAMI_WEBSITE_ID ?? "73795adf-7fb8-492d-a671-17a4d92fbad6";
/**
 * Хост, с которого трекеру разрешено слать события (`data-domains`). Сборка с
 * боевым website id, открытая на 127.0.0.1 или по адресу в локальной сети,
 * иначе пишет прямо в боевую статистику: так в ней оказалось завершение
 * настройки компании с `127.0.0.1`, а при шести настоящих в месяц одно
 * поддельное — это 15%.
 */
export const UMAMI_TRACKED_HOST = new URL(SITE_ORIGIN).hostname;
/**
 * Рекордер Umami — второй скрипт того же сервера, лежит рядом с трекером.
 * Адрес выводится из адреса трекера, а не задаётся своей переменной: два
 * значения в compose рано или поздно указали бы на разные серверы.
 *
 * Что он пишет, решает не тег, а настройка сайта в Umami («Replays &
 * Heatmaps»): скрипт сначала спрашивает `/api/websites/{id}/recorder` и при
 * выключенных обоих флажках не делает ничего. Подробности и почему запись
 * сессий выключена — `notes/umami.md`.
 */
export const UMAMI_RECORDER_URL = UMAMI_SCRIPT_URL
  ? new URL("recorder.js", UMAMI_SCRIPT_URL).toString()
  : "";

// Капча формы входа собирается в src/lib/cap.server.ts: ключ сайта приезжает
// docker-секретом (файлом), а значит читать его можно только на сервере.
export const CAP_BASE_URL = (
  process.env.CAP_BASE_URL ?? "http://localhost:3000"
).replace(/\/+$/, "");
