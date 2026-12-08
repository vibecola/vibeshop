import { expect, test } from "./support";

/**
 * Подсказки об обновлениях («обучалка»): показ, отметка, повтор.
 *
 * Сторожится не картинка, а договор с человеком и с сервером:
 *
 * - подсказка показывается сама один раз, и сервер узнаёт, чем она кончилась;
 * - виденное на сервере не показывается на этом устройстве, и к серверу за
 *   ним больше не ходят;
 * - вырез стоит на настоящей кнопке, а «Далее» открывает панель, в которой
 *   лежит следующая цель. Иначе подсказка показывала бы пустоту;
 * - `?tour=` показывает заново, минуя отметки.
 *
 * Телефон и стол проверяются оба: деревья у них разные, и шаги свои.
 */

const TOUR = "account-switcher-2026-09";
const OVERLAY = `[data-tour-overlay="${TOUR}"]`;
const NEXT = `${OVERLAY} [data-tour-primary]`;
const SEEN = "GET /api/users/me/tours";

/** Что сайт записал на сервер. */
async function marked(request: import("@playwright/test").APIRequestContext) {
  const res = await request.get(`http://127.0.0.1:${process.env.FIXTURE_PORT ?? "8477"}/__tours`);
  return (await res.json()) as { tour_id: string; outcome: string; step: number }[];
}

/**
 * Вырез стоит на элементе с этой меткой: рамки совпадают с точностью до зазора.
 *
 * Видимый элемент ищется теми же признаками, что в `components/tour/dom.ts`:
 * закрытая панель на столе стоит в разметке с `opacity-0` и `inert`, и для
 * `:visible` Playwright она видима. Обе рамки меряются в одном кадре, внутри
 * опроса: цель может ещё ехать в открывающемся меню, а вырез идёт за ней.
 */
async function expectSpotlightOn(page: import("@playwright/test").Page, mark: string) {
  await expect
    .poll(
      () =>
        page.evaluate(
          ([sel, name]) => {
            const shown = (el: Element) =>
              el.getClientRects().length > 0 &&
              !el.closest("[inert], [aria-hidden='true']") &&
              getComputedStyle(el).visibility !== "hidden";
            const target = Array.from(document.querySelectorAll(`[data-tour="${name}"]`)).find(
              shown,
            );
            const cut = document.querySelector(sel)?.querySelector(".tour-pulse")?.parentElement;
            if (!target || !cut) return `нет ${target ? "выреза" : "цели"} для ${name}`;
            const t = target.getBoundingClientRect();
            const c = cut.getBoundingClientRect();
            const ok =
              Math.abs(c.top + 6 - t.top) < 2 &&
              Math.abs(c.left + 6 - t.left) < 2 &&
              Math.abs(c.width - 12 - t.width) < 2;
            return ok
              ? "ok"
              : `вырез ${Math.round(c.left)},${Math.round(c.top)} против цели ${Math.round(t.left)},${Math.round(t.top)}`;
          },
          [OVERLAY, mark] as const,
        ),
      { timeout: 5_000 },
    )
    .toBe("ok");
}

/** Панель или шторка закрыта: у неё `aria-hidden`, а не снятие из разметки. */
function closed(page: import("@playwright/test").Page, mark: string) {
  return expect(page.locator(`[data-tour="${mark}"]`).first()).toHaveAttribute(
    "aria-hidden",
    "true",
  );
}

test.describe("стол", () => {
  test("показывается сама, ведёт по панели аккаунта и пишет исход", async ({
    companyPage: page,
    api,
    request,
  }) => {
    await page.goto("/products");

    const overlay = page.locator(OVERLAY);
    await expect(overlay).toBeVisible({ timeout: 10_000 });
    await expect(overlay.getByText("1 из 3")).toBeVisible();
    await expectSpotlightOn(page, "account-button");

    // «Далее» сам открывает панель: цель второго шага лежит в ней.
    await page.locator(NEXT).click();
    await expect(page.locator('[data-tour="account-panel"]')).toBeVisible();
    await expectSpotlightOn(page, "logout");

    await page.locator(NEXT).click();
    await expectSpotlightOn(page, "add-account");
    await expect(page.locator(NEXT)).toHaveText(/Понятно/);

    await page.locator(NEXT).click();
    await expect(overlay).toHaveCount(0);
    // Панель, открытую подсказкой, подсказка и закрыла.
    await closed(page, "account-panel");

    await expect
      .poll(() => marked(request))
      .toEqual([{ tour_id: TOUR, outcome: "completed", step: 2 }]);
    // Спросили сервер один раз: дальше решённое лежит на устройстве.
    expect((await api.calls())[SEEN]).toBe(1);

    // Следующий экран: подсказки нет, к серверу не ходили.
    await page.goto("/orders");
    await page.waitForTimeout(1800);
    await expect(page.locator(OVERLAY)).toHaveCount(0);
    expect((await api.calls())[SEEN]).toBe(1);
  });

  test("Escape пропускает и пишет шаг, на котором закрыли", async ({
    companyPage: page,
    request,
  }) => {
    await page.goto("/products");
    const overlay = page.locator(OVERLAY);
    await expect(overlay).toBeVisible({ timeout: 10_000 });
    await page.locator(NEXT).click();
    await expect(page.locator('[data-tour="account-panel"]')).toBeVisible();

    await page.keyboard.press("Escape");
    await expect(overlay).toHaveCount(0);
    // Escape закрыл подсказку, а панель за ней закрыло действие шага.
    await closed(page, "account-panel");
    await expect
      .poll(() => marked(request))
      .toEqual([{ tour_id: TOUR, outcome: "skipped", step: 1 }]);
  });

  test("виденное на другом устройстве не показывается", async ({ companyPage: page, api }) => {
    await api.scenario("idle", "company", { toursSeen: TOUR });
    await page.goto("/products");
    await page.waitForTimeout(1800);
    await expect(page.locator(OVERLAY)).toHaveCount(0);
    expect((await api.calls())[SEEN]).toBe(1);
  });

  test("аккаунту, созданному после выхода, переезд не объясняют", async ({
    companyPage: page,
    api,
  }) => {
    await api.scenario("idle", "company", { accountCreatedAt: "2026-09-26T00:00:00Z" });
    await page.goto("/products");
    await page.waitForTimeout(1800);
    await expect(page.locator(OVERLAY)).toHaveCount(0);
  });

  test("?tour= показывает заново и убирает параметр из адреса", async ({
    companyPage: page,
    api,
  }) => {
    await api.scenario("idle", "company", { toursSeen: TOUR });
    await page.goto(`/products?tour=${TOUR}`);
    await expect(page.locator(OVERLAY)).toBeVisible({ timeout: 10_000 });
    await expect.poll(() => page.evaluate(() => window.location.search)).toBe("");
  });

  test("страница «Что нового» ведёт на повторный показ", async ({ companyPage: page, api }) => {
    await api.scenario("idle", "company", { toursSeen: TOUR });
    await page.goto("/whats-new");
    await expect(page.getByRole("heading", { name: "Что нового" })).toBeVisible();
    await page.getByRole("link", { name: "Показать где" }).click();
    await expect(page.locator(OVERLAY)).toBeVisible({ timeout: 10_000 });
  });
});

/**
 * Телефон: размер и касания, без смены движка. `devices["Pixel 7"]` целиком
 * сюда нельзя: он несёт `defaultBrowserType`, а его в `describe` менять
 * запрещено. Движок и так chromium, как у проекта.
 */
const PHONE = { viewport: { width: 412, height: 915 }, hasTouch: true, isMobile: true };

test.describe("телефон с нижней панелью", () => {
  test.use(PHONE);

  test("ведёт через «Ещё», карточку аккаунта и шторку", async ({ companyPage: page, request }) => {
    await page.goto("/products");
    const overlay = page.locator(OVERLAY);
    await expect(overlay).toBeVisible({ timeout: 10_000 });
    await expect(overlay.getByText("1 из 4")).toBeVisible();
    await expectSpotlightOn(page, "nav-more");

    await page.locator(NEXT).click();
    await expectSpotlightOn(page, "account-card");

    await page.locator(NEXT).click();
    await expectSpotlightOn(page, "logout");

    await page.locator(NEXT).click();
    await expectSpotlightOn(page, "add-account");

    await page.locator(NEXT).click();
    await expect(overlay).toHaveCount(0);
    // Шторка аккаунта закрыта: кнопки «Выйти» на экране нет.
    await expect(page.locator('[role="dialog"][aria-label="Мебельный дом"]')).toHaveAttribute(
      "aria-hidden",
      "true",
    );
    await expect
      .poll(() => marked(request))
      .toEqual([{ tour_id: TOUR, outcome: "completed", step: 3 }]);
  });

  test("карточка не накрывает нижнюю панель", async ({ companyPage: page }) => {
    await page.goto("/products");
    const overlay = page.locator(OVERLAY);
    await expect(overlay).toBeVisible({ timeout: 10_000 });
    const card = overlay
      .locator("[data-tour-primary]")
      .locator("xpath=ancestor::div[contains(@class,'rounded-2xl')][1]");
    const nav = page.locator('nav[aria-label="Разделы кабинета"]');
    const cardBox = await card.boundingBox();
    const navBox = await nav.boundingBox();
    expect(
      cardBox && navBox && cardBox.y + cardBox.height <= navBox.y + 1,
      "карточка легла на панель",
    ).toBe(true);
  });
});

test.describe("телефон с нижней панелью: мастер", () => {
  test.use(PHONE);

  test("ведёт через «Ещё», как у компании", async ({ masterPage: page, request }) => {
    await page.goto("/expert/portfolio");

    const overlay = page.locator(OVERLAY);
    await expect(overlay).toBeVisible({ timeout: 10_000 });
    await expect(overlay.getByText("1 из 4")).toBeVisible();
    await expectSpotlightOn(page, "nav-more");

    await page.locator(NEXT).click();
    await expectSpotlightOn(page, "account-card");

    await page.locator(NEXT).click();
    await expectSpotlightOn(page, "logout");

    await page.locator(NEXT).click();
    await expectSpotlightOn(page, "add-account");

    await page.locator(NEXT).click();
    await expect(overlay).toHaveCount(0);
    await expect
      .poll(() => marked(request))
      .toEqual([{ tour_id: TOUR, outcome: "completed", step: 3 }]);
  });
});
