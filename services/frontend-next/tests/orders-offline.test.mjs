import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import vm from "node:vm";

import { CABINET_PREFIXES, isCabinetPath, PUSH_SILENCE_CONFIG } from "../src/lib/push-silence.ts";

import {
  isFreshMark,
  isOfflinePage,
  OFFLINE_PAGES,
  OFFLINE_SHELL_CACHE,
  OFFLINE_WORKER_CONFIG,
  PROBE_INTERVAL_MS,
  PROBE_TIMEOUT_MS,
  REACHABILITY_PROBE_URL,
  SERVICE_WORKER_URL,
  UNREACHABLE_MARK,
  UNREACHABLE_MARK_FRESH_MS,
} from "../src/lib/offline-pages.ts";
import {
  ACTIVE_DETAIL_TTL_MS,
  ACTIVE_KEEP,
  activeListDue,
  detailKey,
  isActiveOrder,
  isUnreachableError,
  mergeActive,
  nextPollDelay,
  OPENED_KEEP,
  offlineStampLabel,
  planDetailSync,
  planEviction,
  searchLocal,
} from "../src/lib/orders-offline-plan.ts";

/**
 * Заказы без связи с сервером (NEC-457).
 *
 * Первая половина набора сторожит решения, которые принимаются без браузера:
 * какие карточки докачать, что стереть, как часто спрашивать сервер. Вторая
 * читает исходники и сторожит правила, которые держатся на нескольких файлах:
 * пути без сети объявлены один раз, копию стирает каждый выход из сессии.
 */

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
export const read = (path) => readFileSync(join(ROOT, path), "utf8");

const order = (id, extra = {}) => ({
  id,
  status: "preparing",
  updated_at: "2026-09-15T09:00:00Z",
  callback_scheduled_at: null,
  customer_name: `Клиент ${id}`,
  phone: "+79990000000",
  delivery_address: null,
  ...extra,
});

const NOW = new Date(2026, 8, 15, 14, 32).getTime();

test("без сети открывается ровно список путей, и только целиком", () => {
  assert.equal(isOfflinePage("/orders"), true);
  assert.equal(isOfflinePage("/orders/5"), false);
  assert.equal(isOfflinePage("/products"), false);
  assert.deepEqual(OFFLINE_WORKER_CONFIG.pages, ["/orders"]);
});

test("отметка «сервер молчал» свежая ровно 30 секунд и не из будущего", () => {
  assert.equal(isFreshMark(null, NOW), false);
  assert.equal(isFreshMark(NOW - 1000, NOW), true);
  assert.equal(isFreshMark(NOW - UNREACHABLE_MARK_FRESH_MS, NOW), false);
  assert.equal(isFreshMark(NOW + 5000, NOW), false);
});

test("карточка докачивается, когда её нет, сменился ключ или истёк срок", () => {
  const fresh = order(1);
  const changed = order(2, { callback_scheduled_at: "2026-09-15T16:00:00Z" });
  const stale = order(3);
  const missing = order(4);
  const stored = new Map([
    [1, { id: 1, key: detailKey(fresh), savedAt: NOW - 60_000, openedAt: null }],
    [2, { id: 2, key: detailKey(order(2)), savedAt: NOW - 60_000, openedAt: null }],
    [3, { id: 3, key: detailKey(stale), savedAt: NOW - ACTIVE_DETAIL_TTL_MS, openedAt: null }],
  ]);
  assert.deepEqual(planDetailSync([fresh, changed, stale, missing], stored, NOW), [2, 3, 4]);
});

test("докачиваются все незавершённые, но не больше трёхсот", () => {
  const many = Array.from({ length: ACTIVE_KEEP + 20 }, (_, i) => order(i + 1));
  const due = planDetailSync(many, new Map(), NOW);
  assert.equal(ACTIVE_KEEP, 300);
  assert.equal(due.length, ACTIVE_KEEP);
  assert.deepEqual(due.slice(0, 3), [1, 2, 3]);
});

test("активный: всё, кроме выполненных и отменённых, и подтверждённый тоже", () => {
  for (const status of ["new", "awaiting_call", "callback_scheduled", "confirmed", "preparing", "ready_for_pickup", "in_delivery"]) {
    assert.equal(isActiveOrder(status), true, status);
  }
  assert.equal(isActiveOrder("completed"), false);
  assert.equal(isActiveOrder("cancelled"), false);
});

test("в копию списка попадают незавершённые сверх сотни последних, без повторов", () => {
  const latest = [order(5), order(4, { status: "completed" })];
  const active = [order(5), order(1), order(2)];
  assert.deepEqual(mergeActive(latest, active).map((o) => o.id), [5, 4, 1, 2]);
  assert.deepEqual(mergeActive(latest, []).map((o) => o.id), [5, 4]);
});

test("незавершённые перечитываются на смене сотни последних или по сроку", () => {
  assert.equal(activeListDue(null, "a", NOW), true);
  assert.equal(activeListDue({ fingerprint: "a", at: NOW - 60_000 }, "a", NOW), false);
  assert.equal(activeListDue({ fingerprint: "a", at: NOW - 60_000 }, "b", NOW), true);
  assert.equal(activeListDue({ fingerprint: "a", at: NOW - ACTIVE_DETAIL_TTL_MS }, "a", NOW), true);
});

test("остаются активные и тридцать последних открытых", () => {
  const stored = [
    { id: 1, key: "k", savedAt: 0, openedAt: null },
    { id: 2, key: "k", savedAt: 0, openedAt: null },
    ...Array.from({ length: OPENED_KEEP + 2 }, (_, i) => ({
      id: 100 + i,
      key: "k",
      savedAt: 0,
      openedAt: 1000 + i,
    })),
  ];
  // 1 активный, 2 неактивный и не открытый, 100 и 101 самые старые из открытых.
  assert.deepEqual(planEviction(stored, new Set([1])).sort((a, b) => a - b), [2, 100, 101]);
});

test("без связи опрос редеет, онлайн идёт раз в две секунды", () => {
  assert.equal(nextPollDelay(0), 2000);
  assert.equal(nextPollDelay(1), 5000);
  assert.equal(nextPollDelay(2), 10_000);
  assert.equal(nextPollDelay(3), 20_000);
  assert.equal(nextPollDelay(4), 30_000);
  assert.equal(nextPollDelay(99), 30_000);
});

test("поиск по копии: имя, адрес, номер заказа, телефон от трёх цифр", () => {
  const list = [
    order(503, { customer_name: "Мария Соколова", phone: "+79990000002", delivery_address: "Москва, ул. Лесная, 5" }),
    order(504, { customer_name: "Олег Смирнов", phone: "+79990000003" }),
  ];
  assert.deepEqual(searchLocal(list, "мария").map((o) => o.id), [503]);
  assert.deepEqual(searchLocal(list, "лесная").map((o) => o.id), [503]);
  assert.deepEqual(searchLocal(list, "#504").map((o) => o.id), [504]);
  assert.deepEqual(searchLocal(list, "000 03").map((o) => o.id), [504]);
  assert.deepEqual(searchLocal(list, "99").map((o) => o.id), []);
  assert.equal(searchLocal(list, "  ").length, 2);
});

test("плашка называет время копии, а другой день ещё и датой", () => {
  const today = new Date(2026, 8, 15, 9, 5).getTime();
  const earlier = new Date(2026, 8, 12, 18, 5).getTime();
  assert.equal(offlineStampLabel(today, NOW), "Офлайн. Заказы на 09:05");
  assert.equal(offlineStampLabel(earlier, NOW), "Офлайн. Заказы на 12 сент., 18:05");
  assert.doesNotMatch(offlineStampLabel(earlier, NOW), /—/);
});

test("недоступность это обрыв, таймаут и 5xx, а не отказ сервера", () => {
  const apiError = (status) => Object.assign(new Error("x"), { name: "OrderApiError", status });
  assert.equal(isUnreachableError(new DOMException("aborted", "AbortError")), true);
  assert.equal(isUnreachableError(apiError(undefined)), true);
  assert.equal(isUnreachableError(apiError(503)), true);
  assert.equal(isUnreachableError(apiError(404)), false);
  assert.equal(isUnreachableError(new TypeError("boom")), false);
});

function workerSource() {
  const route = read("src/app/sw.js/route.ts");
  const worker = route.match(/String\.raw`([\s\S]*?)`;\s*\n\s*export const dynamic/)?.[1];
  assert.ok(worker, "исходник воркера не найден в route.ts");
  return { route, worker };
}

test("воркер берёт пути, кэши и числа из offline-pages.ts", () => {
  const { route, worker } = workerSource();
  assert.match(route, /from "@\/lib\/offline-pages"/);
  assert.match(route, /WORKER\.replace\("__OFFLINE_CONFIG__", JSON\.stringify\(/);
  assert.doesNotThrow(() => new vm.Script(worker));
  assert.match(worker, /const OFFLINE = __OFFLINE_CONFIG__;/);
  // Вторая копия значения внутри воркера разошлась бы с первой молча.
  for (const literal of [
    "era-orders-shell",
    "era-next-static",
    "era-order-thumbs",
    "'/orders'",
    "4000",
    "__offline",
    "save-shell",
  ]) {
    assert.equal(worker.includes(literal), false, `воркер держит своё значение: ${literal}`);
  }
});

test("копия заказов переживает обновление воркера", () => {
  const { worker } = workerSource();
  assert.match(
    worker,
    /KEEP_CACHES = \[CACHE_NAME, OFFLINE\.shellCache, OFFLINE\.staticCache, OFFLINE\.thumbsCache\]/,
  );
  assert.match(worker, /KEEP_CACHES\.indexOf\(key\) === -1/);
});

test("офлайн-часть воркера выключена в деве", () => {
  const { route } = workerSource();
  assert.match(route, /process\.env\.NODE_ENV === "production" \|\| process\.env\.OFFLINE_SW_IN_DEV === "1"/);
});

test("статичные страницы запуска знают кэш копии и отметку по тем же именам", () => {
  // start.html держит инлайновую копию (заставка не должна ждать сеть на
  // загрузку файла скриптом), orders-link.js — общий файл для двух других
  // страниц, и это единственные места, где имена объявлены буквально.
  for (const path of ["public/pwa/start.html", "public/pwa/orders-link.js"]) {
    const html = read(path);
    assert.ok(html.includes(`'${OFFLINE_SHELL_CACHE}'`), `${path}: другое имя кэша копии`);
    assert.ok(html.includes(`'${OFFLINE_PAGES[0]}'`), `${path}: другой адрес заказов`);
    assert.ok(html.includes(`'${UNREACHABLE_MARK}'`), `${path}: другое имя отметки`);
  }
  // offline.html и need-network.html подключают тот же файл скриптом, а не
  // держат вторую копию: второй caches.open(...) здесь — это расхождение.
  for (const path of ["public/pwa/offline.html", "public/pwa/need-network.html"]) {
    const html = read(path);
    assert.ok(html.includes('<script src="/pwa/orders-link.js">'), `${path}: не подключает orders-link.js`);
    assert.equal(html.includes("caches.open("), false, `${path}: держит вторую копию скрипта`);
  }
});

test("адрес воркера объявлен один раз и кабинет его регистрирует", () => {
  assert.equal(SERVICE_WORKER_URL, "/sw.js");
  assert.match(read("src/components/site/PublicRuntime.tsx"), /SERVICE_WORKER_URL/);
  assert.match(read("src/components/site/ServiceWorkerRegistration.tsx"), /register\(SERVICE_WORKER_URL\)/);
  assert.match(read("src/components/cabinet/CabinetShell.tsx"), /<ServiceWorkerRegistration \/>/);
});

/**
 * Маленькая замена Cache Storage для behavioural-теста ниже. Ключи хранятся
 * абсолютным URL — как в настоящем Cache API, — иначе `new URL(request.url)`
 * внутри воркера падает на относительном пути.
 */
function makeFakeCaches() {
  const ORIGIN = "https://example.test";
  const buckets = new Map();
  function bucket(name) {
    if (!buckets.has(name)) buckets.set(name, new Map());
    return buckets.get(name);
  }
  function keyFor(request) {
    const raw = typeof request === "string" ? request : request.url;
    return raw.startsWith("http") ? raw : ORIGIN + raw;
  }
  function makeCache(name) {
    const map = bucket(name);
    return {
      match: (request) => Promise.resolve(map.get(keyFor(request))),
      put: (request, response) => {
        map.set(keyFor(request), response);
        return Promise.resolve();
      },
      delete: (request) => Promise.resolve(map.delete(keyFor(request))),
      keys: () => Promise.resolve(Array.from(map.keys()).map((url) => ({ url }))),
    };
  }
  return {
    open: (name) => Promise.resolve(makeCache(name)),
    match: (request, options) => {
      const key = keyFor(request);
      if (options && options.cacheName) return Promise.resolve(bucket(options.cacheName).get(key));
      for (const name of buckets.keys()) {
        const hit = bucket(name).get(key);
        if (hit) return Promise.resolve(hit);
      }
      return Promise.resolve(undefined);
    },
  };
}

/**
 * Запускает исходник воркера в изолированном контексте node:vm. Подписки
 * воркера складываются в `context.listeners`, адрес вкладки-клиента задаёт
 * `clientUrl`, конфиг можно подправить (`config`), например сжать таймаут.
 */
function runWorkerScript(worker, fakeCaches, fetchImpl, { clientUrl, config } = {}) {
  const listeners = {};
  const context = {
    self: {
      addEventListener: (type, listener) => {
        listeners[type] = listener;
      },
      location: { origin: "https://example.test" },
      clients: {
        get: () => Promise.resolve(clientUrl ? { url: clientUrl } : undefined),
      },
    },
    listeners,
    caches: fakeCaches,
    fetch: fetchImpl,
    URL,
    Response,
    setTimeout,
    clearTimeout,
  };
  vm.createContext(context);
  const source = worker
    .replace("__OFFLINE_CONFIG__", JSON.stringify({ ...OFFLINE_WORKER_CONFIG, enabled: true, ...config }))
    .replace("__PUSH_SILENCE__", JSON.stringify(PUSH_SILENCE_CONFIG));
  new vm.Script(source).runInContext(context);
  return context;
}

/** Ответ со свойствами, которых `new Response` в Node не выставляет. */
function fakePage(html, { ok = true, redirected = false, type = "basic" } = {}) {
  return { ok, redirected, type, status: ok ? 200 : 500, text: () => Promise.resolve(html) };
}

test("страница просит снять копию: воркер кладёт только свою страницу и без редиректа", async () => {
  const { worker } = workerSource();
  const html = '<script src="/_next/static/chunks/app.js"></script>';

  async function dispatch(message, pageResponse) {
    const fakeCaches = makeFakeCaches();
    const fetched = [];
    const context = runWorkerScript(worker, fakeCaches, (input, init) => {
      const url = typeof input === "string" ? input : input.url;
      fetched.push({ url, init });
      if (url === "/orders") return Promise.resolve(pageResponse);
      return Promise.resolve(new Response("", { status: 200 }));
    });
    const pending = [];
    context.listeners.message({ data: message, waitUntil: (promise) => pending.push(promise) });
    await Promise.all(pending);
    const shell = await fakeCaches.open(OFFLINE_SHELL_CACHE);
    return { shell, fetched, pending };
  }

  // Своя страница, ответ ok: копия лежит вместе с чанком.
  {
    const { shell, fetched } = await dispatch(
      { type: OFFLINE_WORKER_CONFIG.saveShellMessage, path: "/orders" },
      fakePage(html),
    );
    assert.equal(await (await shell.match("/orders")).text(), html);
    assert.ok(await shell.match("/_next/static/chunks/app.js"));
    // Объект пришёл из контекста vm: сравнение по содержимому, а не по прототипу.
    assert.equal(JSON.stringify(fetched[0]), JSON.stringify({ url: "/orders", init: { credentials: "same-origin" } }));
  }

  // Редирект гейта (вход, онбординг) копией не становится.
  {
    const { shell } = await dispatch(
      { type: OFFLINE_WORKER_CONFIG.saveShellMessage, path: "/orders" },
      fakePage(html, { redirected: true }),
    );
    assert.equal(await shell.match("/orders"), undefined);
  }

  // Адрес не из списка страниц без сети и чужое сообщение: воркер не идёт в сеть.
  for (const message of [
    { type: OFFLINE_WORKER_CONFIG.saveShellMessage, path: "/products" },
    { type: "other", path: "/orders" },
    null,
  ]) {
    const { shell, fetched, pending } = await dispatch(message, fakePage(html));
    assert.equal(fetched.length, 0, `воркер пошёл в сеть на ${JSON.stringify(message)}`);
    assert.equal(pending.length, 0);
    assert.equal(await shell.match("/products"), undefined);
  }
});

test("миниатюра: одна загрузка, и перехват только у страниц из копии", async () => {
  const { worker } = workerSource();
  const THUMB = `${OFFLINE_WORKER_CONFIG.thumbOrigin}/b/1_thumb.webp`;

  /** Прогон через обработчик fetch: respondWith обязан быть вызван синхронно. */
  async function run({ clientUrl, respond, config }) {
    const calls = [];
    const context = runWorkerScript(
      worker,
      makeFakeCaches(),
      (input, init) => {
        calls.push({ input, init });
        return respond(calls.length);
      },
      { clientUrl, config },
    );
    let responded = null;
    const request = { url: THUMB, method: "GET", mode: "no-cors" };
    context.listeners.fetch({
      request,
      clientId: "client-1",
      respondWith: (promise) => {
        responded = promise;
      },
      waitUntil: () => {},
    });
    assert.ok(responded, "respondWith не вызван синхронно");
    return { calls, result: await responded, request };
  }

  // Публичная страница: запрос проходит как есть, ровно одним походом.
  {
    const original = new Response("img", { status: 200 });
    const { calls, result, request } = await run({
      clientUrl: "https://example.test/products",
      respond: () => Promise.resolve(original),
    });
    assert.equal(calls.length, 1);
    assert.equal(calls[0].input, request);
    assert.equal(result, original);
  }

  // Страница из копии, не-ok: ответ отдаётся как есть, второй загрузки нет.
  {
    const missing = new Response("", { status: 404 });
    const { calls, result } = await run({
      clientUrl: "https://example.test/orders",
      respond: () => Promise.resolve(missing),
    });
    assert.equal(calls.length, 1);
    assert.equal(JSON.stringify(calls[0].init), JSON.stringify({ mode: "cors", credentials: "omit" }));
    assert.equal(result, missing);
  }

  // Страница из копии, таймаут и копии нет: тот же ответ, что уже был в пути.
  {
    const slow = new Response("img", { status: 200 });
    const { calls, result } = await run({
      clientUrl: "https://example.test/orders",
      config: { thumbTimeoutMs: 5 },
      respond: () => new Promise((resolve) => setTimeout(() => resolve(slow), 40)),
    });
    assert.equal(calls.length, 1);
    assert.equal(result, slow);
  }
});

test("копия не затирается битой: сохраняется только когда все закреплённые файлы легли в кеш", async () => {
  const { worker } = workerSource();
  const html =
    '<script src="/_next/static/chunks/app.js"></script>' +
    '<script src="/_next/static/chunks/vendor.js"></script>';

  // (a) оба файла отвечают ok: страница сохраняется, устаревшая запись стёрта.
  {
    const fakeCaches = makeFakeCaches();
    const shell = await fakeCaches.open(OFFLINE_SHELL_CACHE);
    await shell.put("/orders", new Response("stale-page"));
    await shell.put("/_next/static/chunks/stale.js", new Response("stale-chunk"));
    const context = runWorkerScript(worker, fakeCaches, () =>
      Promise.resolve(new Response("", { status: 200 })),
    );
    await context.saveShell("/orders", new Response(html));
    assert.equal(await (await shell.match("/orders")).text(), html);
    assert.ok(await shell.match("/_next/static/chunks/app.js"));
    assert.ok(await shell.match("/_next/static/chunks/vendor.js"));
    assert.equal(await shell.match("/_next/static/chunks/stale.js"), undefined);
  }

  // (b) один файл падает по сети: старая страница и её файлы остаются целыми,
  // новая страница не сохраняется.
  {
    const fakeCaches = makeFakeCaches();
    const shell = await fakeCaches.open(OFFLINE_SHELL_CACHE);
    await shell.put("/orders", new Response("old-page"));
    await shell.put("/_next/static/chunks/old-chunk.js", new Response("old-chunk-content"));
    const context = runWorkerScript(worker, fakeCaches, (input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.endsWith("vendor.js")) return Promise.reject(new Error("network down"));
      return Promise.resolve(new Response("", { status: 200 }));
    });
    await assert.rejects(() => context.saveShell("/orders", new Response(html)));
    assert.equal(await (await shell.match("/orders")).text(), "old-page");
    assert.equal(
      await (await shell.match("/_next/static/chunks/old-chunk.js")).text(),
      "old-chunk-content",
    );
  }

  // (c) один файл отвечает 404: регулярка иногда ловит путь, которого уже нет,
  // и это не повод блокировать сохранение навсегда.
  {
    const fakeCaches = makeFakeCaches();
    const context = runWorkerScript(worker, fakeCaches, (input) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.endsWith("vendor.js")) return Promise.resolve(new Response("", { status: 404 }));
      return Promise.resolve(new Response("", { status: 200 }));
    });
    await context.saveShell("/orders", new Response(html));
    const shell = await fakeCaches.open(OFFLINE_SHELL_CACHE);
    assert.equal(await (await shell.match("/orders")).text(), html);
    assert.ok(await shell.match("/_next/static/chunks/app.js"));
    assert.equal(await shell.match("/_next/static/chunks/vendor.js"), undefined);
  }
});

test("копию стирает каждый выход из сессии", () => {
  const auth = read("src/lib/auth-client.ts");
  const body = (name) =>
    auth.match(new RegExp(`export (?:async )?function ${name}\\([\\s\\S]*?\\n\\}`))?.[0] ?? "";
  assert.match(auth, /from "\.\/offline-data"/);
  // logoutAndLeave зовёт closeSession, поэтому стирание в closeSession
  // покрывает оба выхода.
  const closeSessionBody = body("closeSession");
  assert.match(closeSessionBody, /await clearOfflineData\(\)/);
  // Стирание до запроса не спасает от того, что уже был в пути с живой кукой:
  // такой запрос дописывает копию заново, пока сервер ещё не ответил на
  // logout. Второе стирание обязано стоять после fetch("/api/auth/logout".
  const clearCalls = closeSessionBody.match(/await clearOfflineData\(\)/g) ?? [];
  assert.ok(clearCalls.length >= 2, "closeSession обязан стирать копию дважды");
  const fetchIndex = closeSessionBody.indexOf('fetch("/api/auth/logout"');
  const lastClearIndex = closeSessionBody.lastIndexOf("await clearOfflineData()");
  assert.ok(fetchIndex >= 0, "closeSession обязан звать /api/auth/logout");
  assert.ok(lastClearIndex > fetchIndex, "второе стирание обязано идти после ответа на logout");
  assert.match(body("logoutAndLeave"), /await closeSession\(\)/);
  // Выход и чужой вход в соседней вкладке.
  const watchBody = body("watchAuthSignals");
  assert.match(watchBody, /void clearOfflineData\(\)/);
  // Запрос, ушедший до сигнала, мог получить живую куку и дописать копию уже
  // после первого стирания: второе стирание отложено на срок дольше таймаута
  // api-запроса.
  assert.match(watchBody, /setTimeout\(\(\) => void clearOfflineData\(\), API_TIMEOUT_MS \+ 1000\)/);
  // Вход под тем же человеком возвращает вкладку к жизни и стирать копию не
  // должен: это ранний возврат, а не выход.
  const sameUserBlock = watchBody.match(
    /if \(signal\.kind === "login" && ownUserId !== null && signal\.userId === ownUserId\) \{[\s\S]*?\n {4}\}/,
  )?.[0];
  assert.ok(sameUserBlock, "не нашли ветку входа под тем же человеком");
  assert.doesNotMatch(sameUserBlock, /clearOfflineData/);
  // Экран отключённого аккаунта уходит общим выходом: копию стирает
  // `closeSession` (проверено выше), он же говорит соседним вкладкам.
  assert.match(read("src/app/account-disabled/AccountDisabledClient.tsx"), /logoutAndLeave\(/);
});

test("вход стирает копию заказов: без этого она могла бы остаться от прежнего аккаунта", () => {
  const auth = read("src/lib/auth-client.ts");
  const redirectBody = auth.match(
    /export async function redirectAfterAuth\([\s\S]*?\n\}/,
  )?.[0];
  assert.ok(redirectBody, "не нашли redirectAfterAuth");
  const loginIndex = redirectBody.indexOf('signalAuth({ kind: "login"');
  const clearIndex = redirectBody.indexOf("await clearOfflineData()");
  assert.ok(loginIndex >= 0, "redirectAfterAuth обязан звать signalAuth({ kind: \"login\" })");
  assert.ok(clearIndex > loginIndex, "стирание копии обязано идти после сигнала входа");
});

test("стирание не трогает кэш чанков: там нет ничего личного", () => {
  const data = read("src/lib/offline-data.ts");
  assert.match(data, /OFFLINE_SHELL_CACHE/);
  assert.match(data, /OFFLINE_THUMBS_CACHE/);
  assert.match(data, /OFFLINE_DB/);
  assert.doesNotMatch(data, /OFFLINE_STATIC_CACHE/);
});

test("без связи кнопки записи неактивны во всех карточках заказа", () => {
  for (const path of [
    "src/app/orders/OrderDetail.tsx",
    "src/app/orders/ItemsCard.tsx",
    "src/app/orders/NoteCard.tsx",
    "src/app/orders/DeliveryCard.tsx",
    "src/app/orders/CallForm.tsx",
    "src/app/orders/OtherOrdersCard.tsx",
  ]) {
    const source = read(path);
    assert.match(source, /useConnection\(\)/, `${path}: не знает о связи`);
    assert.match(source, /disabled=\{[^}]*offline/, `${path}: кнопка записи активна без связи`);
  }
});

test("открытая карточка попадает в копию, несохранённая говорит об этом словами", () => {
  const detail = read("src/app/orders/OrderDetail.tsx");
  assert.match(detail, /saveDetail\(data, detailKey\(data\), true\)/);
  assert.match(detail, /Этот заказ не сохранён на телефоне\. Откроется, когда появится сеть\./);
});

test("каркас, ссылки меню и жест панели спрашивают про работу без сети одно правило", () => {
  const connection = read("src/components/cabinet/useConnection.ts");
  const link = read("src/components/cabinet/NavLink.tsx");
  const nav = read("src/components/cabinet/BottomNav.tsx");
  const chrome = read("src/components/cabinet/CabinetChrome.tsx");
  const guard = connection.match(/export function allowNavigation\([\s\S]*?\n\}/)?.[0];
  assert.ok(guard, "нет allowNavigation в useConnection.ts");
  assert.match(guard, /isOfflinePage\(href\)/);
  assert.match(guard, /blockSection\(href\)/);
  assert.match(guard, /releaseSection\(\)/);
  assert.match(link, /allowNavigation\(href\)/);
  assert.doesNotMatch(link, /blockSection|isUnreachable\(/, "NavLink решает сам, мимо allowNavigation");
  // Жест по панели зовёт роутер мимо ссылки: и он обязан спросить правило.
  // Второе правило, «несохранённое не бросать», спрашивается после первого.
  assert.match(
    nav,
    /if \(!allowNavigation\(href\)\) return;\s*if \(requestLeave\(href\)\) \{\s*router\.push\(href\);/,
  );
  assert.equal((nav.match(/router\.push\(/g) ?? []).length, 1, "BottomNav уводит роутером мимо правила");
  assert.match(chrome, /useConnection\(\)/);
  // Экран раздела не размонтируется, пока показан «нужна сеть».
  assert.match(chrome, /blockedHref \? "hidden" : "contents"/);
  // Каркас про заказы не знает.
  assert.doesNotMatch(chrome, /\/orders/);
});

test("страница заказов: копия документа по просьбе, связь снимается уходом, докачка офлайн не включает", () => {
  const orders = read("src/app/orders/OrdersClient.tsx");
  assert.match(orders, /postMessage\(\{ type: SAVE_SHELL_MESSAGE, path \}\)/);
  assert.match(orders, /OFFLINE_PAGES\.find\(/);
  // Уход снимает «сервер недоступен», а ответ, повисший до таймаута и пришедший
  // уже после ухода, не возвращает его обратно.
  assert.match(orders, /mounted\.current = true;\s*return \(\) => \{\s*mounted\.current = false;\s*resetConnection\(\);/);
  assert.match(orders, /\} catch \(err\) \{\s*if \(my !== seq\.current \|\| !mounted\.current\) return;/);
  assert.match(orders, /isFreshMark\(await readUnreachableMark\(\), Date\.now\(\)\)\) \{\s*if \(!mounted\.current\) return;\s*failures\.current/);
  const sync = orders.match(/const syncDetails = useCallback\([\s\S]*?\n {2}\}, \[writeList\]\);/)?.[0];
  assert.ok(sync, "не нашли syncDetails");
  assert.doesNotMatch(sync, /reportUnreachable/, "фоновая докачка переводит весь кабинет в офлайн");
});

test("без связи кабинет сам сторожит сеть, а вернувшуюся объявляет словами", () => {
  const connection = read("src/components/cabinet/useConnection.ts");
  const body = (name) =>
    connection.match(new RegExp(`export function ${name}\\([\\s\\S]*?\\n\\}`))?.[0] ?? "";

  // Дозор поднимается вместе с офлайном и снимается первым же ответом: иначе
  // о возвращении связи узнавал бы только опрос списка, редеющий до 30 секунд.
  assert.match(connection, /REACHABILITY_PROBE_URL/, "дозор спрашивает не общий адрес пробы");
  assert.match(connection, /PROBE_INTERVAL_MS/);
  assert.match(body("reportUnreachable"), /startWatch\(\)/, "офлайн объявлен, а сеть никто не сторожит");
  assert.match(body("reportReachable"), /stopWatch\(\)/, "сервер ответил, а дозор всё спрашивает");
  assert.match(body("resetConnection"), /stopWatch\(\)/);

  // Право объявлять офлайн у дозора нет: одна зависшая проба это ещё не
  // «сервер недоступен», это по-прежнему решает опрос списка.
  const probe = connection.match(/function probe\(\)[\s\S]*?\n\}/)?.[0];
  assert.ok(probe, "не нашли probe в useConnection.ts");
  assert.doesNotMatch(probe, /reportUnreachable/, "проба переводит кабинет в офлайн");
  assert.match(probe, /response\.ok/, "5xx от nginx поверх лежащего бэкенда считается связью");
  assert.match(probe, /cache: "no-store"/, "ответ из кэша сойдёт за связь");

  // Экран «нужна сеть» снимает каркас, а не ответ сервера: сбрось его здесь —
  // и человека без единого слова выбросило бы обратно в заказы.
  assert.doesNotMatch(body("reportReachable"), /blockedHref/);
  assert.match(body("resetConnection"), /blockedHref: null/, "ушедшая страница оставляет экран запертым");

  const chrome = read("src/components/cabinet/CabinetChrome.tsx");
  assert.match(chrome, /Связь восстановлена/, "связь вернулась молча");
  assert.match(
    chrome,
    /releaseSection\(\);\s*passRestoredNotice\(\);\s*router\.push\(blockedHref\);/,
    "запертый раздел не открывается сам, или тост о связи уезжает вместе со старой страницей",
  );
  // Тосты живут в провайдере страницы: переданное сообщение обязан забрать
  // каркас новой страницы, иначе после перехода оно не показывается вовсе.
  assert.match(chrome, /if \(takeRestoredNotice\(\)\) showToast\(RESTORED_NOTICE\)/, "переданный тост никто не показывает");
  // Экран «нужна сеть» обещает, что ждать имеет смысл.
  assert.match(read("src/components/cabinet/NeedNetwork.tsx"), /Проверяем связь/);
});

test("страница «нужна сеть» в приложении дожидается связи сама, и теми же числами", () => {
  const page = read("public/pwa/need-network.html");
  // Статичному HTML импортировать нечем, поэтому имя ручки и оба срока он
  // повторяет строками. Разъедутся — человек в установленном приложении будет
  // ждать связи по другим правилам, чем человек в кабинете.
  assert.match(page, new RegExp(`PROBE_URL = '${REACHABILITY_PROBE_URL}'`), "проба спрашивает не ту ручку");
  assert.match(page, new RegExp(`PROBE_TIMEOUT = ${PROBE_TIMEOUT_MS};`));
  assert.match(page, new RegExp(`POLL_INTERVAL = ${PROBE_INTERVAL_MS};`));
  assert.match(page, /setInterval\(probe, POLL_INTERVAL\)/, "проба одноразовая: карточка так и останется на экране");
  assert.match(page, /addEventListener\('online', probe\)/);
  // Ответил сервер — уходим туда, куда шли: воркер подставил эту страницу
  // вместо навигации, и адрес остался прежним.
  assert.match(page, /location\.reload\(\)/);
  assert.match(page, /location\.replace\('\/pwa\/launch'\)/, "нет выхода из петли, когда пришли по адресу самой страницы");
});

test("каждый сигнал входа стирает копию, и сигнал пишет только auth-client", () => {
  const auth = read("src/lib/auth-client.ts");
  const needle = 'signalAuth({ kind: "login"';
  let from = auth.indexOf(needle);
  assert.ok(from >= 0, "в auth-client.ts нет сигнала входа");
  while (from >= 0) {
    // Конец функции верхнего уровня: закрывающая скобка в начале строки.
    const end = auth.indexOf("\n}", from);
    const rest = auth.slice(from, end === -1 ? undefined : end);
    assert.match(rest, /await clearOfflineData\(\)/, `сигнал входа на ${from} не стирает копию`);
    from = auth.indexOf(needle, from + needle.length);
  }

  const walk = (dir) =>
    readdirSync(join(ROOT, dir), { withFileTypes: true }).flatMap((entry) => {
      const path = `${dir}/${entry.name}`;
      return entry.isDirectory() ? walk(path) : [path];
    });
  const others = walk("src").filter(
    (path) => path !== "src/lib/auth-client.ts" && read(path).includes("buildshop:auth:signal"),
  );
  assert.deepEqual(others, [], "сигнал входа пишут мимо auth-client.ts, и копию там никто не сотрёт");
});

/**
 * Push при открытой вкладке. Воркер молчит, только когда видна вкладка этого же
 * сайта и движок — Chromium; в остальных случаях (Safari, Firefox, ошибка опроса,
 * вкладка скрыта) уведомление показывается: иначе браузер снимает подписку.
 */
async function dispatchPush({ userAgent, windows, matchAllFails = false, tag = "procurement-request-1" }) {
  const { worker } = workerSource();
  const listeners = {};
  const shown = [];
  const context = {
    self: {
      addEventListener: (type, listener) => {
        listeners[type] = listener;
      },
      location: { origin: "https://example.test" },
      navigator: { userAgent },
      registration: {
        showNotification: (title, options) => {
          shown.push({ title, options });
          return Promise.resolve();
        },
      },
      clients: {
        matchAll: (options) => {
          assert.equal(JSON.stringify(options), JSON.stringify({ type: "window", includeUncontrolled: true }));
          return matchAllFails ? Promise.reject(new Error("boom")) : Promise.resolve(windows);
        },
      },
    },
    caches: makeFakeCaches(),
    fetch: () => Promise.reject(new Error("no network in test")),
    URL,
    Response,
    setTimeout,
    clearTimeout,
  };
  vm.createContext(context);
  const source = worker
    .replace("__OFFLINE_CONFIG__", JSON.stringify({ ...OFFLINE_WORKER_CONFIG, enabled: true }))
    .replace("__PUSH_SILENCE__", JSON.stringify(PUSH_SILENCE_CONFIG));
  new vm.Script(source).runInContext(context);
  const pending = [];
  listeners.push({
    data: { json: () => ({ title: "Новая заявка на товары", url: "/procurement/1", tag }) },
    waitUntil: (promise) => pending.push(promise),
  });
  await Promise.all(pending);
  return shown;
}

const CHROME_UA =
  "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";
const SAFARI_UA =
  "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15";
const FIREFOX_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) Gecko/20100101 Firefox/133.0";
const IOS_CHROME_UA =
  "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/131.0 Mobile/15E148 Safari/604.1";
const VISIBLE = [{ url: "https://example.test/products", visibilityState: "visible" }];
const HIDDEN = [{ url: "https://example.test/products", visibilityState: "hidden" }];

test("push: видимая вкладка сайта в Chromium — без системного уведомления", async () => {
  assert.equal((await dispatchPush({ userAgent: CHROME_UA, windows: VISIBLE })).length, 0);
});

test("push: вкладка скрыта или окон нет — уведомление показывается", async () => {
  assert.equal((await dispatchPush({ userAgent: CHROME_UA, windows: HIDDEN })).length, 1);
  assert.equal((await dispatchPush({ userAgent: CHROME_UA, windows: [] })).length, 1);
});

test("push: видимая вкладка не в кабинете — уведомление показывается", async () => {
  // Публичная половина, вход и онбординг: сокета и плашки там нет, событие не увидеть.
  for (const url of ["https://example.test/", "https://example.test/login", "https://example.test/expert/setup", "https://example.test/productsx"]) {
    const shown = await dispatchPush({ userAgent: CHROME_UA, windows: [{ url, visibilityState: "visible" }] });
    assert.equal(shown.length, 1, url);
  }
  const designer = [{ url: "https://example.test/expert/portfolio/3/edit", visibilityState: "visible" }];
  const offer = await dispatchPush({ userAgent: CHROME_UA, windows: designer, tag: "procurement-offer-7" });
  assert.equal(offer.length, 0);
});

test("push без двойника на экране звучит всегда: «Вас выбрали», заказ, без тега", async () => {
  for (const tag of ["procurement-won-7", "order-41", null]) {
    const shown = await dispatchPush({ userAgent: CHROME_UA, windows: VISIBLE, tag });
    assert.equal(shown.length, 1, String(tag));
  }
});

test("каждая страница с каркасом кабинета учтена в push-silence.ts", () => {
  const app = join(ROOT, "src/app");
  const pages = [];
  (function walk(dir) {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const full = join(dir, entry.name);
      if (entry.isDirectory()) walk(full);
      else if (entry.name === "page.tsx") pages.push(full);
    }
  })(app);
  const missing = [];
  for (const file of pages) {
    const text = readFileSync(file, "utf8");
    if (!/<(CabinetShell|ExpertShell)\b/.test(text)) continue;
    const route = file
      .slice(app.length, -"/page.tsx".length)
      .replace(/\/\([^)]+\)/g, "") || "/";
    if (!isCabinetPath(route)) missing.push(route);
  }
  assert.deepEqual(missing, [], "страницы кабинета вне CABINET_PREFIXES: push на них звучал бы поверх плашки");
  // Обратное: префикс без единой страницы — опечатка, которая ничего не разрешает.
  for (const prefix of CABINET_PREFIXES) {
    assert.ok(pages.some((file) => file.slice(app.length).startsWith(`${prefix}/`)), prefix);
  }
});

test("push: видимая вкладка чужого сайта не в счёт", async () => {
  const windows = [{ url: "https://other.test/", visibilityState: "visible" }];
  assert.equal((await dispatchPush({ userAgent: CHROME_UA, windows })).length, 1);
});

test("push: при сомнении показываем — Safari, Firefox, iOS, сбой опроса окон", async () => {
  for (const userAgent of [SAFARI_UA, FIREFOX_UA, IOS_CHROME_UA]) {
    const shown = await dispatchPush({ userAgent, windows: VISIBLE });
    assert.equal(shown.length, 1, userAgent);
  }
  const failed = await dispatchPush({ userAgent: CHROME_UA, windows: VISIBLE, matchAllFails: true });
  assert.equal(failed.length, 1);
  assert.equal(failed[0].title, "Новая заявка на товары");
  assert.equal(failed[0].options.data.url, "/procurement/1");
});
