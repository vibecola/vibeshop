/**
 * Браузерная часть авторизации: обновление токена, разбор ошибок сервера и
 * маршрутизация после успешного входа.
 *
 * Это порт того, что делали static/js/api.js и верхушка static/js/login.js.
 * Раньше обе половины сайта делили один файл; теперь публичная половина целиком
 * живёт здесь, и держать её поведение в скрипте соседнего сервиса больше незачем.
 *
 * Отличие от `src/lib/api.ts` принципиальное: тот работает на сервере, читает
 * куку из `next/headers` и ходит по внутреннему адресу api-server. Этот живёт в
 * браузере, куку прикладывает сам браузер (`credentials: 'include'`), а адрес
 * берётся из адресной строки — кука сессии host-only, и абсолютный адрес из
 * переменной окружения раз за разом клал бы её на хост, который никто не
 * открывал.
 *
 * Плашки «нет связи» здесь нет намеренно. В api.js она нужна была кабинету, где
 * запрос уходит фоном и человеку иначе нечего показать. На входе и регистрации
 * любая неудача видна прямо в форме — вторая, всплывающая поверх, только
 * перекрывала бы поле, в которое надо вернуться.
 */

import * as Sentry from "@sentry/nextjs";

import { homePathFor as homePathForType } from "./home-path";
import { clearOfflineData } from "./offline-data";
import { API_TIMEOUT_MS } from "./offline-pages";

export const SERVER_UNAVAILABLE_MSG = "Сервер временно недоступен. Попробуйте позже.";
const RATE_LIMIT_MSG = "Слишком много попыток. Подождите минуту и попробуйте снова.";

export type CurrentUser = { id?: number; user_type?: string };

/** 'unavailable' — сервер не ответил или упал с 5xx: это НЕ повод разлогинивать. */
export type RefreshResult = "ok" | "expired" | "unavailable";

/**
 * Что стало известно про сессию целиком.
 *
 * `expired` — не ошибка одного запроса, а факт про весь браузер: сервер отдал
 * 401 на `/api/auth/refresh` и вместе с ним снял обе куки, так что тот же ответ
 * получит любой следующий запрос с любого экрана. `alive` — обратное: кука
 * только что обновилась, и всё, что успело сдаться, вправе попробовать снова.
 *
 * `signed-out` и `switched` приходят не от сервера, а из соседней вкладки того
 * же браузера (`watchAuthSignals`). Куки у вкладок общие: выход в одной снимает
 * сессию под всеми, а вход в другой аккаунт её подменяет. Соседи узнавали об
 * этом на первом же действии, иногда через час, и слышали «сессия
 * закончилась», то есть неправду: человек вышел сам. `switched` — в соседней
 * вкладке вошли в ДРУГОЙ аккаунт. Куки теперь чужие этой странице, и закрывать
 * их выходом нельзя: это разлогинило бы тот, новый вход.
 */
export type SessionState = "alive" | "expired" | "signed-out" | "switched";

type SessionHandler = (state: SessionState) => void;

const sessionHandlers = new Set<SessionHandler>();

/**
 * Подписка на этот факт.
 *
 * Рассылкой, а не возвратом из `apiFetch`: возвращённое значение читает только
 * тот, кто позвал, а знать надо двоим сразу и в разных концах приложения.
 * Плашка в каркасе кабинета — единственное место, которое умеет сказать
 * человеку, что делать; сокет поддержки иначе не отличает мёртвую сессию от
 * обрыва связи и глушит сам себя навсегда.
 *
 * Уводить на /login прямо отсюда нельзя. Человек в этот момент может стоять в
 * форме с набранным текстом, и переход стёр бы его, не спросив.
 */
export function subscribeSession(handler: SessionHandler): () => void {
  sessionHandlers.add(handler);
  return () => {
    sessionHandlers.delete(handler);
  };
}

function announceSession(state: SessionState): void {
  // Копия набора: обработчик вправе отписаться прямо в ответ на событие.
  for (const handler of [...sessionHandlers]) handler(state);
}

function apiBase(): string {
  return window.location.origin;
}

/**
 * Куда человек шёл до того, как его увели на вход.
 *
 * Гейт кабинета (`lib/session.ts`) уводит гостя на /api/auth/web-session, а тот
 * — сюда, передавая исходный путь в `?next`. Без возврата вход выглядит как
 * «ничего не произошло»: залогинился и оказался на /products, а не там, куда
 * шёл, — и открыть адрес заново человек обычно не догадывается.
 *
 * Пускаем только относительный путь своего же сайта: '//evil.tld' и 'https://…'
 * — это чужой origin, а на такой редирект после входа уводят фишингом. Проверка
 * та же, что у _safe_web_return_path в api-server.
 */
export function safeNextPath(param: "next" | "back" = "next"): string | null {
  // `back` — адрес «Вернуться» у «Добавить аккаунт» (`lib/accounts.ts`):
  // проверка у него та же, потому что и уводит он туда же — на свой сайт.
  const raw = new URLSearchParams(window.location.search).get(param);
  if (!raw) return null;
  if (!raw.startsWith("/") || raw.startsWith("//") || raw.includes("\\")) return null;
  // На саму страницу входа возвращать некуда — получился бы круг.
  if (raw === "/login" || raw.startsWith("/login?")) return null;
  return raw;
}

// Параллельные вызовы ждут одного запроса: иначе проверка сессии и первый
// запрос формы обновляли бы токен вдвоём и второй получил бы уже отозванный.
let pendingRefresh: Promise<RefreshResult> | null = null;

/**
 * Имя лока и ключ отметки общие на весь origin, а не на вкладку.
 *
 * У каждой вкладки свой `pendingRefresh`, а кука одна: пять открытых вкладок
 * через час одновременно упираются в истёкший access и шлют refresh с одной
 * кукой. Ротация отзывает токен сразу, так что второй запрос приходит с
 * отозванным, а это для сервера сигнал кражи.
 *
 * Окно снисхождения на сервере эту гонку прощает (миграция 159), и отзыв в
 * любом случае ограничен цепочкой одного входа, а не всеми устройствами
 * человека (миграция 162). Но лок не даёт гонке случиться вовсе: одна кука
 * обновляется один раз.
 */
const REFRESH_LOCK = "buildshop-auth-refresh";
const REFRESH_STAMP_KEY = "buildshop:auth:refreshed-at";

/**
 * Насколько свежей должна быть чужая отметка, чтобы поверить ей без запроса.
 *
 * Вторая вкладка получила свой 401 до того, как первая обновила куку: её ответ
 * устарел на доли секунды, а не на час. Десять секунд с запасом покрывают
 * очередь лока и медленный ответ сервера, и при этом ошибка в эту сторону
 * ничего не ломает: запрос повторится, снова получит 401, и вызывающий код
 * обработает его как обычно.
 */
const REFRESH_STAMP_FRESH_MS = 10_000;

function refreshedRecently(): boolean {
  try {
    const at = Number(localStorage.getItem(REFRESH_STAMP_KEY));
    if (!Number.isFinite(at) || at <= 0) return false;
    const age = Date.now() - at;
    return age >= 0 && age < REFRESH_STAMP_FRESH_MS;
  } catch {
    // Приватный режим и «блокировать данные сайтов»: отметки просто нет.
    return false;
  }
}

function stampRefresh(): void {
  try {
    localStorage.setItem(REFRESH_STAMP_KEY, String(Date.now()));
  } catch {
    /* см. refreshedRecently */
  }
}

/**
 * Когда кука в последний раз точно была свежей. `0` — отметки нет.
 *
 * Та же отметка, что у `refreshedRecently`, и намеренно та же: вопрос один, а
 * два ключа про «когда обновляли» разошлись бы на первой же правке. Разница
 * только в сроке годности ответа: там десять секунд, здесь почти час. Поэтому
 * сравнение живёт у спрашивающего, а не здесь.
 *
 * Читает её `useSessionGuard`: обновление по расписанию считается от общей
 * отметки, иначе пять открытых вкладок обновят куку пять раз подряд.
 */
export function lastRefreshAt(): number {
  try {
    const at = Number(localStorage.getItem(REFRESH_STAMP_KEY));
    return Number.isFinite(at) && at > 0 ? at : 0;
  } catch {
    return 0;
  }
}

/**
 * Временная неудача, после которой разлогинивать нельзя.
 *
 * 5xx (в т.ч. 502/503/504 от прокси, когда api-server лежит) — сервер
 * недоступен. 429 — лимитер на самой ручке refresh: человек упёрся в квоту
 * своего IP, а не потерял сессию, и увод на /login тут отнимал бы вход у
 * целого офиса за одним NAT. 408 — таймаут на стороне сервера, тот же случай.
 */
function isTransient(status: number): boolean {
  return status >= 500 || status === 429 || status === 408;
}

/**
 * Как долго молчать после ответа «пары нет».
 *
 * Плашка уже поднята, человек уже видит, что делать, а запросы продолжают идти:
 * резервный опрос бейджа поддержки бьётся в 401 каждые тридцать секунд, и
 * каждый его заход звал бы обновление заново. Ответ при этом известен заранее —
 * сервер снял обе куки, предъявлять больше нечего.
 *
 * Минуты хватает, чтобы не превратить открытую вкладку в фоновый опрос до утра.
 * Вход в соседней вкладке окно не задерживает: свежую чужую отметку проверяют
 * раньше, и по ней ответ сразу «готово».
 */
const EXPIRED_QUIET_MS = 60_000;

/**
 * Пауза перед вторым, последним запросом.
 *
 * Отказ обновления — приговор всей вкладке, и выносить его по одному ответу
 * нельзя: этот же 401 приходит на проигранной гонке, когда кука на руках
 * устарела ровно на один шаг. Так выглядит ротация, сделанная мимо нашего лока:
 * гейт `/api/auth/web-session` обновляет пару на обычном переходе по ссылке, а
 * лок живёт в браузерном коде и на серверный редирект не действует. Секунды
 * хватает, чтобы такая ротация доехала и положила в браузер свежую куку —
 * второй запрос уйдёт уже с ней.
 *
 * Отметку соседней вкладки здесь ждать бесполезно: пишет её только успешный
 * `/api/auth/refresh`, а гейт про неё не знает. Поэтому вторая попытка — это
 * настоящий запрос, а не повторная проверка отметки.
 */
const SECOND_CHANCE_MS = 1_500;

let expiredAt = 0;

/** Что ответил сервер на один запрос обновления. */
type RefreshAttempt =
  | { outcome: "ok" }
  | { outcome: "unavailable" }
  | { outcome: "refused"; status: number; detail: string };

async function attemptRefresh(): Promise<RefreshAttempt> {
  try {
    const res = await fetch(`${apiBase()}/api/auth/refresh`, {
      method: "POST",
      credentials: "include",
    });
    if (res.ok) return { outcome: "ok" };
    if (isTransient(res.status)) return { outcome: "unavailable" };
    // Причина словами сервера: у 401 их несколько («токен отсутствует»,
    // «отозван», «истёк»), и различает их только тело. Без него разбор
    // следующего случая начинается с чтения логов nginx по длине ответа.
    const body = (await res.json().catch(() => null)) as { detail?: unknown } | null;
    const detail = typeof body?.detail === "string" ? body.detail : "";
    return { outcome: "refused", status: res.status, detail };
  } catch {
    return { outcome: "unavailable" };
  }
}

function succeed(): RefreshResult {
  expiredAt = 0;
  stampRefresh();
  announceSession("alive");
  return "ok";
}

async function runRefresh(): Promise<RefreshResult> {
  // Куки чужого аккаунта обновлять не за что. Успех здесь был бы хуже отказа:
  // он объявил бы сессию живой, и окно «вы вошли в другой аккаунт» закрылось бы
  // само, оставив админку работать под кукой компании. Чужая свежая отметка
  // ниже дала бы то же самое, поэтому проверка стоит раньше неё.
  if (foreign) return "expired";
  // Уже под локом: пока стояли в очереди, соседняя вкладка могла обновить куку
  // за нас. Второй запрос был бы честной ротацией, но он же — вторая пара
  // токенов на одну куку и лишний повод для гонки на следующем круге.
  if (refreshedRecently()) {
    expiredAt = 0;
    announceSession("alive");
    return "ok";
  }
  if (expiredAt && Date.now() - expiredAt < EXPIRED_QUIET_MS) return "expired";

  const first = await attemptRefresh();
  if (first.outcome === "ok") return succeed();
  if (first.outcome === "unavailable") return "unavailable";

  // Отказ. Прежде чем поднимать плашку — ещё один запрос: лок мы держим, то
  // есть вторая вкладка сюда не влезет, а вот ротация с гейта могла случиться
  // и положить свежую куку.
  await sleep(SECOND_CHANCE_MS);
  const second = await attemptRefresh();
  if (second.outcome === "ok") return succeed();
  // Сервер лежит со второго захода — это не приговор: пара кук могла остаться
  // живой, и разлогинивать за чужую аварию нельзя.
  if (second.outcome === "unavailable") return "unavailable";

  reportExpired(first, second);
  expiredAt = Date.now();
  announceSession("expired");
  return "expired";
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/**
 * Улика на будущее.
 *
 * Про исчерпанную сессию человек рассказывает словами «меня выкинуло», и это
 * всё, что о ней остаётся: клиент причину не записывал никуда, а в логе nginx
 * она видна только длиной тела ответа, да и то пока лог не провернулся. Здесь
 * же лежат обе попытки — этого хватает, чтобы отличить «куки не было вовсе» от
 * «цепочку отозвали».
 */
function reportExpired(first: RefreshAttempt, second: RefreshAttempt): void {
  const line = (attempt: RefreshAttempt) =>
    attempt.outcome === "refused"
      ? `${attempt.status} ${attempt.detail || "без причины"}`
      : attempt.outcome;
  Sentry.captureMessage(`Сессия исчерпана: ${line(first)} → ${line(second)}`, {
    level: "warning",
    extra: { first: line(first), second: line(second) },
  });
}

export function tryRefreshToken(): Promise<RefreshResult> {
  if (pendingRefresh) return pendingRefresh;
  pendingRefresh = (async (): Promise<RefreshResult> => {
    try {
      // Web Locks нет только в старых Safari; там остаётся прежнее поведение —
      // гонка возможна, и её ловит окно снисхождения на сервере.
      if (typeof navigator === "undefined" || !navigator.locks) return await runRefresh();
      return await navigator.locks.request(REFRESH_LOCK, runRefresh);
    } finally {
      pendingRefresh = null;
    }
  })();
  return pendingRefresh;
}

/**
 * Выход и вход — факт для всех вкладок, а не для одной.
 *
 * Куки на весь браузер общие, а сервер соседним вкладкам ничего не скажет.
 * Поэтому о своём выходе и входе вкладка сообщает остальным сама, записью в
 * localStorage.
 *
 * Событие `storage`, а не `BroadcastChannel`: оно есть везде, где есть
 * localStorage, и приходит ровно в другие вкладки. Своей сигнал не нужен, она
 * и так уходит со страницы. `at` в значении обязателен: одинаковая запись
 * события не поднимает, а выйти два раза подряд вполне можно.
 */
const AUTH_SIGNAL_KEY = "buildshop:auth:signal";

type AuthSignal = { kind: "logout" } | { kind: "login"; userId: number | null };

/** Куки этой вкладки принадлежат чужому аккаунту: см. `runRefresh`. */
let foreign = false;

function signalAuth(signal: AuthSignal): void {
  try {
    localStorage.setItem(AUTH_SIGNAL_KEY, JSON.stringify({ ...signal, at: Date.now() }));
  } catch {
    /* см. refreshedRecently: без хранилища соседи узнают по-старому, на 401 */
  }
}

function readSignal(raw: string | null): AuthSignal | null {
  if (!raw) return null;
  try {
    const value = JSON.parse(raw) as { kind?: unknown; userId?: unknown };
    if (value.kind === "logout") return { kind: "logout" };
    if (value.kind === "login") {
      return { kind: "login", userId: typeof value.userId === "number" ? value.userId : null };
    }
  } catch {
    /* битая запись: молчим, как если бы сигнала не было вовсе */
  }
  return null;
}

/**
 * Слушать выходы и входы соседних вкладок.
 *
 * `ownUserId` — чей это кабинет. Вход под тем же человеком возвращает вкладку к
 * жизни: куки снова живые, и набранный на ней текст уцелел. Вход под другим —
 * `switched`. Неизвестный свой id (`null`) считается чужим: перезагрузить
 * страницу безвредно, а продолжить работать под чужой кукой — нет.
 *
 * Зовёт один `SessionGuard` на кабинет. Слушатель у каждого подписчика
 * разослал бы один сигнал столько раз, сколько подписчиков.
 */
export function watchAuthSignals(ownUserId: number | null): () => void {
  const onStorage = (event: StorageEvent) => {
    if (event.key !== AUTH_SIGNAL_KEY) return;
    const signal = readSignal(event.newValue);
    if (!signal) return;
    if (signal.kind === "login" && ownUserId !== null && signal.userId === ownUserId) {
      foreign = false;
      expiredAt = 0;
      announceSession("alive");
      return;
    }
    // Предъявлять нечего (выход) или не своё (чужой вход). Окно тишины не даёт
    // опросам звать обновление на каждом заходе.
    if (signal.kind === "login") foreign = true;
    // Копия заказов с телефонами покупателей не должна пережить ни выход, ни
    // вход под другим аккаунтом.
    void clearOfflineData();
    // Запрос, ушедший до сигнала, мог получить живую куку и дописать копию
    // уже после первого стирания. Такой запрос уложится в API_TIMEOUT_MS,
    // следующий получит 401.
    setTimeout(() => void clearOfflineData(), API_TIMEOUT_MS + 1000);
    expiredAt = Date.now();
    announceSession(signal.kind === "logout" ? "signed-out" : "switched");
  };
  window.addEventListener("storage", onStorage);
  return () => window.removeEventListener("storage", onStorage);
}

/**
 * Запрос форм входа и регистрации.
 *
 * С таймаутом: без него зависший запрос оставляет кнопку в состоянии «Вход...»
 * навсегда, и человеку нечего нажать.
 */
export async function authRequest(
  endpoint: string,
  body: unknown,
  timeoutMs = 15000,
): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(`${apiBase()}${endpoint}`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal: controller.signal,
    });
  } finally {
    clearTimeout(timer);
  }
}

/**
 * Текст ошибки лимита из ответа 429. Форма тела зависит от источника: IP-лимит
 * slowapi отдаёт { text, retry_after }, серверный антиспам по адресу («код уже
 * отправлен») — обычный HTTPException с { detail }.
 */
export async function extractRateLimitMsg(res: Response): Promise<string> {
  const data = (await res.json().catch(() => null)) as {
    text?: unknown;
    detail?: unknown;
  } | null;
  if (!data) return RATE_LIMIT_MSG;
  if (typeof data.text === "string" && data.text) return data.text;
  if (typeof data.detail === "string" && data.detail) return data.detail;
  return RATE_LIMIT_MSG;
}

/**
 * Понятный текст ошибки из ответа FastAPI: `detail` бывает строкой, а бывает
 * массивом ошибок валидации.
 */
export function extractError(data: unknown, fallback: string): string {
  const detail = (data as { detail?: unknown } | null)?.detail;
  if (Array.isArray(detail)) {
    const joined = detail
      .map((item) => (item as { msg?: string })?.msg)
      .filter(Boolean)
      .join("; ");
    return joined || fallback;
  }
  if (typeof detail === "string" && detail) return detail;
  return fallback;
}

/**
 * Понятный текст ошибки прямо из ответа. `null` от `apiFetch` — «до сервера не
 * дошли», и это не то же самое, что отказ: сообщение про сеть обязано
 * отличаться от отказа сервера, иначе временный обрыв читается как «данные
 * неверны».
 *
 * Живёт рядом с `extractError` и `apiFetch`, потому что знает про их договор:
 * формой профиля компании оно пользовалось первым, профилем специалиста —
 * вторым, и третья копия этих четырёх строк начала бы отвечать про сеть
 * по-своему.
 */
export async function errorFrom(
  response: Response | null,
  fallback: string,
): Promise<string> {
  if (!response) return "Нет связи с сервером. Проверьте соединение.";
  const data = await response.json().catch(() => null);
  return extractError(data, fallback);
}

/**
 * Запрос к api-server от имени вошедшего человека, с одной попыткой обновить
 * токен на 401 — то, что в api.js делал apiRequest.
 *
 * `null` означает «до сервера не дошли»: сеть, таймаут, оборванное соединение.
 * Это не то же самое, что ответ с ошибкой, — вызывающий код обязан различать,
 * иначе временный обрыв показывается как отказ сервера.
 *
 * Тело передаётся либо как `body` (уедет JSON-ом), либо как `formData` — для
 * загрузки файлов, где Content-Type должен проставить браузер вместе с boundary.
 *
 * `signal` здесь потому, что иначе отменяемая загрузка уходила бы мимо клиента
 * сырым `fetch` — а такой запрос не умеет обновить токен и не знает про общий
 * лок. Загрузка каталога так и делала: через час на открытой вкладке она
 * отвечала 401 вместо файла. Отмена — не повод выходить из клиента.
 */
export type ApiRequestInit = {
  method?: "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
  body?: unknown;
  formData?: FormData;
  signal?: AbortSignal;
};

export async function apiFetch(
  path: string,
  init: ApiRequestInit = {},
): Promise<Response | null> {
  const { method = "GET", body, formData, signal } = init;

  const build = (): RequestInit => ({
    method,
    credentials: "include",
    ...(signal ? { signal } : {}),
    ...(formData
      ? { body: formData }
      : body !== undefined
        ? {
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
          }
        : {}),
  });

  try {
    const res = await fetch(`${apiBase()}${path}`, build());
    if (res.status !== 401) return res;
    if ((await tryRefreshToken()) !== "ok") return res;
    // Повтор строит запрос заново: FormData — одноразовый поток, второй fetch
    // с тем же объектом ушёл бы с пустым телом.
    return await fetch(`${apiBase()}${path}`, build());
  } catch (error) {
    // Отмену вызывающий код обязан отличать от обрыва связи: `null` означает
    // «не дошли до сервера», а отменённая загрузка — «мы сами передумали».
    if ((error as Error)?.name === "AbortError") throw error;
    return null;
  }
}

/** GET с одной попыткой обновить токен — то, что в api.js делал apiRequest. */
async function authedGet(path: string): Promise<Response | null> {
  return apiFetch(path);
}

/**
 * То же самое, что `apiFetch`, но со стандартным `RequestInit` вместо
 * `{ body, formData }` — короче на вызовах, где тело всегда JSON (страница
 * аккаунта: смена пароля, письма, удаление). `formData`-загрузки редактора
 * товара по-прежнему идут через `apiFetch`.
 */
export async function authedFetch(
  path: string,
  init: RequestInit & { json?: unknown } = {},
): Promise<Response | null> {
  const { json, ...rest } = init;
  const request: RequestInit = {
    credentials: "include",
    ...rest,
    ...(json === undefined
      ? {}
      : {
          headers: { "Content-Type": "application/json", ...(rest.headers ?? {}) },
          body: JSON.stringify(json),
        }),
  };

  try {
    const res = await fetch(`${apiBase()}${path}`, request);
    if (res.status !== 401) return res;
    if ((await tryRefreshToken()) !== "ok") return res;
    return await fetch(`${apiBase()}${path}`, request);
  } catch {
    return null;
  }
}

/**
 * Кто открыл страницу входа.
 *
 * `null` — гость либо ответ не удалось получить. Разница здесь неважна: в обоих
 * случаях показывается форма, и другого разумного действия нет.
 *
 * Сначала — `/api/auth/session`, которая гостю отвечает 200. Без неё гость на
 * каждой загрузке собирал 401 от `/api/users/me` и два 401 от refresh (второй
 * шанс в `runRefresh`), а CrowdSec (`LePresidente/http-generic-401-bf`) банит
 * за пять POST с 401 за десять секунд утечки — то есть за три F5 на /login.
 *
 * Ручка отсекает только чистого гостя: ни живого access, ни refresh-куки. Всё
 * остальное идёт прежним путём через `/api/users/me` — кто вошёл, решает он, а не
 * проверка сессии: у удалённого аккаунта сессия может быть жива, а пользователь
 * отвечает 404, и увести такого в кабинет значило бы гонять его по кругу.
 *
 * Любой непонятный ответ (404 — api-server выкачен позже фронта, 5xx, HTML
 * вместо JSON) — тоже прежний путь: хуже, чем было, от этой проверки не станет.
 */
export async function fetchCurrentUser(): Promise<CurrentUser | null> {
  const probe = await probeSession();
  if (probe && !probe.authenticated && !probe.refreshable) return null;

  const res = await authedGet("/api/users/me");
  if (!res || !res.ok) return null;
  return (await res.json().catch(() => null)) as CurrentUser | null;
}

type SessionProbe = { authenticated: boolean; refreshable: boolean };

async function probeSession(): Promise<SessionProbe | null> {
  try {
    const res = await fetch(`${apiBase()}/api/auth/session`, { credentials: "include" });
    if (!res.ok) return null;
    const body = (await res.json().catch(() => null)) as Partial<SessionProbe> | null;
    if (typeof body?.authenticated !== "boolean" || typeof body.refreshable !== "boolean") {
      return null;
    }
    return { authenticated: body.authenticated, refreshable: body.refreshable };
  } catch {
    return null;
  }
}

/**
 * Домашний раздел по типу аккаунта — для уже вошедшего гостя на /login.
 *
 * Само правило лежит в `home-path.ts`: тот же вопрос задаёт запуск
 * установленного приложения, и отвечать на него дважды нельзя.
 */
export function homePathFor(user: CurrentUser): string {
  return homePathForType(user.user_type);
}

/**
 * Куда вести человека сразу после входа или подтверждения почты.
 *
 * Путь возврата (`?next=`) уважается только там, где иначе человек попал бы на
 * свою «домашнюю» страницу. Незаполненный профиль важнее: его всё равно нужно
 * вести в setup, иначе он упрётся в пустой кабинет.
 *
 * Переход — сменой адреса, а не роутером Next: документ грузится заново, и из
 * вкладки уходит всё, что собралось до входа, включая кэш роутера со
 * страницами, отрисованными для гостя.
 */
export async function redirectAfterAuth(): Promise<void> {
  const next = safeNextPath();
  try {
    const userRes = await authedGet("/api/users/me");
    if (userRes && userRes.ok) {
      const user = (await userRes.json()) as CurrentUser;
      // Здесь, а не в форме входа: сюда же приходит подтверждение почты при
      // регистрации, и это такой же вход для всех открытых вкладок.
      signalAuth({ kind: "login", userId: typeof user.id === "number" ? user.id : null });
      // Копия заказов после этого всегда принадлежит тому, кто вошёл последним
      // на этом браузере, то есть владельцу текущей куки: значит читать её
      // можно и тогда, когда гейт не смог узнать пользователя (api-server лежит).
      await clearOfflineData();

      if (user.user_type === "specialist") {
        const profileRes = await authedGet("/api/specialists/me");
        if (profileRes && profileRes.ok) {
          const data = (await profileRes.json()) as {
            specialist?: { full_name?: string };
            full_name?: string;
          };
          const profile = data.specialist ?? data;
          go(profile.full_name ? next || "/expert/portfolio" : "/expert/setup");
        } else if (profileRes && profileRes.status === 404) {
          go("/expert/setup");
        } else {
          go(next || "/expert/portfolio");
        }
        return;
      }

      if (user.user_type === "company") {
        const companyRes = await authedGet("/api/companies/me");
        if (companyRes && companyRes.ok) {
          const company = (await companyRes.json()) as { name?: string };
          go(company.name ? next || "/products" : "/company/setup");
        } else if (companyRes && companyRes.status === 404) {
          go("/company/setup");
        } else {
          go(next || "/products");
        }
        return;
      }

      if (user.user_type === "admin") {
        go(next || "/admin/dashboard");
        return;
      }
    }
  } catch {
    /* падать на запасной путь ниже */
  }
  go(next || "/products");
}

function go(path: string): void {
  window.location.href = path;
}

/**
 * Выход из аккаунта и уход с сайта.
 *
 * Живёт здесь, потому что зовут его из трёх разных мест: подвал сайдбара
 * кабинета, ящик «Ещё» нижней панели и шапка мастера настройки, где меню
 * кабинета нет вовсе. Три копии этих четырёх строк разошлись бы на первой же
 * правке — например, когда к выходу добавится отзыв push-подписки.
 *
 * Отказ сервера уходу не мешает: локальные следы всё равно убираем и всё равно
 * уходим. Оставить человека на странице кабинета с сообщением «не удалось
 * выйти» значит оставить его ровно там, откуда он попросился наружу.
 *
 * `window.location`, а не роутер: документ грузится заново, и из вкладки
 * уходит всё, что собралось за сессию, включая кэш роутера со страницами
 * кабинета. Иначе «назад» после выхода показал бы их из памяти.
 *
 * `to` — куда уйти после. По умолчанию на главную: так уходят из меню кабинета.
 * Плашка исчерпанной сессии передаёт сюда `/login?next=…`, и это не украшение:
 * дойти до формы входа, не закрыв текущую сессию, она не может. Страница входа
 * уводит обратно любого, кому `/api/users/me` ответил 200, а у полумёртвой
 * сессии он отвечает именно так — access ещё жив, продлевать его больше нечем.
 * Человек, нажавший «Войти», возвращался ровно в тот кабинет, из которого
 * попросился наружу, и дальше собирал «Не авторизован» на каждой кнопке.
 */
export async function logoutAndLeave(to = "/"): Promise<void> {
  await closeSession();
  window.location.href = to;
}

/**
 * Закрыть сессию, никуда не уходя, и сказать об этом соседним вкладкам.
 *
 * Отдельно от `logoutAndLeave` ради окна исчерпанной сессии: его кнопка «Войти
 * в новой вкладке» закрывает полумёртвую сессию, но эту вкладку оставляет на
 * месте. Иначе пропал бы набранный на ней текст.
 *
 * Соседям сообщаем, только если сервер ответил. Без ответа куки, возможно, всё
 * ещё живы, и «вы вышли» в соседней вкладке было бы неправдой.
 */
export async function closeSession(): Promise<void> {
  // Копию стираем до ответа сервера и независимо от него: выход попросил
  // человек, и телефоны покупателей на устройстве остаться не должны. Стираем
  // и второй раз после ответа: запрос, ушедший до первого стирания, мог всё
  // ещё быть в пути с живой на тот момент кукой и дописать копию заново.
  await clearOfflineData();
  try {
    await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" });
  } catch {
    await clearOfflineData();
    return;
  }
  await clearOfflineData();
  signalAuth({ kind: "logout" });
}
