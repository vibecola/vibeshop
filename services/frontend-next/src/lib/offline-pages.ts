/**
 * Что работает без связи с сервером и как долго его ждать (NEC-457).
 *
 * Один файл на воркер, каркас кабинета, страницу заказов и тесты. Воркер
 * получает эти значения подстановкой в `sw.js/route.ts`, `start.html` и
 * `offline.html` повторяют имена кэша и отметки строками (статичному HTML
 * импортировать нечем), и совпадение сторожит `npm run test:offline`.
 *
 * Рантайм-импортов здесь нет намеренно: файл читает Node-тест без сборки.
 */

/** Страницы, которые открываются из копии. Сравнение точное, без префиксов. */
export const OFFLINE_PAGES = ["/orders"] as const;

export function isOfflinePage(pathname: string): boolean {
  return (OFFLINE_PAGES as readonly string[]).includes(pathname);
}

export const SERVICE_WORKER_URL = "/sw.js";

/**
 * Просьба страницы к воркеру снять копию своего документа. Нужна, потому что
 * в «Заказы» приходят клиентским переходом с `/products`, и перехода на
 * `/orders` воркер не видит вовсе.
 */
export const SAVE_SHELL_MESSAGE = "save-shell";

/** Документ страницы, закреплённые им чанки и отметка недоступности. */
export const OFFLINE_SHELL_CACHE = "era-orders-shell";
/** Прочие `/_next/static/*` и шрифты `/static/fonts/*`, взятые из сети. */
export const OFFLINE_STATIC_CACHE = "era-next-static";
/** Миниатюры позиций заказов. */
export const OFFLINE_THUMBS_CACHE = "era-order-thumbs";
/** IndexedDB со списком и карточками. */
export const OFFLINE_DB = "buildshop-orders";

/**
 * Отметка «сервер только что не ответил». Ставят воркер, `start.html` и
 * `offline.html`; читают воркер и страница заказов, чтобы не ждать второй
 * таймаут подряд.
 */
export const UNREACHABLE_MARK = "/__offline/unreachable";
export const UNREACHABLE_MARK_FRESH_MS = 30_000;

/**
 * Чем кабинет проверяет связь, пока её нет: `/api/health` api-server через
 * nginx. Не документ фронта: разделы кабинета живут ответами api-server, и
 * «связь есть» обязано означать, что отвечает именно он. Живой nginx поверх
 * лежащего бэкенда открыл бы разделы ровно к тому, чтобы каждый встретил
 * человека своей ошибкой.
 *
 * Ручка ничего не считает и не ходит в базу (`main.py`), авторизации не
 * требует, воркер её не перехватывает: ни статика, ни навигация.
 */
export const REACHABILITY_PROBE_URL = "/api/health";
/**
 * Сколько ждать пробу. Короче `API_TIMEOUT_MS`: в ответе одно поле, и давать
 * ему столько же, сколько сотне заказов, незачем.
 */
export const PROBE_TIMEOUT_MS = 4000;
/**
 * Как часто спрашивать, пока связи нет. Чаще опроса списка (`nextPollDelay`
 * редеет до 30 секунд) — и это нормально: проба лёгкая, а ждёт её человек,
 * стоящий перед запертым разделом.
 */
export const PROBE_INTERVAL_MS = 5000;

export const NAVIGATION_TIMEOUT_MS = 4000;
/**
 * Сколько ждать ответ api. При белом списке запрос не падает, а висит, и без
 * таймаута страница так и не узнала бы, что пора показывать копию.
 */
export const API_TIMEOUT_MS = 5000;
export const THUMB_TIMEOUT_MS = 3000;

export const STATIC_CACHE_CAP = 300;
export const THUMBS_CACHE_CAP = 300;

/** Откуда приезжают миниатюры: `S3_PUBLIC_BASE` api-server. */
export const THUMB_ORIGIN = process.env.NEXT_PUBLIC_MEDIA_ORIGIN ?? "";

/** Всё, что воркер знает о работе без сети. Подставляется в `sw.js`. */
export const OFFLINE_WORKER_CONFIG = {
  pages: [...OFFLINE_PAGES] as string[],
  shellCache: OFFLINE_SHELL_CACHE,
  staticCache: OFFLINE_STATIC_CACHE,
  thumbsCache: OFFLINE_THUMBS_CACHE,
  unreachableMark: UNREACHABLE_MARK,
  markFreshMs: UNREACHABLE_MARK_FRESH_MS,
  navigationTimeoutMs: NAVIGATION_TIMEOUT_MS,
  thumbTimeoutMs: THUMB_TIMEOUT_MS,
  staticCap: STATIC_CACHE_CAP,
  thumbCap: THUMBS_CACHE_CAP,
  thumbOrigin: THUMB_ORIGIN,
  saveShellMessage: SAVE_SHELL_MESSAGE,
};

/** Свежая ли отметка. Время из будущего (сдвинутые часы) свежим не считается. */
export function isFreshMark(at: number | null, now: number): boolean {
  if (at === null) return false;
  const age = now - at;
  return age >= 0 && age < UNREACHABLE_MARK_FRESH_MS;
}

/**
 * Сигнал, который сам отменит запрос. Свой, а не `AbortSignal.timeout`: того
 * нет в Safari до 16, а установленное приложение на старом iPhone ровно тот
 * случай, ради которого всё это.
 */
export function timeoutSignal(ms: number): { signal: AbortSignal; clear: () => void } {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), ms);
  return { signal: controller.signal, clear: () => clearTimeout(timer) };
}
