import { expect, seedRefreshDueIn, test, withoutWebLocks } from "./support";

/**
 * Обновление токена: лок на все вкладки сразу и запасной путь без него.
 *
 * Самое дорогое место в сервисе. Ротация на сервере отзывает старый refresh
 * немедленно, и второе предъявление отозванного — сигнал кражи: сессия
 * отзывается. Пять открытых вкладок через час упираются в истёкший access
 * одновременно, и без лока четыре из них предъявили бы уже отозванный токен.
 *
 * `npm run test:auth` видит, что лок в коде НАПИСАН. Что он берётся и что пять
 * вкладок дают ОДИН запрос, не видит никто — на экране это не отражается
 * ничем. Отсюда счётчик обращений у заглушки: проверять нечем, кроме числа
 * походов.
 *
 * Обновление вызывается расписанием `SessionGuard`, а не подделкой 401.
 * Отметка «обновляли тогда-то» состаривается так, чтобы срок подошёл через
 * пару секунд после открытия, — это подстановка входа, а срок по-прежнему
 * считает сам `SessionGuard` своей формулой.
 */

/** Через сколько после открытия вкладки подойдёт срок обновления. */
const DUE_MS = 1_500;

/** Сколько ждать, прежде чем считать походы. С запасом на очередь лока. */
const SETTLE_MS = 6_000;

const REFRESH = "POST /api/auth/refresh";

test("пять вкладок обновляют куку один раз", async ({ browser, api }) => {
  await api.scenario("idle", "company");

  const context = await browser.newContext();
  await context.addCookies([
    { name: "access_token", value: "e2e-token", domain: "127.0.0.1", path: "/", sameSite: "Lax" },
  ]);
  // Перенаправление ставится на контекст, а не на каждую вкладку: пять
  // одинаковых перехватчиков — это пять мест, где однажды разойдутся адреса.
  await context.route("**/api/**", (route) => {
    const url = new URL(route.request().url());
    const fixture = `http://127.0.0.1:${process.env.FIXTURE_PORT ?? "8477"}`;
    return route.continue({ url: `${fixture}${url.pathname}${url.search}` });
  });

  const pages = [];
  for (let index = 0; index < 5; index += 1) {
    const page = await context.newPage();
    await seedRefreshDueIn(page, DUE_MS);
    pages.push(page);
  }
  // Открываем все и только потом ждём: последовательное ожидание развело бы
  // сроки по вкладкам, и гонки, ради которой всё написано, не случилось бы.
  await Promise.all(pages.map((page) => page.goto("/catalog-import")));
  await pages[0].waitForTimeout(SETTLE_MS);

  const calls = await api.calls();
  expect(
    calls[REFRESH] ?? 0,
    "каждая лишняя ротация предъявляет серверу уже отозванный токен",
  ).toBe(1);

  await context.close();
});

test("вкладка без Web Locks обновляет куку запасным путём", async ({
  page,
  api,
  companyPage,
}) => {
  // Старый Safari: Web Locks там нет вовсе. Гонка в этом случае возможна и
  // прощается окном снисхождения на сервере, но САМО обновление обязано
  // случиться — иначе такая вкладка через час просто встанет.
  void companyPage;
  await withoutWebLocks(page);
  await seedRefreshDueIn(page, DUE_MS);

  await page.goto("/catalog-import");
  await page.waitForTimeout(SETTLE_MS);

  expect((await api.calls())[REFRESH] ?? 0).toBe(1);
  await expect(page.getByRole("dialog", { name: "Сессия закончилась" })).toHaveCount(0);
});

test("проигранная гонка не поднимает окно",async ({ page, api, companyPage }) => {
  void companyPage;
  // Один отказ — ещё не приговор. Ровно так выглядит ротация, сделанная мимо
  // нашего лока: гейт `/api/auth/web-session` обновляет пару на обычном
  // переходе по ссылке, и кука на руках у вкладки устаревает на один шаг.
  // Второй запрос уходит уже со свежей.
  await api.scenario("session-race");
  await seedRefreshDueIn(page, DUE_MS);

  await page.goto("/catalog-import");
  await page.waitForTimeout(SETTLE_MS);

  await expect(
    page.getByRole("dialog", { name: "Сессия закончилась" }),
    "человека выкинуло из кабинета за один проигранный запрос",
  ).toHaveCount(0);
  expect((await api.calls())[REFRESH] ?? 0).toBeGreaterThanOrEqual(2);
});

test("лежащий сервер не разлогинивает", async ({ page, api, companyPage }) => {
  void companyPage;
  // 503 — это `unavailable`, а не `expired`. Плашка «войдите снова» здесь
  // означала бы, что человека выкинуло из кабинета из-за чужой аварии.
  await api.scenario("session-unavailable");
  await seedRefreshDueIn(page, DUE_MS);

  await page.goto("/catalog-import");
  await page.waitForTimeout(SETTLE_MS);

  await expect(page.getByRole("dialog", { name: "Сессия закончилась" })).toHaveCount(0);
  expect(page.url()).toContain("/catalog-import");
});
