import { OFFLINE_WORKER_CONFIG } from "@/lib/offline-pages";
import { PUSH_SILENCE_CONFIG } from "@/lib/push-silence";

const WORKER = String.raw`/* BuildShop PWA worker: owned and served by frontend-next. */
// Номер обязан расти при любой правке файла из PRECACHE_URLS: установленное
// приложение переустанавливает воркер только на изменившихся байтах sw.js, а
// прекешированные документы отдаются из кэша, минуя сеть. Не бампнёшь — новый
// текст не увидит никто, кроме свежих установок.
const CACHE_NAME = 'era-pwa-24';
const START_URL = '/pwa/start.html';
const LEGACY_START_URL = '/static/pwa-start.html';
const OFFLINE_URL = '/pwa/offline.html';
const NEED_NETWORK_URL = '/pwa/need-network.html';
const SPLASH_LOGO_URL = '/pwa/splash-logo.png';
const ORDERS_LINK_URL = '/pwa/orders-link.js';
const PRECACHE_URLS = [START_URL, OFFLINE_URL, NEED_NETWORK_URL, ORDERS_LINK_URL, SPLASH_LOGO_URL];
// Пути, кэши, таймауты и потолки работы без сети: src/lib/offline-pages.ts.
// Подставляются при отдаче файла, своих значений здесь нет.
const OFFLINE = __OFFLINE_CONFIG__;
// Когда push может обойтись без уведомления: src/lib/push-silence.ts.
const SILENCE = __PUSH_SILENCE__;
const KEEP_CACHES = [CACHE_NAME, OFFLINE.shellCache, OFFLINE.staticCache, OFFLINE.thumbsCache];

self.addEventListener('install', function (event) {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then(function (cache) { return cache.addAll(PRECACHE_URLS); })
      .then(function () { return self.skipWaiting(); })
  );
});

self.addEventListener('activate', function (event) {
  event.waitUntil(
    caches.keys()
      .then(function (keys) {
        return Promise.all(keys.map(function (key) {
          // Копия заказов переживает выпуск: иначе каждое обновление воркера
          // стирало бы ровно то, ради чего она заведена.
          if (KEEP_CACHES.indexOf(key) === -1) return caches.delete(key);
        }));
      })
      .then(function () { return self.clients.claim(); })
  );
});

function isOfflinePage(pathname) {
  return OFFLINE.pages.indexOf(pathname) !== -1;
}

function isStaticAsset(pathname) {
  return pathname.indexOf('/_next/static/') === 0 || pathname.indexOf('/static/fonts/') === 0;
}

function isThumb(url) {
  return url.origin === OFFLINE.thumbOrigin && /_thumb\.webp$/.test(url.pathname);
}

function timed(promise, ms) {
  return new Promise(function (resolve, reject) {
    var timer = setTimeout(function () { reject(new Error('timeout')); }, ms);
    promise.then(
      function (value) { clearTimeout(timer); resolve(value); },
      function (error) { clearTimeout(timer); reject(error); }
    );
  });
}

// Переход с таймаутом. failOn5xx только у страниц из копии: для них 502 от
// nginx значит «Next лежит», и копия честнее чужой страницы ошибки.
function fetchNavigation(request, failOn5xx) {
  var controller = new AbortController();
  var timer = setTimeout(function () { controller.abort(); }, OFFLINE.navigationTimeoutMs);
  return fetch(request, { signal: controller.signal }).then(function (response) {
    clearTimeout(timer);
    if (failOn5xx && response.status >= 500) throw new Error('upstream ' + response.status);
    return response;
  }, function (error) {
    clearTimeout(timer);
    throw error;
  });
}

function trim(cache, cap) {
  return cache.keys().then(function (keys) {
    return Promise.all(keys.slice(0, Math.max(0, keys.length - cap)).map(function (request) {
      return cache.delete(request);
    }));
  });
}

function markUnreachable() {
  return caches.open(OFFLINE.shellCache).then(function (cache) {
    return cache.put(OFFLINE.unreachableMark, new Response(String(Date.now())));
  });
}

function clearMark() {
  return caches.open(OFFLINE.shellCache).then(function (cache) {
    return cache.delete(OFFLINE.unreachableMark);
  });
}

function freshMark() {
  return caches.match(OFFLINE.unreachableMark, { cacheName: OFFLINE.shellCache })
    .then(function (hit) { return hit ? hit.text() : null; })
    .then(function (text) {
      var age = text === null ? -1 : Date.now() - Number(text);
      return age >= 0 && age < OFFLINE.markFreshMs;
    })
    .catch(function () { return false; });
}

function fromShell(pathname) {
  return caches.match(pathname, { cacheName: OFFLINE.shellCache });
}

function hasShellCopy() {
  return Promise.all(OFFLINE.pages.map(fromShell))
    .then(function (hits) { return hits.some(Boolean); })
    .catch(function () { return false; });
}

// Какие файлы нужны документу, чтобы нарисоваться без сети. Next 15 называет
// чанки своих компонентов в данных, встроенных в HTML, строками вида
// "static/chunks/…", а не только в <script src>: регулярка ловит обе формы.
function pinnedAssets(html) {
  var found = {};
  (html.match(/\/_next\/static\/[^"'\\\s)]+/g) || []).forEach(function (path) { found[path] = true; });
  (html.match(/["']static\/chunks\/[^"'\\\s)]+/g) || []).forEach(function (match) {
    found['/_next/' + match.slice(1)] = true;
  });
  (html.match(/\/static\/fonts\/[^"'\\\s)]+/g) || []).forEach(function (path) { found[path] = true; });
  return Object.keys(found);
}

function saveShell(pathname, response) {
  return response.text().then(function (html) {
    var assets = pinnedAssets(html);
    return caches.open(OFFLINE.shellCache).then(function (cache) {
      // Каждый закреплённый файл обязан лечь в кеш, иначе новую страницу
      // сохранять нельзя: она не нарисуется без сети с недостающими чанками,
      // а обрыв или 502 на одном файле не должны стереть рабочую старую копию.
      // 404 не в счёт — регулярка иногда ловит путь, которого уже нет, и это
      // не повод блокировать сохранение навсегда.
      return Promise.all(assets.map(function (asset) {
        return caches.match(asset).then(function (hit) {
          if (hit) return cache.put(asset, hit).then(function () { return asset; });
          return fetch(asset).then(function (fresh) {
            if (fresh.ok) return cache.put(asset, fresh).then(function () { return asset; });
            if (fresh.status === 404) return null;
            throw new Error('asset ' + fresh.status);
          });
        });
      })).then(function (saved) {
        var keep = {};
        saved.filter(Boolean).concat(OFFLINE.pages, [OFFLINE.unreachableMark]).forEach(function (path) {
          keep[path] = true;
        });
        return cache.put(pathname, new Response(html, {
          headers: { 'Content-Type': 'text/html; charset=utf-8' }
        }))
          .then(function () { return cache.keys(); })
          .then(function (keys) {
            return Promise.all(keys.map(function (request) {
              var url = new URL(request.url);
              if (!keep[url.pathname + url.search]) return cache.delete(request);
            }));
          });
      });
    });
  });
}

function offlinePage(event, pathname) {
  var copyOrOffline = function () {
    return fromShell(pathname).then(function (copy) { return copy || caches.match(OFFLINE_URL); });
  };
  return freshMark().then(function (fresh) {
    // Сервер только что не ответил: второй раз досиживать тот же таймаут
    // незачем. Страница сама проверит связь фоновым опросом.
    if (fresh || (self.navigator && self.navigator.onLine === false)) {
      return fromShell(pathname).then(function (copy) {
        return copy || fetchNavigation(event.request, true).catch(function () {
          return caches.match(OFFLINE_URL);
        });
      });
    }
    return fetchNavigation(event.request, true).then(function (response) {
      // Редирект гейта (вход, онбординг) приходит opaqueredirect и копией не
      // становится: в копии должна быть страница, а не уход с неё.
      if (response.ok && response.type === 'basic') {
        event.waitUntil(saveShell(pathname, response.clone()).then(clearMark).catch(function () {}));
      }
      return response;
    }, function () {
      event.waitUntil(markUnreachable().catch(function () {}));
      return copyOrOffline();
    });
  });
}

function fallbackNavigation() {
  return hasShellCopy().then(function (yes) {
    return caches.match(yes ? NEED_NETWORK_URL : OFFLINE_URL);
  });
}

function navigateWithTimeout(request) {
  return fetchNavigation(request, false).catch(fallbackNavigation);
}

function staticAsset(event) {
  return caches.match(event.request).then(function (hit) {
    if (hit) return hit;
    return fetch(event.request).then(function (response) {
      if (response.ok && response.type === 'basic') {
        var copy = response.clone();
        event.waitUntil(caches.open(OFFLINE.staticCache).then(function (cache) {
          return cache.put(event.request, copy).then(function () { return trim(cache, OFFLINE.staticCap); });
        }).catch(function () {}));
      }
      return response;
    });
  });
}

function fromOfflinePage(event) {
  if (!event.clientId) return Promise.resolve(false);
  return self.clients.get(event.clientId).then(function (client) {
    return !!client && isOfflinePage(new URL(client.url).pathname);
  }, function () { return false; });
}

// Миниатюра: сначала сеть. При белом списке Яндекс отвечает, и фото свежие
// даже у несохранённых заказов. Копия нужна, когда интернета нет совсем.
//
// Только для страниц из копии: те же _thumb.webp стоят и на публичных
// страницах, и там воркеру между картинкой и сетью делать нечего. Загрузка
// всегда одна: не-ok отдаётся как есть, а по таймауту без копии страница
// получает тот же ответ, что уже в пути, а не второй поход за ним.
function thumb(event) {
  var url = event.request.url;
  return fromOfflinePage(event).then(function (yes) {
    if (!yes) return fetch(event.request);
    var network = fetch(url, { mode: 'cors', credentials: 'omit' });
    var cached = function () { return caches.match(url, { cacheName: OFFLINE.thumbsCache }); };
    return timed(network, OFFLINE.thumbTimeoutMs).then(function (response) {
      if (!response.ok) return response;
      var copy = response.clone();
      event.waitUntil(caches.open(OFFLINE.thumbsCache).then(function (cache) {
        // Удалить и положить заново: ключи кэша идут в порядке вставки, и
        // так свежая картинка уезжает в конец очереди на вытеснение.
        return cache.delete(url)
          .then(function () { return cache.put(url, copy); })
          .then(function () { return trim(cache, OFFLINE.thumbCap); });
      }).catch(function () {}));
      return response;
    }, function (error) {
      var timedOut = !!error && error.message === 'timeout';
      return cached().then(function (hit) {
        if (hit) return hit;
        // Таймаут: досидеть тот же запрос. Обрыв: CORS не прошёл (дев, чужой
        // origin), и остаётся обычный запрос картинки.
        return timedOut ? network : fetch(event.request);
      });
    });
  });
}

// Уведомление о новом заказе (NEC-456) и о комплектации. Показывать на любой push,
// даже пустой: браузер лишает подписки воркер, который получил push и ничего не
// показал. Единственное исключение — сразу три условия:
//   1. у push есть двойник на экране кабинета (SILENCE.silentTagPrefixes: новая
//      заявка компании, новое предложение дизайнеру). «Вас выбрали» и новый заказ
//      плашки не имеют и звучат всегда;
//   2. видна вкладка этого сайта на странице кабинета (SILENCE.cabinetPrefixes):
//      там сокет и плашка комплектации покажут то же событие. Публичная половина,
//      вход и онбординг не в счёт — там событие увидеть негде;
//   3. движок Chromium: он такой push без уведомления не наказывает, пока
//      страница сайта видна.
// Любое сомнение — показываем: Safari (и всё на WebKit, включая iPhone) считает
// «тихие» push и после нескольких снимает подписку, видна вкладка или нет; у
// Firefox своя квота; ошибка опроса окон и окно без visibilityState — тоже
// сомнение. Лишнее уведомление дешевле потерянной подписки.
function startsWithAny(value, prefixes) {
  return prefixes.some(function (prefix) { return value.indexOf(prefix) === 0; });
}

function isCabinetPath(pathname) {
  return SILENCE.cabinetPrefixes.some(function (prefix) {
    return pathname === prefix || pathname.indexOf(prefix + '/') === 0;
  });
}

function canStaySilent(data) {
  if (typeof data.tag !== 'string' || !startsWithAny(data.tag, SILENCE.silentTagPrefixes)) {
    return Promise.resolve(false);
  }
  var ua = (self.navigator && self.navigator.userAgent) || '';
  // CriOS/EdgiOS/FxiOS — это WebKit под чужим именем.
  if (!/Chrome\/|Chromium\//.test(ua) || /CriOS|EdgiOS|FxiOS|Firefox\//.test(ua)) {
    return Promise.resolve(false);
  }
  return self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (windows) {
    return windows.some(function (client) {
      try {
        var url = new URL(client.url);
        return url.origin === self.location.origin
          && client.visibilityState === 'visible'
          && isCabinetPath(url.pathname);
      } catch (error) {
        return false;
      }
    });
  }, function () { return false; });
}

self.addEventListener('push', function (event) {
  var data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch (error) {
    data = {};
  }
  // Без url в данных push вести некуда, кроме заказов: OFFLINE.pages[0] — та
  // же «/orders», что и офлайн-копия, а не второе своё значение воркера.
  // С тем же tag новое уведомление заменяет старое, и без renotify делает это
  // молча: ни всплытия, ни звука. Второе «Проверить» подряд выглядело как
  // «ничего не пришло», хотя push дошёл и воркер его показал.
  function show() {
    return self.registration.showNotification(data.title || 'Благоустрой', {
      body: data.body || '',
      tag: data.tag || undefined,
      renotify: Boolean(data.tag),
      icon: '/pwa/icons/icon-192.png',
      data: { url: data.url || OFFLINE.pages[0] }
    });
  }
  event.waitUntil(
    canStaySilent(data)
      .catch(function () { return false; })
      .then(function (silent) { return silent ? undefined : show(); })
  );
});

function notificationTarget(notification) {
  var raw = (notification.data && notification.data.url) || OFFLINE.pages[0];
  var target = new URL(raw, self.location.origin);
  // Адрес приходит в данных push, и уводить по нему с сайта нельзя.
  return target.origin === self.location.origin ? target.href : new URL(OFFLINE.pages[0], self.location.origin).href;
}

// Нажатие открывает заказ. Окно, где заказы уже открыты, переиспользуется:
// иначе каждое уведомление плодило бы по вкладке. Окно с другой страницей
// сайта не трогаем: там может быть несохранённая карточка товара, и уход с
// неё по нажатию потерял бы правку. Тогда заказ открывается в новом окне.
self.addEventListener('notificationclick', function (event) {
  event.notification.close();
  var target = notificationTarget(event.notification);
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (windows) {
      var open = windows.filter(function (client) {
        var url = new URL(client.url);
        return url.origin === self.location.origin && url.pathname === OFFLINE.pages[0];
      })[0];
      if (!open) return self.clients.openWindow(target);
      return open.focus()
        .then(function (focused) { return (focused || open).navigate(target); })
        .catch(function () { return self.clients.openWindow(target); });
    })
  );
});

// Страница просит снять копию своего документа. В «Заказы» приходят
// клиентским переходом, и навигации на них воркер не видит: без этой просьбы
// копия не появилась бы у того, кто начинает день с /products.
self.addEventListener('message', function (event) {
  var data = event.data;
  if (!data || data.type !== OFFLINE.saveShellMessage) return;
  if (!OFFLINE.enabled || typeof data.path !== 'string' || !isOfflinePage(data.path)) return;
  var path = data.path;
  event.waitUntil(
    fetch(path, { credentials: 'same-origin' })
      .then(function (response) {
        // Редирект гейта (вход, онбординг) копией не становится, как и в
        // навигационной ветке.
        if (response.ok && !response.redirected && response.type === 'basic') {
          return saveShell(path, response).then(clearMark);
        }
      })
      .catch(function () {})
  );
});

self.addEventListener('fetch', function (event) {
  if (event.request.method !== 'GET') return;
  var url = new URL(event.request.url);

  if (OFFLINE.enabled && isThumb(url)) {
    event.respondWith(thumb(event));
    return;
  }
  if (url.origin !== self.location.origin) return;

  if (url.pathname === SPLASH_LOGO_URL) {
    event.respondWith(
      caches.match(SPLASH_LOGO_URL, { ignoreSearch: true }).then(function (cached) {
        return cached || fetch(event.request).then(function (response) {
          return caches.open(CACHE_NAME).then(function (cache) {
            cache.put(event.request, response.clone());
            return response;
          });
        });
      })
    );
    return;
  }

  if (OFFLINE.enabled && isStaticAsset(url.pathname)) {
    event.respondWith(staticAsset(event));
    return;
  }

  // Общая кнопка «Открыть заказы» офлайн-страниц: без сети она обязана
  // грузиться из кеша, а не из навигационной ветки ниже.
  if (url.pathname === ORDERS_LINK_URL) {
    event.respondWith(
      caches.match(ORDERS_LINK_URL).then(function (cached) {
        return cached || fetch(event.request);
      })
    );
    return;
  }

  if (event.request.mode !== 'navigate') return;
  // Холодный старт никогда не ждёт origin: документ и его единственная
  // картинка уже лежат в Cache Storage. Он остаётся на экране, пока переход
  // на приложение либо получит HTML, либо завершится нашей офлайн-страницей.
  if (url.pathname === START_URL || url.pathname === LEGACY_START_URL) {
    event.respondWith(
      caches.match(START_URL).then(function (cached) {
        return cached || fetch(START_URL);
      })
    );
    return;
  }
  // Офлайн-страница и «нужна сеть» — вторая половина холодного старта. Обе
  // прекешированы, и спрашивать о них сеть значит второй раз досиживать тот
  // же таймаут на экране, который и заведён под «сети нет».
  if (url.pathname === OFFLINE_URL || url.pathname === NEED_NETWORK_URL) {
    event.respondWith(
      caches.match(url.pathname).then(function (cached) {
        return cached || fetch(event.request);
      })
    );
    return;
  }
  if (OFFLINE.enabled && isOfflinePage(url.pathname)) {
    event.respondWith(offlinePage(event, url.pathname));
    return;
  }
  if (!OFFLINE.enabled) return;
  if (self.navigator && self.navigator.onLine === false) {
    event.respondWith(fallbackNavigation());
    return;
  }
  event.respondWith(navigateWithTimeout(event.request));
});
`;

export const dynamic = "force-static";

export function GET() {
  // Офлайн-часть только в продовой сборке: в `next dev` имена чанков не
  // меняются вместе с содержимым, и «сначала кэш» подсунул бы вчерашний код.
  const config = {
    ...OFFLINE_WORKER_CONFIG,
    enabled: process.env.NODE_ENV === "production" || process.env.OFFLINE_SW_IN_DEV === "1",
  };
  const source = WORKER.replace("__OFFLINE_CONFIG__", JSON.stringify(config)).replace(
    "__PUSH_SILENCE__",
    JSON.stringify(PUSH_SILENCE_CONFIG),
  );
  return new Response(source, {
    headers: {
      "Content-Type": "application/javascript; charset=utf-8",
      "Cache-Control": "no-cache, no-store, must-revalidate",
      "Service-Worker-Allowed": "/",
    },
  });
}
