import { devices, type Page } from "@playwright/test";

import { expect, signIn, signOut, test } from "./support";

/**
 * Заказы без связи с сервером (NEC-457).
 *
 * Связь подменяется на уровне контекста, а не страницы: копию документа и
 * чанков держит service worker, и его запросы `page.route` не видит. Режимов
 * три: `up`, `down` (обрыв) и `hang` (белый список: запрос уходит, ответа
 * нет). `/api/**` в режиме `up` уводится на заглушку, как в `support.ts`;
 * `companyPage` здесь не годится, его `page.route` перехватывал бы api раньше
 * контекста и в режиме `down`.
 *
 * Чего набор НЕ проверяет: миниатюры (в фикстурах `avatar_url: null`, бакет
 * отдаёт CORS только боевому origin) и настоящий Safari в установленном
 * приложении. Это проверяется телефоном.
 */

const APP_PORT = "3099";
const FIXTURE = `http://127.0.0.1:${process.env.FIXTURE_PORT ?? "8477"}`;

type Link = { state: "up" | "down" | "hang" };

async function connect(page: Page): Promise<Link> {
  const link: Link = { state: "up" };
  await page.context().route("**/*", async (route) => {
    const url = new URL(route.request().url());
    if (url.port !== APP_PORT) return route.continue();
    if (link.state === "down") return route.abort("internetdisconnected");
    // Белый список: пакеты уходят, ответа нет. Запрос остаётся висеть.
    if (link.state === "hang") return;
    if (url.pathname.startsWith("/api/")) {
      return route.continue({ url: `${FIXTURE}${url.pathname}${url.search}` });
    }
    return route.continue();
  });
  return link;
}

async function savedDetailIds(page: Page): Promise<number[]> {
  return page.evaluate(async () => {
    const names = (await indexedDB.databases()).map((db) => db.name);
    if (!names.includes("buildshop-orders")) return [];
    const db = await new Promise<IDBDatabase>((resolve, reject) => {
      const request = indexedDB.open("buildshop-orders");
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
    try {
      if (!db.objectStoreNames.contains("details")) return [];
      return await new Promise<number[]>((resolve) => {
        const request = db.transaction("details").objectStore("details").getAllKeys();
        request.onsuccess = () => resolve(request.result as number[]);
        request.onerror = () => resolve([]);
      });
    } finally {
      db.close();
    }
  });
}

/** Онлайн-заход, после которого на телефоне есть оболочка, список и карточки активных. */
async function warmCopy(page: Page): Promise<void> {
  await page.goto("/orders");
  await expect(page.locator(".order-row").first()).toBeVisible();
  // Первый заход ставит воркер, копию документа снимает уже второй.
  await page.waitForFunction(() => navigator.serviceWorker?.controller != null);
  await page.reload();
  await expect(page.locator(".order-row").first()).toBeVisible();
  await expect
    .poll(
      () => page.evaluate(async () => Boolean(await caches.match("/orders", { cacheName: "era-orders-shell" }))),
      { timeout: 15_000 },
    )
    .toBe(true);
  await expect.poll(() => savedDetailIds(page), { timeout: 15_000 }).toEqual(
    expect.arrayContaining([501, 503, 504]),
  );
}

test.use({ serviceWorkers: "allow" });

test.describe("заказы без связи на широком экране", () => {
  let link: Link;

  test.beforeEach(async ({ api, page }) => {
    await api.scenario("idle", "company");
    await signIn(page);
    link = await connect(page);
    await warmCopy(page);
  });

  test("список открывается из копии с плашкой", async ({ page }) => {
    link.state = "down";
    // Копия документа снята с серверной разметки другого часа и без данных:
    // расхождение с клиентом обязано чиниться состоянием, а не гидратацией.
    const errors: string[] = [];
    page.on("console", (message) => {
      if (message.type() === "error") errors.push(message.text());
    });
    await page.reload();
    await expect(page.locator(".orders-offline-line").first()).toHaveText(/^Офлайн\. Заказы на \d{2}:\d{2}$/);
    await page.getByRole("tab", { name: /Все/ }).click();
    await expect(page.locator(".order-row")).toHaveCount(4);
    expect(errors.filter((text) => /hydrat/i.test(text))).toEqual([]);
  });

  test("сохранённый заказ открывается, несохранённый говорит об этом", async ({ page }) => {
    link.state = "down";
    await page.goto("/orders?order=504");
    await expect(page).toHaveURL(/[?&]order=504\b/);
    await expect(page.getByRole("heading", { name: "Олег Смирнов" })).toBeVisible();
    await expect(page.getByText("Стул «Ясень»")).toBeVisible();

    await page.goto("/orders?order=502");
    await expect(
      page.getByText("Этот заказ не сохранён на телефоне. Откроется, когда появится сеть."),
    ).toBeVisible();
    await expect(page.getByRole("heading", { name: "Иван Петров" })).toBeVisible();
  });

  test("изменения без связи недоступны", async ({ page }) => {
    link.state = "down";
    await page.goto("/orders?order=503");
    await expect(page.getByRole("heading", { name: "Мария Соколова" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Отметить результат" })).toBeDisabled();
    for (const button of await page.getByRole("button", { name: "Добавить", exact: true }).all()) {
      await expect(button).toBeDisabled();
    }
  });

  test("другой раздел без связи: экран вместо перехода", async ({ page }) => {
    link.state = "down";
    await page.reload();
    await expect(page.locator(".orders-offline-line").first()).toBeVisible();
    await page.locator('aside a[href="/products"]').click();
    await expect(page.getByText("Этот раздел работает только с сетью")).toBeVisible();
    await expect(page).toHaveURL(/\/orders/);
    await page.getByRole("link", { name: "К заказам" }).click();
    await expect(page.getByText("Этот раздел работает только с сетью")).toBeHidden();
  });

  test("белый список: сервер молчит, копия приходит по таймауту", async ({ page }) => {
    link.state = "hang";
    // Не ждать `load`: шрифтов `/static/fonts` в стенде нет (их раздаёт nginx),
    // в кеш воркера они не попадают, и в режиме `hang` их запросы висят вечно.
    // Вопрос теста — пришла ли копия, а на это ответит плашка ниже.
    await page.reload({ waitUntil: "commit" });
    await expect(page.locator(".orders-offline-line").first()).toBeVisible({ timeout: 15_000 });
    await page.getByRole("tab", { name: /Все/ }).click();
    await expect(page.locator(".order-row")).toHaveCount(4);
  });

  test("связь вернулась: плашка уходит сама, и об этом говорят словами", async ({ page }) => {
    link.state = "down";
    await page.reload();
    const line = page.locator(".orders-offline-line").first();
    await expect(line).toBeVisible();
    link.state = "up";
    await expect(line).toBeHidden({ timeout: 15_000 });
    await expect(page.getByText("Связь восстановлена. Все разделы снова доступны")).toBeVisible();
  });

  test("связь вернулась на экране «нужна сеть»: раздел открывается сам", async ({ page }) => {
    link.state = "down";
    await page.reload();
    await expect(page.locator(".orders-offline-line").first()).toBeVisible();
    await page.locator('aside a[href="/products"]').click();
    await expect(page.getByText("Этот раздел работает только с сетью")).toBeVisible();

    // Дозор спрашивает `/api/health` раз в пять секунд: ждать ответа сотни
    // заказов, редеющего до тридцати, человеку перед запертым разделом нечего.
    link.state = "up";
    await expect(page).toHaveURL(/\/products(?:\?|$)/, { timeout: 15_000 });
    await expect(page.getByText("Связь восстановлена. Все разделы снова доступны")).toBeVisible();
  });

  test("выход стирает копию", async ({ page }) => {
    await signOut(page);
    await page.waitForURL((url) => url.pathname === "/");
    await expect
      .poll(() =>
        page.evaluate(async () => ({
          db: (await indexedDB.databases()).some((db) => db.name === "buildshop-orders"),
          shell: await caches.has("era-orders-shell"),
        })),
      )
      .toEqual({ db: false, shell: false });
  });
});

test.describe("копия заказов при обычном дне", () => {
  // В «Заказы» приходят клиентским переходом из другого раздела, и навигации на
  // /orders воркер не видит. Копию документа тогда снимает просьба страницы.
  test("клиентский переход с воркером: разделы открываются, копия снята, запуск без связи ведёт в неё", async ({
    api,
    page,
  }) => {
    await api.scenario("idle", "company");
    await signIn(page);
    const link = await connect(page);

    await page.goto("/analytics");
    await expect(page.locator("main")).toContainText("Показы", { timeout: 20_000 });
    const controlled = () => page.waitForFunction(() => navigator.serviceWorker?.controller != null, null, {
      timeout: 10_000,
    });
    await controlled().catch(async () => {
      await page.reload();
      await expect(page.locator("main")).toContainText("Показы", { timeout: 20_000 });
      await controlled();
    });

    // Метка на окне переживает только клиентский переход: перезагрузка её сотрёт.
    await page.evaluate(() => {
      (window as unknown as { __sameDocument?: boolean }).__sameDocument = true;
    });
    const sameDocument = () =>
      page.evaluate(() => (window as unknown as { __sameDocument?: boolean }).__sameDocument === true);

    await page.locator('aside a[href="/orders"]').click();
    await expect(page).toHaveURL(/\/orders(?:\?|$)/);
    await expect(page.locator(".order-row").first()).toBeVisible();
    expect(await sameDocument(), "в заказы пришли перезагрузкой, а не переходом").toBe(true);

    await page.locator('aside a[href="/analytics"]').click();
    await expect(page).toHaveURL(/\/analytics(?:\?|$)/);
    await expect(page.locator("main")).toContainText("Показы", { timeout: 20_000 });
    expect(await sameDocument(), "обратно пришли перезагрузкой, а не переходом").toBe(true);

    await expect
      .poll(
        () => page.evaluate(async () => Boolean(await caches.match("/orders", { cacheName: "era-orders-shell" }))),
        { timeout: 15_000 },
      )
      .toBe(true);

    link.state = "down";
    await page.goto("/pwa/start.html");
    await expect(page).toHaveURL(/\/orders(?:\?|$)/, { timeout: 15_000 });
    await expect(page.locator(".orders-offline-line").first()).toBeVisible({ timeout: 15_000 });
  });
});

test.describe("заказы без связи на телефоне", () => {
  test.use({ viewport: devices["Pixel 7"].viewport, hasTouch: true, isMobile: true });

  test("полоса внизу: плашка и звонок вместо действий", async ({ api, page }) => {
    await api.scenario("idle", "company");
    await signIn(page);
    const link = await connect(page);
    await warmCopy(page);

    link.state = "down";
    await page.goto("/orders?order=503");
    const bar = page.locator(".orders-actionbar");
    await expect(bar.locator(".orders-offline-line")).toHaveText(/^Офлайн\. Заказы на/);
    await expect(bar.locator('a[href="tel:+79990000002"]')).toBeVisible();
    await expect(bar.getByRole("button", { name: "Отметить результат" })).toHaveCount(0);
  });
});
