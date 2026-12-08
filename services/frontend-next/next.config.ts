import type { NextConfig } from "next";
import path from "node:path";
import { withSentryConfig } from "@sentry/nextjs/config";

const nextConfig: NextConfig = {
  experimental: { agentUpgrade: "security" },
  allowedDevOrigins: ["127.0.0.1"],
  // Корень трассировки зависимостей. Без него Next поднимается по дереву в
  // поисках lockfile и на Windows находит C:\Users\<user>\package-lock.json —
  // то есть считает корнем домашний каталог и тащит в standalone лишнее.
  outputFileTracingRoot: path.join(__dirname),

  // Dev и production build не должны писать в один каталог: сборка подменяет
  // чанки, которые dev-сервер уже держит в памяти, после чего HTML ссылается
  // на исчезнувшие layout.css/main-app.js. Проверочную сборку по-прежнему
  // можно увести отдельно через NEXT_DIST_DIR=.next-check.
  distDir:
    process.env.NEXT_DIST_DIR ||
    (process.env.NODE_ENV === "development" ? ".next-dev" : ".next"),

  // standalone кладёт в .next/standalone сервер вместе с ровно теми модулями,
  // которые он импортирует. Без него в образ пришлось бы тащить весь
  // node_modules — это сотни мегабайт против десятков.
  output: "standalone",

  // Типы проверяет сам `next build` — в том числе при сборке образа в CI. Это
  // единственная проверка кода, оставшаяся в GitHub Actions (тесты там не
  // гоняются, чтобы не жечь минуты раннера): TS-ошибка валит сборку, и до
  // прода она не доезжает. Стоит ~25 с на деплой frontend-next.

  // Сервис живёт за общим nginx и владеет только частью путей.
  // Заголовки безопасности и HSTS ставит nginx на весь домен — здесь их
  // дублировать нельзя, иначе они приедут дважды.
  poweredByHeader: false,

  // Картинки товаров и логотипы приезжают абсолютными URL от api-server, а
  // оптимизатор Next по умолчанию отказывается брать чужие хосты.
  images: {
    remotePatterns: (() => {
      const origin = process.env.SITE_ORIGIN;
      if (!origin) return [];
      try {
        const { hostname } = new URL(origin);
        return [
          { protocol: "https" as const, hostname },
          { protocol: "https" as const, hostname: `*.${hostname}` },
        ];
      } catch {
        return [];
      }
    })(),
    // К умолчанию добавлен только 512. Мокапы телефонов на главной стоят в
    // слоте 232px: при DPR 2 нужно 464, а ближайший больший из штатного набора
    // — 640 (следующий после 384). Лишние 176px по ширине — это примерно
    // полуторный вес файла на ровном месте, причём на самой заметной картинке
    // страницы. Остальную шкалу не трогаем: она общая и для картинок товаров.
    imageSizes: [16, 32, 48, 64, 96, 128, 256, 384, 512],
  },

  // Только dev — в проде эти пути разбирает nginx, и до Next такой запрос не
  // доходит вовсе. Нужны они, когда на Next заходят напрямую, на 3002, минуя
  // nginx: тогда сам Next обязан отправить статику и API туда же, куда nginx.
  //
  // /static/ — шрифты, иконки и картинки. Раздаёт их nginx прямо из каталога
  // (dev.conf, location /static/), поэтому и рерайт ведёт на него. /sw.js
  // принадлежит самому Next.js, а /favicon.ico пока остаётся общей статикой.
  //
  // /api/ — запросы аналитики из браузера. Без правила они бьются в сам Next и
  // получают 404, то есть экран остаётся с прочерками. Куку сессии браузер
  // приложит и сюда: куки не различают порт, поэтому вход на 127.0.0.1:8002
  // действует и на 127.0.0.1:3002. А вот ХОСТ различают: залогинившись на
  // localhost, на 127.0.0.1 вы гость, и наоборот.
  //
  // /{key}/challenge и /{key}/redeem — капча на /login. CAP_BASE_URL в деве
  // пуст, и виджет стучится относительным адресом, то есть в тот origin, где
  // открыта страница. На 3002 это сам Next: 404 на challenge, «Speculative
  // solve failed» и форма, которую не отправить. Ведём туда же, куда статику, —
  // в nginx, а он (dev.conf) переложит в cap тем же правилом, что и на 8002.
  //
  // Цикла нет: статику nginx закрывает файлом с диска и обратно в Next не
  // ходит, капчу отдаёт в cap, а API ведёт прямо в api-server.
  async rewrites() {
    if (process.env.NODE_ENV === "production") return [];
    const statics = process.env.DEV_STATIC_ORIGIN ?? "http://127.0.0.1:8002";
    const api = process.env.INTERNAL_API_BASE_URL ?? "http://127.0.0.1:8000";
    return [
      { source: "/static/:path*", destination: `${statics}/static/:path*` },
      { source: "/api/:path*", destination: `${api}/api/:path*` },
      { source: "/favicon.ico", destination: `${statics}/favicon.ico` },
      {
        source: "/:key([0-9a-f]{10})/:op(challenge|redeem)",
        destination: `${statics}/:key/:op`,
      },
    ];
  },

  /**
   * Легаси-адреса кабинета специалиста.
   *
   * Разделы переименовали давно: `/expert/ideas` стал `/expert/interiors`,
   * `/expert/projects` — `/expert/portfolio`. Старые ссылки живут в письмах, в
   * закладках и в чужих кабинетах, и до сих пор 301 с них отдавал FastAPI. То
   * есть переехавший раздел в одной своей части всё ещё зависел от uvicorn:
   * погасили бы его — и старая ссылка перестала бы работать. Теперь редирект
   * здесь, а nginx отдаёт эти пути сюда одной локацией с новыми.
   *
   * `permanent: true` — это 308, а FastAPI отдавал 301. Разницы для этих
   * адресов нет: оба постоянные, оба кэшируются, а метод у страницы кабинета
   * всегда GET, и сохранение метода в 308 ни на что не влияет.
   */
  async redirects() {
    return [
      // Корень кабинета компании. Своей страницы у него никогда не было: на
      // FastAPI это был `RedirectResponse` на список товаров, и здесь он
      // остаётся редиректом, а не страницей-заглушкой.
      //
      // `permanent: false` (307), как и было. Постоянный редирект браузер
      // кэширует навсегда, а адрес кабинетный: появись у `/company` когда-нибудь
      // своя страница, её не увидел бы никто из тех, кто уже сюда заходил.
      //
      // Роль тут не проверяется, и проверять её здесь нечем: редирект отдаёт
      // конфиг, до гейта дело не доходит. Это не дыра — `/products` гейт и
      // отработает, уведя специалиста в его кабинет, а гостя на вход. Ровно так
      // же вёл себя и оригинал.
      { source: "/company", destination: "/products", permanent: false },
      // Корень админки. Своей страницы у него, как и у `/company`, никогда не
      // было: на FastAPI это `RedirectResponse` на дашборд без явного кода, то
      // есть 307. Здесь ровно то же самое, и по той же причине не постоянный:
      // постоянный редирект браузер кэширует навсегда, а стартовым экраном
      // админки завтра может стать другой раздел.
      { source: "/admin", destination: "/admin/dashboard", permanent: false },
      // `/main-beta` — черновик главной, которого давно нет. На FastAPI остался
      // 308 на главную (main.py), и это был последний повод держать там роут
      // ради одного заголовка Location.
      { source: "/main-beta", destination: "/", permanent: true },
      // `/db-load` — прежний адрес загрузки каталога. На FastAPI это редирект
      // на `/catalog-import` и ничего больше; страница переехала сюда ещё в
      // NEC-544, а редирект остался единственным, что держало раздел на
      // uvicorn. Не постоянный, потому что таким он был и там.
      { source: "/db-load", destination: "/catalog-import", permanent: false },
      // То же самое для админского `/admin/import`: в routers/admin.py это
      // `admin_import_redirect`, и ведёт он на импорт каталога.
      { source: "/admin/import", destination: "/admin/catalog-import", permanent: false },
      { source: "/expert/ideas", destination: "/expert/interiors", permanent: true },
      {
        source: "/expert/ideas/new",
        destination: "/expert/interiors/new",
        permanent: true,
      },
      {
        source: "/expert/ideas/:ideaId/edit",
        destination: "/expert/interiors/:ideaId/edit",
        permanent: true,
      },
      { source: "/expert/projects", destination: "/expert/portfolio", permanent: true },
      {
        source: "/expert/projects/new",
        destination: "/expert/portfolio/new",
        permanent: true,
      },
      {
        source: "/expert/projects/:projectId/edit",
        destination: "/expert/portfolio/:projectId/edit",
        permanent: true,
      },
    ];
  },

  // `headers()` здесь больше нет, и это не пропажа.
  //
  // X-Robots-Tag на непубличные страницы ставит `src/proxy.ts` одним
  // отрицательным правилом: «непублично всё, кроме `public-pages.ts`». Список,
  // который вёлся тут руками, был положительным, а значит неполным по
  // устройству: каждая новая страница оставалась открытой для индексации до
  // тех пор, пока кто-нибудь не вспоминал дописать сюда строку. Так и вышло с
  // `/admin/typesense/reindex`.
  //
  // Заодно снялось ограничение, из-за которого часть путей закрыть отсюда было
  // нельзя вовсе: `redirects()` срабатывает раньше `headers()`, и до заголовка
  // ответ-редирект не доживал. Middleware стоит и раньше `headers()`, но
  // ПОЗЖЕ `redirects()` тоже, так что `/admin`, `/company`, `/main-beta` и
  // легаси-адреса кабинета мастера заголовка по-прежнему не получают. Их
  // единственный барьер — `Disallow` в robots.txt, и он собран из того же
  // `public-pages.ts`; что все они там перечислены, сторожит `npm run test:seo`.
};

export default withSentryConfig(nextConfig, {
  // GlitchTip совместим с Sentry SDK, но развёрнут на собственном домене.
  sentryUrl: process.env.SENTRY_URL || undefined,
  org: process.env.SENTRY_ORG,
  project: process.env.SENTRY_PROJECT,
  authToken: process.env.SENTRY_AUTH_TOKEN,
  telemetry: false,
  silent: true,
  // silent глушит и ошибки загрузки: sourcemaps не заливались ни разу (403 от
  // nginx на API GlitchTip), и в логе сборки об этом не было ни строки.
  // Сборку не валим — ошибки без sourcemaps всё равно приходят, — но причину
  // печатаем (NEC-589).
  errorHandler: (error: Error) => {
    console.warn(`[sentry] загрузка sourcemaps/релиза не удалась: ${error.message}`);
  },
  // Явно, а не автоопределением по git: в Docker-сборке .git нет, и плагин
  // заливал sourcemaps без release — события их не находили (NEC-589).
  // Значение то же, что в NEXT_PUBLIC_SENTRY_RELEASE, см. Dockerfile.
  release: { name: process.env.SENTRY_RELEASE || undefined },
  // Ошибки отправляются и без sourcemaps. Их загрузка включится, когда в
  // окружении сборки появятся токен, организация и slug проекта GlitchTip.
  sourcemaps: {
    disable: !(
      process.env.SENTRY_AUTH_TOKEN &&
      process.env.SENTRY_ORG &&
      process.env.SENTRY_PROJECT
    ),
  },
});
