import type { Page } from "@playwright/test";

import { expect, signIn, test } from "./support";

/**
 * Вступление при первом запуске установленного приложения: `/pwa/launch` →
 * `/pwa/welcome` → кабинет.
 *
 * Развилка проверяется заголовком ответа, как и гейт: запуск отвечает 307, и
 * это решение сервера. Сам экран — в браузере: страницы листаются кнопками,
 * «Начать» уходит формой, и после неё на устройстве обязана остаться кука на
 * год, поставленная сервером, а не скриптом.
 */

const WELCOME = "/pwa/welcome";
const COOKIE = "pwa_welcome_seen";
const WEB_SESSION = `/api/auth/web-session?next=${encodeURIComponent("/pwa/launch?r=1")}&anon=`;

/** Устройство, где вступление уже показывали. */
async function markSeen(page: Page): Promise<void> {
  await page.context().addCookies([
    { name: COOKIE, value: "1", domain: "127.0.0.1", path: "/", httpOnly: true, sameSite: "Lax" },
  ]);
}

function heading(page: Page) {
  return page.getByRole("heading", { level: 1 });
}

async function expectSeenCookie(page: Page): Promise<void> {
  const cookie = (await page.context().cookies()).find((c) => c.name === COOKIE);
  expect(cookie, "после «Начать» куки «показано» нет").toBeTruthy();
  // Срок с ответа сервера, а не сессионный: иначе вступление вернётся при
  // следующем запуске.
  expect(cookie!.expires).toBeGreaterThan(Date.now() / 1000 + 300 * 86_400);
}

test.describe("развилка на запуске", () => {
  test("гость на первом запуске уходит во вступление через anon", async ({ gate }) => {
    // Гость до `/pwa/launch?r=1` не доедет: web-session без сессии ведёт по
    // `anon`, и это единственный способ показать ему вступление.
    expect(await gate("/pwa/launch")).toBe(`${WEB_SESSION}${encodeURIComponent(WELCOME)}`);
  });

  test("гость, которому уже показывали, уходит на главную", async ({ page, gate }) => {
    await markSeen(page);
    expect(await gate("/pwa/launch")).toBe(`${WEB_SESSION}%2F`);
  });

  test("вошедший на первом запуске попадает во вступление", async ({ page, api, gate }) => {
    await api.scenario("idle", "company");
    await signIn(page);
    expect(await gate("/pwa/launch")).toBe(WELCOME);
  });

  test("с кукой запуск ведёт сразу в кабинет", async ({ page, api, gate }) => {
    await api.scenario("specialist");
    await signIn(page);
    await markSeen(page);
    expect(await gate("/pwa/launch")).toBe("/expert/portfolio");
  });

  test("молчание api-server вступления не получает", async ({ page, api, gate }) => {
    // Кто пришёл, неизвестно: чужой набор страниц хуже главной.
    await api.scenario("api-down");
    await signIn(page);
    expect(await gate("/pwa/launch")).toBe("/");
  });

  test("удалённый аккаунт получает свою страницу раньше вступления", async ({
    page,
    api,
    gate,
  }) => {
    await api.scenario("deleted");
    await signIn(page);
    expect(await gate("/pwa/launch")).toBe("/account-disabled");
  });
});

test.describe("экран вступления", () => {
  test("компания листает свои четыре страницы и уходит в кабинет", async ({
    companyPage: page,
  }) => {
    await page.goto(WELCOME);
    await expect(heading(page)).toHaveText("Сайт теперь как приложение");
    await expect(page.getByText("Страница 1 из 4")).toBeAttached();
    // «Назад» на первой странице некуда, но место под ней остаётся.
    await expect(page.getByRole("button", { name: "Назад" })).toBeHidden();

    await page.getByRole("button", { name: "Далее" }).click();
    await expect(heading(page)).toHaveText("Заказы под рукой");
    await page.getByRole("button", { name: "Назад" }).click();
    await expect(heading(page)).toHaveText("Сайт теперь как приложение");

    for (const title of ["Заказы под рукой", "Заказы клиента по коду", "Аналитика всегда рядом"]) {
      await page.getByRole("button", { name: "Далее" }).click();
      await expect(heading(page)).toHaveText(title);
    }
    // На последней странице листать некуда: правая кнопка завершает.
    await expect(page.getByRole("button", { name: "Далее" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Пропустить" })).toBeHidden();

    await page.getByRole("button", { name: "Начать" }).click();
    await expect(page).toHaveURL(/\/products$/);
    await expectSeenCookie(page);
  });

  test("«Пропустить» помнит показанное так же, как «Начать»", async ({ companyPage: page }) => {
    await page.goto(WELCOME);
    await page.getByRole("button", { name: "Пропустить" }).click();
    await expect(page).toHaveURL(/\/products$/);
    await expectSeenCookie(page);
  });

  test("эксперт читает про портфолио, статьи и аналитику", async ({ expertPage: page }) => {
    await page.goto(WELCOME);
    await expect(page.getByText("Страница 1 из 4")).toBeAttached();
    await page.getByRole("button", { name: "Далее" }).click();
    await expect(heading(page)).toHaveText("Портфолио с телефона");
    await page.getByRole("button", { name: "Далее" }).click();
    await expect(heading(page)).toHaveText("Статьи о вашей работе");
    await page.getByRole("button", { name: "Далее" }).click();
    await expect(heading(page)).toHaveText("Аналитика всегда рядом");
    await expect(page.getByText("ваши проекты")).toBeVisible();
  });

  test("мастеру не обещают разделов, которых у него нет", async ({ page, api }) => {
    await api.scenario("master");
    await signIn(page);
    await page.goto(WELCOME);
    await expect(page.getByText("Страница 1 из 2")).toBeAttached();
    await page.getByRole("button", { name: "Далее" }).click();
    await expect(heading(page)).toHaveText("Портфолио с телефона");
    await expect(page.getByRole("button", { name: "Начать" })).toBeVisible();
  });

  test("гость видит полный набор и в конце «Войти»", async ({ page }) => {
    await page.goto(WELCOME);
    await expect(page.getByText("Страница 1 из 6")).toBeAttached();
    for (let step = 0; step < 5; step += 1) {
      await page.getByRole("button", { name: "Далее" }).click();
    }
    await expect(heading(page)).toHaveText("Аналитика всегда рядом");
    await expect(page.getByText("ваши товары или проекты")).toBeVisible();
    await page.getByRole("button", { name: "Войти" }).click();
    await expect(page).toHaveURL(/\/login$/);
    await expectSeenCookie(page);
  });

  test("адрес после «Начать» не уводит с сайта", async ({ page }) => {
    // Скрытое поле формы можно подменить: наружу такой адрес уйти не должен.
    const res = await page.context().request.post("/pwa/welcome/done", {
      form: { next: "//evil.example/" },
      maxRedirects: 0,
    });
    expect(res.status()).toBe(303);
    expect(res.headers()["location"]).toBe("/");
  });
});
