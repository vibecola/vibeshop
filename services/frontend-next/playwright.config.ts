import { defineConfig, devices } from "@playwright/test";

/**
 * Браузерный набор на раздел импорта каталога (NEC-544).
 *
 * Порты не по умолчанию намеренно: 3002 занят `npm run dev`, а собирать в
 * `.next` под работающим dev-сервером нельзя — сборка заменяет чанки, которые
 * он держит в памяти, и следующий запрос падает с `Cannot find module`.
 * Поэтому своя сборка в `.next-e2e` и свой порт.
 */
const PORT = 3099;

/**
 * Порт заглушки. 8099 брать нельзя: там сервис аналитики из
 * docker-compose.dev.yml, и Playwright молча подхватил его вместо заглушки —
 * гейт получил чужой 404 на /api/users/me и увёл браузер на страницу входа.
 */
const FIXTURE_PORT = 8477;

// Тесты идут отдельными процессами и наследуют окружение отсюда: так номер
// порта записан в одном месте, а не продублирован в support.ts.
process.env.FIXTURE_PORT = String(FIXTURE_PORT);

/**
 * Запросы service worker без этого флага мимо `context.route`: воркер ходит в
 * сеть сам, и набор про работу без связи подменял бы связь только странице.
 * Chromium-only, как и сам набор `orders-offline.spec.ts`.
 */
process.env.PW_EXPERIMENTAL_SERVICE_WORKER_NETWORK_EVENTS = "1";

/**
 * Наборы, которые идут по всем движкам.
 *
 * Список файлами, а не метками на тестах, намеренно: кроссбраузерность — это
 * свойство ПРОВЕРКИ, а не отдельного случая внутри неё, и метка на каждом
 * тесте была бы тем же списком, размазанным по двадцати файлам. Здесь его
 * видно целиком, и видно, что он короткий: гонять всё на трёх движках значит
 * втрое дольше ждать ради проверок, которые к движку безразличны.
 *
 * Сюда попадает то, где движки правда расходятся: измерения раскладки, низ
 * экрана, липкие полосы, Web Locks.
 */
const CROSS_BROWSER = [
  "cabinet-bottom-edge.spec.ts",
  "cabinet-top-edge.spec.ts",
  "session-refresh.spec.ts",
];

/**
 * Движки скачиваются, устройство эмулируется — и путать это дорого.
 *
 * `devices["iPhone 15"]` задаёт размер окна, DPR, User-Agent и флаг касаний.
 * Движок при этом остаётся тот, что назван в проекте: iPhone под chromium —
 * это Chrome в узком окне, и ровно те расхождения, ради которых всё и
 * заводится (`svh`, `visualViewport`, нативный HLS, отсутствие Web Locks в
 * старых Safari), он не покажет.
 *
 * Чего не даст и скачанный движок: сборка WebKit от Playwright — не Safari с
 * iPhone. В ней нет ни безопасных зон, ни клавиатуры iOS, ни гарантии
 * проприетарных кодеков. Настоящий телефон заменить нечем.
 *
 * Движки ставятся отдельно: `npx playwright install firefox webkit`. Пока их
 * нет, проекты сверх chromium просто не запускаются — прогон при этом честно
 * падает на старте, а не молча сокращается до одного движка.
 */
const engines = [
  { name: "firefox", use: devices["Desktop Firefox"] },
  // WebKit берётся сразу телефоном: наборы из `CROSS_BROWSER` и так задают
  // себе узкое окно (нижняя панель есть только там), и настольный Safari с
  // навязанным окном телефона был бы буквальным повтором этого проекта, только
  // без касаний.
  { name: "phone-webkit", use: devices["iPhone 15"] },
  { name: "phone-chromium", use: devices["Pixel 7"] },
];

export default defineConfig({
  testDir: "./e2e",
  timeout: 30_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  // Заглушка держит состояние сценария в памяти процесса, и параллельные
  // работники переписывали бы его друг у друга.
  workers: 1,
  reporter: process.env.CI ? "github" : "list",
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    trace: "retain-on-failure",
    // Кабинет регистрирует service worker, и с ним `session-refresh.spec.ts`
    // на phone-webkit не досчитался ни одного похода в заглушку за
    // обновлением. Воркер включает себе только `orders-offline.spec.ts`,
    // которому он и нужен.
    serviceWorkers: "block",
  },
  projects: [
    // Основной движок: на нём идёт всё. Остальные добираются только тем, что
    // без них не проверить.
    { name: "chromium", use: devices["Desktop Chrome"] },
    ...engines.map((engine) => ({
      ...engine,
      testMatch: CROSS_BROWSER,
    })),
  ],
  webServer: [
    {
      command: "node e2e/fixtures/api-server.mjs",
      port: FIXTURE_PORT,
      env: { FIXTURE_PORT: String(FIXTURE_PORT) },
      // Никогда не переиспользовать: на занятом порту Playwright молча возьмёт
      // чужой сервер за свой, и весь набор будет сторожить чужие ответы. Лучше
      // громкий отказ на старте, чем зелёный прогон ни о чём.
      reuseExistingServer: false,
    },
    {
      command: "npm run build && npm run start:local",
      port: PORT,
      timeout: 300_000,
      // Переменная процесса сильнее `.env.local`: `start:local` зовёт node с
      // `--env-file-if-exists`, а там окружение перебивает файл. Поэтому
      // локальный прогон не утащит запросы на настоящий api-server, даже если
      // у разработчика в `.env.local` прописан живой адрес.
      env: {
        NEXT_DIST_DIR: ".next-e2e",
        PORT: String(PORT),
        INTERNAL_API_BASE_URL: `http://127.0.0.1:${FIXTURE_PORT}`,
        SITE_ORIGIN: `http://127.0.0.1:${PORT}`,
        ASSET_VERSION: "e2e",
        // Пусто = Sentry выключен (`src/lib/sentry-config.ts`). Переменная
        // `NEXT_PUBLIC_*` вшивается при `next build`, поэтому стоит здесь, где
        // её видит и сборка, и запуск. Без неё прогон слал в боевой GlitchTip
        // сценарии заглушки — «Сессия исчерпана» из `session-refresh.spec.ts`.
        NEXT_PUBLIC_SENTRY_DSN: "",
      },
      reuseExistingServer: !process.env.CI,
    },
  ],
});
