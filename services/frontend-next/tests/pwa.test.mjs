import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import vm from "node:vm";

import { PUSH_SILENCE_CONFIG } from "../src/lib/push-silence.ts";


const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const SERVICES = join(ROOT, "..");
const LEGACY_FRONTEND = join(SERVICES, "frontend");
const NGINX = join(SERVICES, "nginx", "default.conf");

function read(relativePath) {
  return readFileSync(join(ROOT, relativePath), "utf8");
}

test("frontend-next owns every active PWA entry point", () => {
  assert.ok(existsSync(join(ROOT, "src", "app", "manifest.ts")));
  assert.ok(existsSync(join(ROOT, "src", "app", "sw.js", "route.ts")));
  assert.ok(existsSync(join(ROOT, "public", "pwa", "start.html")));
  assert.ok(existsSync(join(ROOT, "public", "pwa", "offline.html")));
  assert.ok(existsSync(join(ROOT, "public", "pwa", "need-network.html")));
  assert.ok(existsSync(join(ROOT, "public", "pwa", "orders-link.js")));
  assert.ok(existsSync(join(ROOT, "public", "pwa", "splash-logo.png")));
  assert.ok(existsSync(join(ROOT, "public", "pwa", "icons", "icon-512.png")));

  assert.equal(existsSync(join(LEGACY_FRONTEND, "static", "manifest.json")), false);
  assert.equal(existsSync(join(LEGACY_FRONTEND, "static", "sw.js")), false);
  assert.equal(existsSync(join(LEGACY_FRONTEND, "static", "pwa-start.html")), false);
});

test("metadata and runtime use the Next-owned PWA URLs", () => {
  const layout = read("src/app/(public)/layout.tsx");
  const manifest = read("src/app/manifest.ts");
  const splash = read("src/components/site/PwaSplash.tsx");

  assert.match(layout, /manifest: "\/manifest\.webmanifest"/);
  assert.match(layout, /apple: "\/pwa\/apple-touch-icon\.png"/);
  assert.match(manifest, /start_url: "\/pwa\/start\.html"/);
  assert.match(splash, /src="\/pwa\/splash-logo\.png"/);
});

test("значок объявлен корневым layout, а не только публичной половиной", () => {
  // Страницы кабинета и админки лежат под корневым layout, а не в группе
  // `(public)`. Пока `icons` стоял в одной публичной оболочке, ни одна из них
  // не отдавала `<link rel="icon">` вовсе, и вкладка оставалась с пустым
  // значком. Глазами это ловится плохо: браузер сам просит `/favicon.ico` у
  // корня, отвечает тот 200, и на «своей» машине всё выглядит правильно.
  const root = read("src/app/layout.tsx");
  const shared = read("src/lib/site-icons.ts");
  const publicLayout = read("src/app/(public)/layout.tsx");

  assert.match(
    shared,
    /export const FAVICON = "\/favicon\.ico";/,
    "site-icons.ts перестал объявлять путь к значку",
  );
  assert.match(
    root,
    /icons:\s*\{\s*icon:\s*FAVICON\s*\}/,
    "корневой layout не объявляет значок: кабинет и админка снова без него",
  );

  // Вложенный `icons` в Next заменяет родительский целиком, поэтому публичная
  // половина обязана перечислить значок у себя. Строка при этом одна на оба
  // объявления — разъехаться им негде, и это тут и проверяется.
  for (const [name, text] of [
    ["src/app/layout.tsx", root],
    ["src/app/(public)/layout.tsx", publicLayout],
  ]) {
    assert.doesNotMatch(
      text,
      /icon:\s*"\/favicon\.ico"/,
      `${name}: путь к значку записан строкой вместо FAVICON — вторая копия`,
    );
  }
});

test("generated service worker is valid JavaScript and serves cached startup before network", () => {
  const route = read("src/app/sw.js/route.ts");
  const worker = route.match(/String\.raw`([\s\S]*?)`;\s*\n\s*export const dynamic/)?.[1];

  assert.ok(worker, "worker source must be embedded in the route");
  assert.doesNotThrow(() => new vm.Script(worker));
  assert.match(worker, /const START_URL = '\/pwa\/start\.html'/);
  assert.match(worker, /PRECACHE_URLS = \[START_URL, OFFLINE_URL, NEED_NETWORK_URL, ORDERS_LINK_URL, SPLASH_LOGO_URL\]/);
  assert.match(worker, /url\.pathname === START_URL \|\| url\.pathname === LEGACY_START_URL/);
  assert.match(worker, /caches\.match\(START_URL\)/);
  assert.doesNotMatch(worker, /const APP_SHELL_URL/);
});

test("service worker показывает уведомление о заказе и открывает заказ по нажатию", async () => {
  const route = read("src/app/sw.js/route.ts");
  const worker = route.match(/String\.raw`([\s\S]*?)`;\s*\n\s*export const dynamic/)?.[1];
  assert.ok(worker, "worker source must be embedded in the route");

  const listeners = {};
  const shown = [];
  const opened = [];
  const navigated = [];
  let windows = [];
  const self = {
    location: new URL("https://erablaga.ru/sw.js"),
    addEventListener(type, handler) {
      listeners[type] = handler;
    },
    registration: {
      showNotification(title, options) {
        shown.push({ title, options });
        return Promise.resolve();
      },
    },
    clients: {
      matchAll() {
        return Promise.resolve(windows);
      },
      openWindow(url) {
        opened.push(url);
        return Promise.resolve(null);
      },
    },
  };
  const source = worker
    .replace("__OFFLINE_CONFIG__", JSON.stringify({ pages: ["/orders"] }))
    .replace("__PUSH_SILENCE__", JSON.stringify(PUSH_SILENCE_CONFIG));
  vm.runInNewContext(source, {
    self,
    URL,
    Response,
    caches: {},
    fetch: () => Promise.reject(new Error("offline")),
    setTimeout,
    clearTimeout,
    AbortController,
  });

  const dispatch = (type, event) => {
    let pending = Promise.resolve();
    listeners[type]({
      ...event,
      waitUntil(promise) {
        pending = promise;
      },
    });
    return pending;
  };

  await dispatch("push", {
    data: {
      json: () => ({ title: "Новый заказ №12", body: "«СтройДом» · 500,00 ₽", url: "/orders?order=12", tag: "order-12" }),
    },
  });
  assert.equal(shown.length, 1);
  assert.equal(shown[0].title, "Новый заказ №12");
  assert.equal(shown[0].options.tag, "order-12");
  // С тем же tag второе уведомление заменяет первое молча: без renotify
  // повторное «Проверить» и повторный push по заказу выглядят как «ничего не
  // пришло».
  assert.equal(shown[0].options.renotify, true);
  assert.equal(shown[0].options.data.url, "/orders?order=12");

  // Пустой push всё равно обязан что-то показать: воркер, который получил push
  // и промолчал, браузер лишает подписки.
  await dispatch("push", { data: null });
  assert.equal(shown.length, 2);

  const notification = (url) => ({ data: { url }, close() {} });

  await dispatch("notificationclick", { notification: notification("/orders?order=12") });
  assert.deepEqual(opened, ["https://erablaga.ru/orders?order=12"]);

  // Адрес из данных push не уводит с сайта.
  await dispatch("notificationclick", { notification: notification("https://evil.example/x") });
  assert.equal(opened[1], "https://erablaga.ru/orders");

  const siteWindow = (path, navigate) => ({
    url: "https://erablaga.ru" + path,
    focused: false,
    focus() {
      this.focused = true;
      return Promise.resolve(this);
    },
    navigate:
      navigate ||
      function (url) {
        navigated.push({ path, url });
        return Promise.resolve(this);
      },
  });

  // Окно на другой странице сайта не трогаем: там может быть недосохранённая
  // карточка товара. Заказ открывается в новом окне.
  const products = siteWindow("/products");
  windows = [products];
  await dispatch("notificationclick", { notification: notification("/orders?order=7") });
  assert.deepEqual(navigated, []);
  assert.equal(products.focused, false);
  assert.equal(opened[2], "https://erablaga.ru/orders?order=7");

  // Окно, где уже открыты заказы, переиспользуется, а не плодится новое, даже
  // если перед ним в списке стоит другая страница сайта.
  const orders = siteWindow("/orders");
  windows = [siteWindow("/products"), orders];
  await dispatch("notificationclick", { notification: notification("/orders?order=8") });
  assert.deepEqual(navigated, [{ path: "/orders", url: "https://erablaga.ru/orders?order=8" }]);
  assert.equal(orders.focused, true);
  assert.equal(opened.length, 3);

  // Окно нашлось (matchAll его вернул благодаря includeUncontrolled), но им
  // больше не управляет этот воркер: navigate() отклоняется. Уход по адресу
  // не должен потеряться — открываем новое окно тем же адресом.
  windows = [siteWindow("/orders", () => Promise.reject(new Error("uncontrolled")))];
  await dispatch("notificationclick", { notification: notification("/orders?order=9") });
  assert.deepEqual(opened, [
    "https://erablaga.ru/orders?order=12",
    "https://erablaga.ru/orders",
    "https://erablaga.ru/orders?order=7",
    "https://erablaga.ru/orders?order=9",
  ]);
});

test("cached startup document paints locally before navigating to the app", () => {
  const start = read("public/pwa/start.html");

  assert.match(start, /<style>[\s\S]*background: #2f7d32/);
  assert.match(start, /src="\/pwa\/splash-logo\.png"/);
  // Уход на приложение только по факту ответа origin: безусловный replace
  // отдавал экран навигации, которая при заблокированном origin не
  // завершалась, и заставка замирала до таймаута service worker.
  assert.match(start, /AbortController/);
  assert.match(start, /navigator\.onLine === false/);
  // Онлайн — не на главную, а на /pwa/launch: там сервер решает, чей это
  // запуск. Главная означала «нажми Войти» тому, у кого сессия жива.
  // Без связи: к копии заказов, если она есть, иначе на карточку «нет связи».
  assert.match(start, /ok \? '\/pwa\/launch' : offlineTarget\(\)/);
  assert.doesNotMatch(start, /requestAnimationFrame\([^)]*location\.replace/);
  assert.doesNotMatch(start, /<link[^>]+stylesheet/);
  assert.doesNotMatch(start, /<script[^>]+src=/);
});

test("every HTML splash covers the iOS safe area without revealing the page during exit", () => {
  const runtimeSplash = read("src/components/site/PwaSplash.tsx");
  const startupSplash = read("public/pwa/start.html");
  const offlineSplash = read("public/pwa/offline.html");

  for (const splash of [runtimeSplash, startupSplash, offlineSplash]) {
    assert.match(splash, /padding-top:\s*env\(safe-area-inset-top\)/);
  }
  assert.doesNotMatch(
    runtimeSplash,
    /#pwa-splash\.pwa-splash--out\s*\{[^}]*opacity:\s*0/,
  );
  assert.doesNotMatch(
    offlineSplash,
    /#offline-splash\.osp-out\s*\{[^}]*opacity:\s*0/,
  );
});

test("offline page recovers into the app, not into itself", () => {
  const offline = read("public/pwa/offline.html");

  // На своём адресе reload загружает офлайн-страницу заново, она снова видит
  // живой origin и снова перезагружается — бесконечно.
  assert.match(
    offline,
    /location\.pathname === '\/pwa\/offline\.html'[\s\S]{0,80}location\.replace\('\/pwa\/launch'\)/,
  );
});

test("installed app launches into the cabinet, not into the home page", () => {
  const launch = read("src/app/pwa/launch/page.tsx");

  // Роль → раздел спрашивается у общего home-path.ts: то же правило нужно
  // странице входа, и второй копии у него быть не должно.
  assert.match(launch, /from "@\/lib\/home-path"/);
  assert.match(launch, /homePathFor\(auth\.data\.user_type\)/);

  // Истёкшая кука access — обычное состояние запуска: живёт она час, а
  // приложение открывают раз в день. Обновить её может только api-server,
  // refresh лежит на пути /api/auth и до Next не доезжает.
  assert.match(launch, /\/api\/auth\/web-session\?next=\$\{next\}&anon=\$\{anon\}/);
  assert.match(launch, /encodeURIComponent\("\/pwa\/launch\?r=1"\)/);
  // Гостя web-session ведёт по `anon`: на самом первом запуске во вступление,
  // дальше на главную. Оба адреса кодируются, а не пишутся в строку: так уже
  // было с `%2F`, и второй адрес рядом разошёлся бы с первым по способу записи.
  assert.match(launch, /firstLaunch \? PWA_WELCOME_PATH : "\/"/);
  // Круг «launch → web-session → launch» обязан обрываться на втором заходе.
  assert.match(launch, /r === "1"/);

  // api-server обязан понимать `anon`, иначе гость при каждом запуске
  // упирается в форму входа вместо главной.
  const authRouter = readFileSync(
    join(SERVICES, "api-server", "app", "routers", "users.py"),
    "utf8",
  );
  assert.match(authRouter, /anon_url: str = Query\("", alias="anon"\)/);
  assert.match(
    authRouter,
    /anon_target = _safe_web_return_path\(anon_url\) if anon_url else _login_url\(target\)/,
  );
});

test("самый первый запуск открывает вступление, и показанное помнит сервер", () => {
  const launch = read("src/app/pwa/launch/page.tsx");
  const lib = read("src/lib/pwa-welcome.ts");
  const page = read("src/app/pwa/welcome/page.tsx");
  const client = read("src/app/pwa/welcome/WelcomeClient.tsx");
  const done = read("src/app/pwa/welcome/done/route.ts");

  // Развилка стоит на запуске, а не внутри кабинета: у запуска нет экрана, и
  // решение «вступление или кабинет» обязано быть принято до первого байта.
  // Спрашивается кука, потому что localStorage сервер не видит.
  assert.match(launch, /cookies\(\)\)\.has\(PWA_WELCOME_COOKIE\)/);
  assert.match(launch, /if \(firstLaunch\) redirect\(PWA_WELCOME_PATH\)/);
  assert.match(lib, /PWA_WELCOME_PATH = "\/pwa\/welcome"/);

  // Куку ставит ответ сервера. Записанную скриптом Safari режет до семи дней,
  // и вступление возвращалось бы на iPhone каждую неделю.
  assert.match(done, /export async function POST/);
  assert.match(done, /response\.cookies\.set\(\{[\s\S]*name: PWA_WELCOME_COOKIE/);
  assert.match(done, /maxAge: PWA_WELCOME_COOKIE_MAX_AGE/);
  assert.match(lib, /PWA_WELCOME_COOKIE_MAX_AGE = 60 \* 60 \* 24 \* 365/);
  assert.doesNotMatch(client, /document\.cookie/);
  assert.doesNotMatch(client, /localStorage/);
  // Обе кнопки, «Начать» и «Пропустить», уходят одной настоящей формой.
  assert.match(client, /<form id=\{FORM_ID\} method="post" action=\{PWA_WELCOME_DONE_PATH\}/);
  assert.match(lib, /PWA_WELCOME_DONE_PATH = "\/pwa\/welcome\/done"/);
  // Адрес после «Начать» приезжает из формы и обязан остаться на этом сайте.
  assert.match(done, /safeWelcomeNext\(form\.get\("next"\)\)/);
  assert.match(lib, /raw\.startsWith\("\/\/"\)/);

  // Куда уходить, вступление спрашивает у того же home-path.ts, что и запуск:
  // второй копии правила «роль → раздел» быть не должно.
  assert.match(page, /homePathFor\(auth\.data\.user_type\)/);
  // Гостю набор полный и кнопка «Войти»: на iPhone установленное приложение
  // не видит куки браузера, и первый запуск там всегда без сессии.
  assert.match(page, /welcomePagesFor\("everyone"\)/);
  assert.match(page, /next="\/login" finishLabel="Войти"/);
  // Мастеру не рассказывают про статьи и аналитику: этих разделов у него нет.
  assert.match(lib, /specialistRole === "master" \? "master" : "expert"/);
  const articles = lib.match(/key: "articles",\s*readers: \[([^\]]*)\]/);
  assert.ok(articles, "страницы про статьи нет");
  assert.doesNotMatch(articles[1], /master/);
  const analytics = lib.match(/key: "analytics",\s*readers: \[([^\]]*)\]/);
  assert.ok(analytics, "страницы про аналитику нет");
  assert.doesNotMatch(analytics[1], /master/);

  // Тексты для людей: без технических слов и без тире (правила интерфейсных
  // строк из CLAUDE.md). Проверяются только строки, не комментарии.
  const copy = lib.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
  const strings = [...copy.matchAll(/"([^"\n]*[А-Яа-яЁё][^"\n]*)"/g)].map((m) => m[1]);
  assert.ok(strings.length >= 12, "тексты вступления не нашлись");
  for (const line of strings) {
    assert.doesNotMatch(line, /—/, `тире в строке: ${line}`);
    assert.doesNotMatch(line, /PWA|push|standalone|браузер/i, `технический термин: ${line}`);
  }
});

test("splash edges are one flat colour everywhere they can be painted", () => {
  // Тёмный край градиента ложился дугой на нижнюю safe area и читался как
  // полоса чужого оттенка. Плоский край работает, только пока он совпадает у
  // всех, кто эту полосу красит: разметки заставки, фона <html>, theme-color
  // и манифеста.
  const EDGE = "#2f7d32";
  const GRADIENT = "radial-gradient(78% 34% at 50% 44%, #45a449 0%, #2f7d32 100%)";

  for (const path of [
    "public/pwa/start.html",
    "public/pwa/offline.html",
    "src/components/site/PwaSplash.tsx",
  ]) {
    const source = read(path);
    // Комментарии тёмный цвет называют по имени: он там объяснение, а не стиль.
    const code = source.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
    assert.ok(source.includes(GRADIENT), `${path} рисует общий градиент заставки`);
    assert.ok(source.includes(`background-color: ${EDGE}`), `${path} держит плоский край`);
    assert.equal(code.includes("#256827"), false, `${path} без тёмного края`);
  }

  const manifest = read("src/app/manifest.ts");
  assert.match(manifest, new RegExp(`background_color: "${EDGE}"`));
  assert.match(manifest, new RegExp(`theme_color: "${EDGE}"`));
  assert.match(read("public/pwa/start.html"), new RegExp(`theme-color" content="${EDGE}"`));
  assert.match(read("src/components/site/PublicRuntime.tsx"), new RegExp(`background: ${EDGE}`));

  // Системный launch screen iOS показывается перед разметкой — если его края
  // разойдутся с ней, смена документов видна скачком цвета.
  const generator = read("scripts/generate_pwa_startup_images.py");
  assert.match(generator, /\(1\.0, \(47, 125, 50\)\)/);
  assert.match(generator, /center_y = small_height \* 0\.44/);
  assert.match(generator, /radius_x = small_width \* 0\.78/);
  assert.match(generator, /radius_y = small_height \* 0\.34/);
});

test("standalone image contains public PWA assets", () => {
  const dockerfile = read("Dockerfile");
  assert.match(dockerfile, /\/app\/public \.\/public/);
});

test("nginx serves the worker from Next and migrates legacy URLs", () => {
  const nginx = readFileSync(NGINX, "utf8");

  assert.match(
    nginx,
    /location = \/sw\.js \{[\s\S]*buildshop-frontend-next[\s\S]*proxy_pass/,
  );
  assert.match(nginx, /location = \/static\/manifest\.json/);
  assert.match(
    nginx,
    /location = \/static\/pwa-start\.html \{[\s\S]*proxy_pass \$upstream_next\/pwa\/start\.html/,
  );
  assert.match(nginx, /manifest\.webmanifest/);
});

test("nginx upgrades the support websocket", () => {
  // Общий location /api/ не прокидывает Upgrade и рвёт соединение по
  // proxy_read_timeout 30s, поэтому у чата свой блок. Откатить сломанный
  // конфиг нечем — он не лежит ни в одном образе, — так что стережём его тут.
  const nginx = readFileSync(NGINX, "utf8");
  const block = nginx.match(
    /location = \/api\/support\/ws \{[\s\S]*?\n {4}\}/,
  );
  assert.ok(block, "нет блока location = /api/support/ws");
  assert.match(block[0], /proxy_http_version 1\.1;/);
  assert.match(block[0], /proxy_set_header Upgrade \$http_upgrade;/);
  assert.match(block[0], /proxy_set_header Connection "upgrade";/);
  // Больше, чем ws_ping_interval у uvicorn (20 с).
  assert.match(block[0], /proxy_read_timeout 90s;/);
});

test("nginx gives the feed probe its own timeout", () => {
  // Проба выгрузки Transistor качает 112 МБ товаров и четыре справочника —
  // в общие 30s блока /api/ это не укладывается, и наружу приезжает 504,
  // который экран показать не может: ответа нет вовсе. Конфиг nginx не лежит
  // ни в одном образе, откатывать его нечем, поэтому стережём здесь.
  //
  // Оба файла: dev.conf — не копия, а второй такой же список; разъехавшись,
  // они дадут пробу, которая работает локально и отваливается на проде.
  for (const name of ["default.conf", "dev.conf"]) {
    const nginx = readFileSync(join(SERVICES, "nginx", name), "utf8");
    const block = nginx.match(/location [^\n]*feeds\/probe[^\n]*\{[\s\S]*?\n {4}\}/);
    assert.ok(block, `${name}: нет блока пробы фида`);
    assert.match(block[0], /proxy_read_timeout 300s;/, `${name}: короткий таймаут`);
    assert.match(block[0], /proxy_send_timeout 300s;/, `${name}: короткий таймаут`);
  }
});

test("nginx routes every support screen to Next, and only Next", () => {
  // Три экрана поддержки переехали сюда одним куском, и путь у каждого свой.
  // Ошибка тут не падает сборкой: запрос просто уедет в FastAPI, где страницы
  // уже нет, — то есть раздел откроется чужой 404. Конфиг nginx при этом не
  // лежит ни в одном образе, откатывать его нечем, поэтому стережём здесь.
  //
  // Оба файла: dev.conf — не копия, а второй такой же список, и разъехавшись,
  // они дадут раздел, который есть на локальной машине и пропал на проде.
  for (const name of ["default.conf", "dev.conf"]) {
    const nginx = readFileSync(join(SERVICES, "nginx", name), "utf8");

    // Кабинет компании — внутри общего перечисления публичных путей и путей
    // кабинета. Якоря ^…$ там обязательны: префикс `support` увёл бы в Next и
    // чужие адреса.
    const shared = nginx.match(/location ~ "\^\/\(login\|[^"]*"/);
    assert.ok(shared, `${name}: нет общего перечисления путей Next`);
    assert.match(shared[0], /\|support\|/, `${name}: /support не отдаётся Next`);

    // Своих локаций у /expert/support и /admin/support больше нет, и это не
    // потеря. На этапе 7 конфиг перевернули: адрес попадает в Next не по
    // записи в списке, а потому, что списка не осталось вовсе. Проверять надо
    // не наличие строки, а то, куда ведёт последний `location /` — через него
    // уходит всё, что не забрал кто-то конкретный.
    // Серверных блоков в файле несколько (сайт, редиректы доменов, stub_status
    // на 8081), и `location /` есть почти в каждом. Нужен ровно тот, что стоит
    // у сайта, — узнаём его по `location /api/`: ручки api-server объявлены
    // только там.
    const site = nginx
      .split("\nserver {")
      .find((block) => block.includes("location /api/ {"));
    assert.ok(site, `${name}: не нашёл серверный блок сайта`);
    const fallback = site.slice(site.lastIndexOf("    location / {"));
    assert.match(
      fallback,
      /proxy_pass \$upstream_next/,
      `${name}: общая локация уводит не в Next, значит туда уехали и экраны ` +
        `поддержки, и вообще всё`,
    );

    // ...и ни один из них не должен остаться за старым фронтом: регулярные
    // локации проверяются по порядку, и запись там — это ровно тот случай,
    // когда раздел молча возвращается на FastAPI.
    //
    // Ищем не по конкретному перечислению, а по апстриму. Раньше здесь стояло
    // `^/(main-beta|…` — то есть проверка знала, с какого пути начинается
    // легаси-список. Список с тех пор дважды поменялся (`main-beta` и
    // `db-load` уехали в `redirects()` вместе с админкой), и проверка молча
    // перестала находить блок: `assert.ok` падал на «нет списка», хотя список
    // был. К этапу 7 легаси-локаций не останется вовсе, и тогда «блока нет» —
    // это правильный ответ, а не поломка. Поэтому существование блока больше
    // не требуется: требуется, чтобы ни один путь к FastAPI не назвал support.
    const toFastapi = [
      ...nginx.matchAll(/location ~ "([^"]*)"\s*\{([\s\S]*?)\n {4}\}/g),
    ].filter(([, , body]) => body.includes("proxy_pass $upstream_frontend"));

    // Этап 7 закрыт, и требование ужесточилось: не «support не числится за
    // FastAPI», а «за FastAPI не числится ничего». Половина на uvicorn
    // погашена, её контейнера в docker-compose нет, и любая локация, ведущая
    // туда, — это 502 на живом сайте, а не откат.
    assert.deepEqual(
      toFastapi.map(([, pattern]) => pattern),
      [],
      `${name}: остались локации в погашенную половину на FastAPI`,
    );
  }
});
