import assert from "node:assert/strict";
import test from "node:test";

import { failureReason } from "../src/lib/fetch-failure.ts";

/**
 * Настройки Sentry фронта (NEC-589). Модуль читает окружение при импорте,
 * поэтому каждый случай грузит свою копию — по уникальному query.
 */
let copy = 0;
async function load(env) {
  const saved = {};
  for (const [key, value] of Object.entries(env)) {
    saved[key] = process.env[key];
    if (value === undefined) delete process.env[key];
    else process.env[key] = value;
  }
  try {
    return await import(`../src/lib/sentry-config.ts?copy=${copy++}`);
  } finally {
    for (const [key, value] of Object.entries(saved)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
  }
}

test("сборка из CI (есть release) пишет в боевой проект", async () => {
  const cfg = await load({ NEXT_PUBLIC_SENTRY_RELEASE: "abc123", NEXT_PUBLIC_SENTRY_DSN: undefined });
  assert.equal(cfg.SENTRY_RELEASE, "abc123");
  assert.match(cfg.SENTRY_DSN, /errors\.erablaga\.ru\/5$/);
});

test("локальная сборка без release в боевой проект не пишет", async () => {
  const cfg = await load({ NEXT_PUBLIC_SENTRY_RELEASE: undefined, NEXT_PUBLIC_SENTRY_DSN: undefined });
  assert.equal(cfg.SENTRY_RELEASE, undefined);
  assert.equal(cfg.SENTRY_DSN, undefined);
});

test("пустой DSN выключает отчёты даже у сборки из CI (e2e)", async () => {
  const cfg = await load({ NEXT_PUBLIC_SENTRY_RELEASE: "abc123", NEXT_PUBLIC_SENTRY_DSN: "" });
  assert.equal(cfg.SENTRY_DSN, undefined);
});

test("явный DSN работает и без release", async () => {
  const cfg = await load({ NEXT_PUBLIC_SENTRY_RELEASE: undefined, NEXT_PUBLIC_SENTRY_DSN: "http://k@localhost/1" });
  assert.equal(cfg.SENTRY_DSN, "http://k@localhost/1");
});

test("карточки товара и статьи на сервере пишутся чаще остального", async () => {
  const { serverTracesSampler } = await load({});
  assert.equal(serverTracesSampler({ name: "GET /catalog/[slug]" }), 0.3);
  assert.equal(serverTracesSampler({ name: "Page.generateMetadata (/(public)/catalog/[slug])" }), 0.3);
  assert.equal(serverTracesSampler({ name: "GET /articles/[slug]" }), 0.3);
  assert.equal(serverTracesSampler({ name: "GET /account" }), 0.05);
});

test("«да» родителя сервер дописывает, «нет» не наследуется", async () => {
  const { serverTracesSampler, browserTracesSampler } = await load({});
  assert.equal(serverTracesSampler({ name: "GET /account", parentSampled: true }), 1);
  assert.equal(serverTracesSampler({ name: "GET /catalog/x", parentSampled: false }), 0.3);
  assert.equal(browserTracesSampler({ name: "/", parentSampled: false }), 0.05);
  // Браузер решение SSR не наследует: иначе 30% сервера на /catalog/ стали
  // бы 30% загрузок в браузере.
  assert.equal(browserTracesSampler({ name: "/catalog/[slug]", parentSampled: true }), 0.05);
});

test("оборванный поток RSC в браузере не шлётся, прочие ошибки React шлются", async () => {
  const { SENTRY_IGNORE_ERRORS } = await load({});
  const ignored = (message) => SENTRY_IGNORE_ERRORS.some((re) => re.test(message));
  assert.ok(ignored("Minified React error #412; visit https://react.dev/errors/412 for the full message"));
  assert.ok(!ignored("Minified React error #418; visit https://react.dev/errors/418 for the full message"));
  assert.ok(!ignored("Minified React error #4120; visit https://react.dev/errors/4120"));
});

test("эхо серверной ошибки и мост MRAID рекламного WebView не шлются", async () => {
  const { SENTRY_IGNORE_ERRORS } = await load({});
  const ignored = (message) => SENTRY_IGNORE_ERRORS.some((re) => re.test(message));
  assert.ok(ignored("Minified React error #441; visit https://react.dev/errors/441 for the full message"));
  assert.ok(ignored("Cannot read properties of undefined (reading 'fireChangeEvent')"));
  assert.ok(ignored("Cannot read properties of undefined (reading 'notifyReadyEvent')"));
  assert.ok(!ignored("Cannot read properties of undefined (reading 'price')"));
});

test("мосты WindVane и прочих рекламных WebView не шлются", async () => {
  const { SENTRY_IGNORE_ERRORS } = await load({});
  const ignored = (message) => SENTRY_IGNORE_ERRORS.some((re) => re.test(message));
  assert.ok(ignored("Cannot read properties of undefined (reading 'setIsViewable')"));
  assert.ok(ignored("Cannot read properties of undefined (reading 'fireEvent')"));
  assert.ok(ignored("undefined is not an object (evaluating 'window.WindVane.fireEvent')"));
  assert.ok(ignored("hookAppData is not defined"));
  assert.ok(!ignored("Cannot read properties of undefined (reading 'fireEventually')"));
});

test("следы подмешанного скрипта глушатся только в WebView", async () => {
  const { beforeSendBrowserError } = await load({});
  const webview =
    "Mozilla/5.0 (Linux; Android 14; 2409BRN2CY Build/UP1A.231005.007; wv) AppleWebKit/537.36 Chrome/155.0 Mobile Safari/537.36";
  const chrome = "Mozilla/5.0 (Linux; Android 14; 2409BRN2CY) AppleWebKit/537.36 Chrome/155.0 Mobile Safari/537.36";
  const event = (value, ua) => ({
    exception: { values: [{ value }] },
    request: { headers: { "User-Agent": ua } },
  });
  const hydration = "Minified React error #418; visit https://react.dev/errors/418?args[]=text&args[]= for the full message";
  const removeChild = "Failed to execute 'removeChild' on 'Node': The node to be removed is not a child of this node.";
  const script = "Invariant: Expected document.currentScript to be a <script> element. Received null instead.";

  for (const value of [hydration, removeChild, script]) {
    assert.equal(beforeSendBrowserError(event(value, webview)), null, value);
    assert.ok(beforeSendBrowserError(event(value, chrome)), value);
  }
  assert.ok(beforeSendBrowserError(event("Cannot read properties of null (reading 'id')", webview)));
});

test("перезапуск api-server на выкате не шлёт события, таймаут и HTTP-код шлют", async () => {
  const { SENTRY_SERVER_IGNORE_ERRORS } = await load({});
  const ignored = (message) => SENTRY_SERVER_IGNORE_ERRORS.some((re) => re.test(message));
  assert.ok(ignored("api-server не отдал товар 27136: fetch failed (ECONNREFUSED)"));
  assert.ok(ignored("Error: api-server не отдал статью 12: fetch failed (ENOTFOUND)"));
  // Сброс под нагрузкой и неизвестная причина — не перезапуск.
  assert.ok(!ignored("api-server не отдал товар 1: fetch failed (ECONNRESET)"));
  assert.ok(!ignored("api-server не отдал товар 1: fetch failed"));
  assert.ok(!ignored("api-server не отдал товар 27012: таймаут 4000 мс"));
  assert.ok(!ignored("api-server не отдал товар 5: HTTP 429"));
});

test("обезличенная копия ошибки рендера на сервере не шлётся", async () => {
  const { SENTRY_SERVER_IGNORE_ERRORS } = await load({});
  const ignored = (message) => SENTRY_SERVER_IGNORE_ERRORS.some((re) => re.test(message));
  // Так Next в проде пересказывает любую ошибку серверного компонента второй
  // раз, из слоя SSR; оригинал к этому моменту уже ушёл своим событием.
  assert.ok(
    ignored(
      "An error occurred in the Server Components render. The specific message is omitted in production " +
        "builds to avoid leaking sensitive details. A digest property is included on this error instance " +
        "which may provide additional details about the nature of the error.",
    ),
  );
  // Похожий текст внутри настоящей ошибки — не копия.
  assert.ok(!ignored("api-server не отдал товар 1: An error occurred in the Server Components render"));
});

test("закрытое посетителем соединение на сервере не шлётся", async () => {
  const { SENTRY_SERVER_IGNORE_ERRORS } = await load({});
  const ignored = (message) => SENTRY_SERVER_IGNORE_ERRORS.some((re) => re.test(message));
  assert.ok(ignored("The destination stream closed early."));
  assert.ok(!ignored("api-server не отдал товар 1: The destination stream closed early."));
});

test("причина отказа отличает таймаут от прочего", () => {
  const timeout = new Error("The operation was aborted due to timeout");
  timeout.name = "TimeoutError";
  assert.equal(failureReason(timeout, 4000), "таймаут 4000 мс");
  assert.equal(failureReason(new TypeError("fetch failed"), 4000), "fetch failed");
  const refused = new TypeError("fetch failed", { cause: Object.assign(new Error("connect"), { code: "ECONNREFUSED" }) });
  assert.equal(failureReason(refused, 4000), "fetch failed (ECONNREFUSED)");
  assert.equal(failureReason("строка", 4000), "строка");
});

test("имена SSR-транзакций сворачиваются к маршруту", async () => {
  const { normalizeTransactionName: n } = await load({});
  assert.equal(n("GET /catalog/12140-18-oboi-p-s-erismann-27343"), "GET /catalog/[slug]");
  assert.equal(n("GET /articles/kak-vybrat-plitku-12"), "GET /articles/[slug]");
  assert.equal(n("GET /p/Ab3dE"), "GET /p/[code]");
  assert.equal(n("GET /r/abc?x=1"), "GET /r/[ref]");
  assert.equal(n("GET /edit-product/55475"), "GET /edit-product/[id]");
  assert.equal(n("GET /admin/companies/62/products/7"), "GET /admin/companies/[id]/products/[id]");
  // Токен восстановления пароля не должен оказаться в имени транзакции.
  assert.equal(n("GET /recover-password/eyJhbGciOi.secret"), "GET /recover-password/[token]");
  // Сканеры — одна группа на все 404.
  assert.equal(n("GET /src/.env", 404), "GET 404");
  // Уже свёрнутое и не-HTTP не трогаем.
  assert.equal(n("GET /catalog/[slug]"), "GET /catalog/[slug]");
  assert.equal(n("Page.generateMetadata (/(public)/catalog/[slug])"), "Page.generateMetadata (/(public)/catalog/[slug])");
});

test("транзакция получает имя маршрута и source=route", async () => {
  const { beforeSendServerTransaction } = await load({});
  const ev = beforeSendServerTransaction({
    transaction: "GET /catalog/x-1",
    transaction_info: { source: "url" },
    contexts: { trace: { data: { "http.response.status_code": 200 } } },
  });
  assert.equal(ev.transaction, "GET /catalog/[slug]");
  assert.equal(ev.transaction_info.source, "route");
});

test("«не отдал товар N» — одна группа на причину, номер в теге", async () => {
  const { beforeSendServerError } = await load({});
  const fp = (value) => {
    const ev = beforeSendServerError({ exception: { values: [{ value }] } });
    return { fp: ev.fingerprint, tags: ev.tags };
  };
  const a = fp("api-server не отдал товар 33752: таймаут 4000 мс");
  const b = fp("api-server не отдал товар 28777: таймаут 4000 мс");
  assert.deepEqual(a.fp, b.fp);
  assert.equal(a.tags.product_id, "33752");
  assert.notDeepEqual(fp("api-server не отдал товар 1: HTTP 503").fp, a.fp);
  assert.equal(fp("api-server не отдал статью 5: HTTP 500").tags.article_id, "5");
  // Чужие ошибки не трогаем.
  assert.equal(fp("TypeError: x is undefined").fp, undefined);
});
