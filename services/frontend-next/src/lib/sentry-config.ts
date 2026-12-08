// Git sha сборки — release в GlitchTip (NEC-589). CI передаёт его build-arg'ом
// (тот же sha, что тег образа), Dockerfile кладёт в NEXT_PUBLIC_, и Next
// вшивает значение в оба бандла. Без release GlitchTip не применяет
// загруженные sourcemaps — стек остаётся `4bd1b696-….js` — и не может сказать,
// в каком выкате появилась ошибка.
export const SENTRY_RELEASE: string | undefined = process.env.NEXT_PUBLIC_SENTRY_RELEASE || undefined;

// DSN содержит только публичный ключ приёма событий и может попадать в
// браузерный bundle. Переменная окружения позволяет заменить проект без
// изменения кода.
//
// Пустая строка — не «переменную забыли», а «отчётов не слать»: так e2e-сборка
// отключает Sentry (`playwright.config.ts`). Без этого прогон на заглушке уходил
// в боевой проект с `environment=production`, и сценарий «сессия исчерпана»
// выглядел в GlitchTip как выкинутый из кабинета живой человек.
//
// Запасной боевой DSN — только для сборки из CI, то есть у которой есть
// release. `next dev` и локальный `next build` на машине разработчика иначе
// слали в тот же проект с `environment=production` недописанные правки
// («PublishButtons is not defined», «Jest worker encountered…») и мешали их с
// ошибками живых людей. Кому нужен Sentry локально, задаёт переменную явно.
const configured = process.env.NEXT_PUBLIC_SENTRY_DSN;
const fallback = SENTRY_RELEASE ? "https://ac517e165d034c8e8a14b3f5e6150f66@errors.erablaga.ru/5" : undefined;
export const SENTRY_DSN: string | undefined = configured === undefined ? fallback : configured || undefined;

// Ошибки расширений браузера, а не сайта. Расширение подмешивает свой скрипт в
// каждую страницу, и его необработанный отказ ловит наш глобальный обработчик:
// MetaMask с отключённым кошельком дал больше сотни событий из одного кабинета.
// Адрес кадра `chrome-extension://…` нормализация Next переписывает в
// `app:///…`, поэтому, кроме `denyUrls`, нужен и фильтр по тексту.
export const SENTRY_DENY_URLS = [/^chrome-extension:\/\//, /^moz-extension:\/\//, /^safari(-web)?-extension:\/\//];
//
// React #412 — «Connection closed.»: поток RSC кончился раньше, чем пришли все
// его строки. На первой загрузке этот поток — скрипты `self.__next_f` внутри
// самого HTML, и он закрывается вместе с документом; документ, недогруженный
// до конца (человек ушёл, WebView рекламы закрыли, сеть оборвалась), даёт
// ровно эту ошибку. FRONTEND-4M: 121 событие за три недели, разобранное —
// Android WebView с перехода из рекламы Яндекса на главную, а сервер ту же
// главную отдаёт целиком (`</html>` на месте, кэш ISR). Обрезай HTML сам
// сервер, это было бы видно и без события — страница не оживала бы у всех.
//
// React #441 — браузерное эхо серверной ошибки: так клиент RSC в проде
// пересказывает исключение серверного компонента (`resolveErrorProd`, без
// текста, с одним digest). Сама ошибка уже ушла с сервера через
// `onRequestError` с текстом и стеком; FRONTEND-4R — 207 повторов
// «api-server не отдал товар» (FRONTEND-4K), почти все от краулера Meta,
// который исполняет JS.
//
// `fireChangeEvent` / `notifyReadyEvent` / `setIsViewable` / `fireEvent` — MRAID
// и WindVane, мосты рекламных SDK. WebView рекламы вызывает их на любой открытой
// странице, а на нашей их нет; `hookAppData` — того же рода хук из чужого
// WebView (FRONTEND-4N, 4O, 5B, 5C, 5D, 58).
export const SENTRY_IGNORE_ERRORS = [
  /MetaMask/,
  /Minified React error #412\b/,
  /Minified React error #441\b/,
  /reading '(fireChangeEvent|notifyReadyEvent|setIsViewable|fireEvent)'/,
  /\bWindVane\b/,
  /\bhookAppData is not defined\b/,
];

// ─── Рекламный WebView подмешивает свой скрипт ───────────────────────────────
//
// Переходы из рекламы Яндекса на главную открываются во встроенном WebView
// Android (в UA `; wv)`), и SDK рекламы правит DOM раньше, чем React успевает
// гидрировать разметку. Отсюда тройка, которая в обычном браузере у тех же
// людей не встречается: #418 (текст не совпал с серверным), `removeChild` из
// `eval` следом за ним и `document.currentScript === null` у загрузчика Next
// (FRONTEND-5, 55, 5F, 4T — все до одного из `; wv)` с меткой рекламы).
// Глушится только в WebView: настоящее расхождение гидрации, которое сделали
// мы, проявится и в Chrome, и в Safari и придёт оттуда.
const WEBVIEW_UA = /; wv\)/;
const WEBVIEW_INJECTION = [
  /Minified React error #(418|423|425)\b/,
  /Failed to execute '(removeChild|insertBefore)' on 'Node'/,
  /Expected document\.currentScript to be a <script> element/,
];

type BrowserErrorEvent = {
  exception?: { values?: Array<{ value?: string }> };
  request?: { headers?: Record<string, string> };
};

export function beforeSendBrowserError<T extends BrowserErrorEvent>(event: T): T | null {
  const value = event.exception?.values?.[0]?.value ?? "";
  const userAgent = event.request?.headers?.["User-Agent"] ?? globalThis.navigator?.userAgent ?? "";
  if (WEBVIEW_UA.test(userAgent) && WEBVIEW_INJECTION.some((re) => re.test(value))) return null;
  return event;
}

// api-server перезапускается на каждом выкате, и страница, пришедшая в эти
// секунды (обычно бот, обходящий каталог), честно отвечает 5xx — краулер
// повторит. Перезапуск выглядит ровно так: соединение отвергнуто или имени в
// сети Docker на миг нет. Такое событие ничего не сообщает — лежащий дольше
// api-server видит uptime-монитор «API», а выкат отмечен в GlitchTip. Всё
// прочее остаётся: таймаут, HTTP-код, сброс соединения под нагрузкой — они
// про сам api-server, а не про его отсутствие.
//
// Вторая строка — обезличенная копия. В прод-сборке Next отдаёт ошибку
// серверного компонента в `onRequestError` дважды: оригинал из слоя RSC (с
// текстом и стеком — он приходит своей группой или глушится строкой выше) и
// пересказ из слоя SSR без текста и без стека. Копия ничего не добавляет, а
// заглушённый перезапуск возвращала обратно: FRONTEND-3C, 16 из 16 событий —
// двойники «api-server не отдал товар …». Якорь `^`: копия — это весь текст
// ошибки, а не его часть.
//
// Третья — посетитель закрыл соединение, пока страница ещё стримилась
// (FRONTEND-54, 56): Next честно сообщает, что писать некуда, но сказать это
// можно только про клиента, а не про сервер.
export const SENTRY_SERVER_IGNORE_ERRORS = [
  /api-server не отдал (товар|статью) \d+: fetch failed \((ECONNREFUSED|ENOTFOUND|EAI_AGAIN)\)/,
  /^(Error: )?An error occurred in the Server Components render\. The specific message is omitted/,
  /^(Error: )?The destination stream closed early\.?$/,
];

/**
 * Доля трассировок по имени транзакции (NEC-589).
 *
 * Сервер: карточки товара и статьи — то, что открывают люди и обходят боты, и
 * то, что уже падало по таймауту, — 30%; остальное 5%. «Да» родителя
 * дописывается (переход внутри сайта несёт трассу браузера), «нет» не
 * наследуется — у сервера своя доля, как и у api-server
 * (`app/utils/sentry_tracing.py`).
 *
 * Браузер: 5% везде и решение сервера не наследует. Pageload продолжает
 * трассу из meta-тегов, которые рисует SSR, и «да» сервера тянуло бы за собой
 * браузер: на /catalog/ вышло бы около трети загрузок вместо двадцатой. 30%
 * сервера — про нагрузку от ботов, у которых браузерной части нет вовсе.
 */
const HOT_SERVER_ROUTES = /\/(catalog|articles)\//;

export type SamplingInput = { name: string; parentSampled?: boolean };

export function serverTracesSampler({ name, parentSampled }: SamplingInput): number {
  if (parentSampled === true) return 1;
  return HOT_SERVER_ROUTES.test(name) ? 0.3 : 0.05;
}

export function browserTracesSampler(_input: SamplingInput): number {
  return 0.05;
}

// ─── Имена серверных транзакций (NEC-589) ────────────────────────────────────
//
// SSR-транзакции приходили с именем по адресу: «GET /catalog/12140-18-oboi-…».
// Каждый товар — своя группа в Performance, и p95 карточки посчитать нельзя; а
// сканеры (/src/.env, /php.php) добавляли по группе на каждую пробу. Хуже того,
// адрес восстановления пароля нёс в имени сам токен.
//
// Имя сворачивается к маршруту. Ответ 404 — одна группа на все: это адреса,
// которых у сайта нет, и разбирать их по одному незачем.
const ROUTE_RULES: Array<[RegExp, string]> = [
  [/^\/catalog\/[^/]+$/, "/catalog/[slug]"],
  [/^\/articles\/[^/]+$/, "/articles/[slug]"],
  [/^\/recover-password\/[^/]+$/, "/recover-password/[token]"],
  [/^\/(a|c|e|i|p|v)\/[^/]+$/, "/$1/[code]"],
  [/^\/r\/[^/]+$/, "/r/[ref]"],
];

export function normalizeTransactionName(name: string, status?: number): string {
  const match = /^([A-Z]+) (\/\S*)$/.exec(name);
  if (!match) return name;
  const [, method, rawPath] = match;
  if (status === 404) return `${method} 404`;
  const path = rawPath.split("?")[0];
  for (const [rule, route] of ROUTE_RULES) {
    if (rule.test(path)) return `${method} ${path.replace(rule, route)}`;
  }
  // Кабинетные адреса с числовыми id (/edit-product/55475, /admin/companies/62).
  return `${method} ${path.replace(/\/\d+(?=\/|$)/g, "/[id]")}`;
}

type TransactionEvent = {
  transaction?: string;
  transaction_info?: { source?: string };
  contexts?: { trace?: { data?: Record<string, unknown> }; response?: { status_code?: unknown } };
};

export function beforeSendServerTransaction<T extends TransactionEvent>(event: T): T {
  if (!event.transaction) return event;
  // Код ответа SDK кладёт в данные трассы, старые версии — в contexts.response.
  const status = Number(
    event.contexts?.trace?.data?.["http.response.status_code"] ?? event.contexts?.response?.status_code,
  );
  const name = normalizeTransactionName(event.transaction, Number.isFinite(status) ? status : undefined);
  if (name !== event.transaction) {
    event.transaction = name;
    event.transaction_info = { ...event.transaction_info, source: "route" };
  }
  return event;
}

// ─── Одна группа на причину, а не на товар ───────────────────────────────────
//
// «api-server не отдал товар 33752: таймаут 4000 мс» — у каждого товара свой
// текст, и GlitchTip заводил группу на товар, да ещё по две (generateMetadata и
// сама страница бросают одно и то же). Причина — вот что надо видеть одной
// группой с числом событий; номер товара уезжает в тег.
const UNAVAILABLE = /^api-server не отдал (товар|статью) (\d+): (.+)$/;

type ErrorEvent = {
  exception?: { values?: Array<{ value?: string }> };
  fingerprint?: string[];
  tags?: Record<string, unknown>;
};

export function beforeSendServerError<T extends ErrorEvent>(event: T): T {
  const value = event.exception?.values?.[0]?.value ?? "";
  const match = UNAVAILABLE.exec(value);
  if (match) {
    const [, kind, id, reason] = match;
    // HTTP-код и код сетевой ошибки — часть причины, число миллисекунд — нет.
    const cause = reason.replace(/\d+ мс/, "N мс");
    event.fingerprint = ["api-server-unavailable", kind, cause];
    event.tags = { ...event.tags, [kind === "товар" ? "product_id" : "article_id"]: id };
  }
  return event;
}
