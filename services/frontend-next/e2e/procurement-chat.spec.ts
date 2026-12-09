/**
 * Обсуждение заявки ведёт себя как мессенджер (`components/procurement-chat/ChatThread`):
 * на широком экране поле ввода видно без прокрутки страницы, своё сообщение правится, на
 * телефоне смахивание влево отвечает, удержание открывает меню. Касания — настоящие
 * (`Input.dispatchTouchEvent`), а не мышь: жесты слушают только палец.
 */
import type { Page } from "@playwright/test";

import { expect, test } from "./support";
const scenario = { procurement: true, toursSeen: "procurement-expert-2026-11" };
const SOFAS = "Два дивана в светлой ткани для гостиной";

/** Заявка открывается строкой списка, ветка — кнопкой чата в карточке предложения. */
async function openChat(page: Page) {
  await page.getByRole("button", { name: new RegExp(`^${SOFAS}`) }).click();
  await page.getByRole("article").filter({ hasText: "Северная мебельная мастерская" })
    .getByRole("button", { name: /^Чат с Северная мебельная мастерская/ }).click();
}

test.describe("desktop", () => {
  test("panel fits the screen, edit own message", async ({ expertPage: page, api }) => {
    await api.scenario("specialist", "specialist", scenario);
    await page.setViewportSize({ width: 1366, height: 650 });
    await page.routeWebSocket("**/api/support/ws", () => {});
    await page.goto("/expert/procurement/41");
    await openChat(page);
    const input = page.getByRole("textbox", { name: /Сообщение для/ });
    await expect(input).toBeInViewport({ ratio: 1 });
    await expect(page.getByRole("button", { name: "Отправить сообщение", exact: true })).toBeInViewport({ ratio: 1 });
    const panel = page.getByRole("region", { name: /^Заявка:/ });
    const box = await panel.boundingBox();
    expect(box!.y + box!.height).toBeLessThanOrEqual(650);
    const mine = page.getByText("Стационарная посадка, глубина до 100 см", { exact: false }).first();
    await mine.hover();
    await page.getByRole("button", { name: "Изменить сообщение" }).first().click();
    await expect(page.getByText("Редактирование")).toBeVisible();
    await expect(input).toBeFocused();
    await input.fill("Стационарная посадка, глубина до 95 см.");
    await page.getByRole("button", { name: "Сохранить правку" }).click();
    await expect(page.getByText("Стационарная посадка, глубина до 95 см.")).toBeVisible();
    await expect(page.getByText(/изменено ·/)).toBeVisible();
  });
});

test.describe("phone", () => {
  test.use({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 844 } });
  test("swipe left replies, long press opens the menu", async ({ expertPage: page, api }) => {
    await api.scenario("specialist", "specialist", scenario);
    await page.routeWebSocket("**/api/support/ws", () => {});
    await page.goto("/expert/procurement/41");
    // Страница под шторкой не меняется: панель заявки на телефоне — шторка, а не блок в
    // странице, иначе высота страницы скакала бы на открытии и закрытии чата.
    const main = page.locator("main");
    await expect(page.getByRole("button", { name: new RegExp(`^${SOFAS}`) })).toBeVisible();
    await page.waitForTimeout(400);
    const before = await main.evaluate((el) => el.scrollHeight);
    await openChat(page);
    await page.waitForTimeout(600);
    expect(await main.evaluate((el) => el.scrollHeight)).toBe(before);
    // В чате низ отдан полю ввода: «Выбрать» и «Не подходит» живут на вкладке «Предложения».
    const sheet = page.getByRole("dialog", { name: "Северная мебельная мастерская" });
    await expect(sheet.getByRole("button", { name: "Не подходит" })).toHaveCount(0);
    const bubble = sheet.getByText("Отлично, приложили предложение", { exact: false });
    const b = (await bubble.boundingBox())!;
    const cdp = await page.context().newCDPSession(page);
    const x = b.x + b.width - 20, y = b.y + b.height / 2;
    await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y }] });
    for (let i = 1; i <= 10; i++) {
      await cdp.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x: x - i * 9, y }] });
      await page.waitForTimeout(16);
    }
    await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    await expect(page.getByText("Ответ: Северная мебельная мастерская")).toBeVisible();
    await expect(page.getByRole("textbox", { name: /Сообщение для/ })).toBeFocused();
    await page.getByRole("button", { name: "Отменить ответ" }).click();

    // long press on own message
    const mine = sheet.getByText("Стационарная посадка, глубина до 100", { exact: false });
    const m = (await mine.boundingBox())!;
    await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x: m.x + 30, y: m.y + 10 }] });
    await page.waitForTimeout(600);
    await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    // Меню прямо под сообщением, поверх размытого экрана; пузырь с пунктами видны целиком.
    const menu = page.getByRole("menu", { name: "Действия с сообщением" });
    await expect(menu.getByRole("menuitem", { name: "Изменить" })).toBeVisible();
    // Удержание — наше меню, а не выделение iOS: ни пункт под пальцем, ни текст не выделяются.
    expect(await menu.evaluate((el) => getComputedStyle(el).userSelect)).toBe("none");
    expect(await mine.evaluate((el) => getComputedStyle(el).userSelect)).toBe("none");
    expect(await page.evaluate(() => String(window.getSelection() ?? ""))).toBe("");
    await expect(menu.getByRole("menuitem", { name: "Копировать" })).toBeVisible();
    await page.waitForTimeout(400);
    const box = (await menu.boundingBox())!;
    expect(box.y).toBeGreaterThanOrEqual(0);
    expect(box.y + box.height).toBeLessThanOrEqual(844);
    await page.screenshot({ path: "test-results/chat-message-menu.png" });
    await menu.getByRole("menuitem", { name: "Изменить" }).click();
    await expect(page.getByText("Редактирование")).toBeVisible();
  });

  test("sheet fills the screen and stays above the keyboard", async ({ expertPage: page, api }) => {
    await api.scenario("specialist", "specialist", scenario);
    await page.routeWebSocket("**/api/support/ws", () => {});
    await page.goto("/expert/procurement/41");
    await openChat(page);
    await page.waitForTimeout(600);
    const dialog = page.getByRole("dialog", { name: "Северная мебельная мастерская" });
    const input = page.getByRole("textbox", { name: /Сообщение для/ });
    await expect(input).toHaveAttribute("placeholder", "Сообщение");
    // Переписка — шторка во весь экран: верх у безопасной зоны (здесь 0 + зазор 8px), с ручкой.
    const full = (await dialog.boundingBox())!;
    expect(full.y).toBeLessThanOrEqual(12);
    expect(full.y + full.height).toBeGreaterThan(840);
    // Над перепиской только «назад», компания и закрытие: ни текста заявки с правкой, ни
    // меню, ни категории, ни вкладок.
    await expect(dialog.getByRole("button", { name: "Назад к заявке" })).toBeVisible();
    await expect(dialog.getByRole("tablist")).toHaveCount(0);
    await expect(dialog.getByRole("button", { name: /^Действия с заявкой/ })).toHaveCount(0);
    await expect(dialog.getByText("Диваны", { exact: true })).toHaveCount(0);
    await expect(dialog.getByText(new RegExp(`^${SOFAS}`))).toHaveCount(0);
    await page.screenshot({ path: "test-results/chat-fullscreen.png" });

    // Клавиатуру не открывает ни один движок. Замер читает только visualViewport, поэтому
    // клавиатура здесь — он сам: ниже на её высоту (336 — как на iPhone 15) и, как делает
    // iOS, сдвинутый вверх, чтобы показать поле. Сдвиг и сломал первую версию на телефоне.
    const KEYBOARD = 336;
    for (const shift of [0, 180, KEYBOARD]) {
      await page.evaluate(([keyboard, offset]) => {
        const vv = window.visualViewport!;
        const height = window.innerHeight - keyboard;
        Object.defineProperty(vv, "height", { configurable: true, get: () => height });
        Object.defineProperty(vv, "offsetTop", { configurable: true, get: () => offset });
        vv.dispatchEvent(new Event("resize"));
      }, [KEYBOARD, shift]);
      await page.waitForTimeout(400);
      const top = shift, bottom = shift + 844 - KEYBOARD;
      const box = (await input.boundingBox())!;
      expect(box.y, `shift ${shift}`).toBeGreaterThanOrEqual(top);
      expect(box.y + box.height, `shift ${shift}`).toBeLessThanOrEqual(bottom);
      // Шторка целиком в видимой части: шапка с названием компании не уехала вверх.
      const sheet = (await dialog.boundingBox())!;
      expect(sheet.y, `shift ${shift}`).toBeGreaterThanOrEqual(top);
      expect(sheet.y + sheet.height, `shift ${shift}`).toBeLessThanOrEqual(bottom + 1);
      // Поле прижато к клавиатуре, а не висит над ней.
      expect(bottom - (box.y + box.height), `shift ${shift}`).toBeLessThan(40);
    }
    await page.screenshot({ path: "test-results/chat-keyboard.png" });
  });

  test("paperclip sends a photo without text", async ({ expertPage: page, api }) => {
    await api.scenario("specialist", "specialist", scenario);
    await page.routeWebSocket("**/api/support/ws", () => {});
    await page.goto("/expert/procurement/41");
    await openChat(page);
    await page.waitForTimeout(600);
    const sheet = page.getByRole("dialog", { name: "Северная мебельная мастерская" });
    const send = sheet.getByRole("button", { name: "Отправить сообщение" });
    await expect(send).toBeDisabled();
    // Скрепка открывает системный выбор; в тесте файл кладётся в то же поле напрямую.
    await expect(sheet.getByRole("button", { name: "Приложить фото или файл" })).toBeVisible();
    const png = Buffer.from(
      "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=",
      "base64",
    );
    await sheet.locator('input[type="file"]').setInputFiles({ name: "диван.png", mimeType: "image/png", buffer: png });
    await expect(sheet.getByRole("list", { name: "Вложения" }).getByRole("img")).toHaveCount(1);
    // Фото без подписи — тоже сообщение: отправка доступна, как только файл загрузился.
    await expect(send).toBeEnabled();
    await page.screenshot({ path: "test-results/chat-composer.png" });
    await send.click();
    await expect(sheet.getByRole("list", { name: "Вложения" })).toHaveCount(0);
    await sheet.getByRole("button", { name: /Открыть фото/ }).last().click();
    await expect(page.getByRole("dialog", { name: "Просмотр фото" })).toBeVisible();
    await page.getByRole("button", { name: "Закрыть просмотр" }).click();
    await page.waitForTimeout(500);
    await page.screenshot({ path: "test-results/chat-sent-photo.png" });
  });

  test("tap raises the sheet before focus and hides extras with the keyboard", async ({ expertPage: page, api }) => {
    await api.scenario("specialist", "specialist", scenario);
    await page.routeWebSocket("**/api/support/ws", () => {});
    await page.goto("/expert/procurement/41");
    await openChat(page);
    await page.waitForTimeout(600);
    const sheet = page.getByRole("dialog", { name: "Северная мебельная мастерская" });
    const input = page.getByRole("textbox", { name: /Сообщение для/ });
    const subtitle = sheet.locator("header").getByText(/в предложении$/);
    await expect(subtitle).toBeVisible();

    // Касание поля: шторка встаёт над будущей клавиатурой ДО фокуса, иначе iOS сдвигала бы
    // экран сама, и верх чата дёргался. Здесь клавиатура не откроется: шторка обязана вернуться.
    const box = (await input.boundingBox())!;
    const cdp = await page.context().newCDPSession(page);
    const at = { x: box.x + box.width / 2, y: box.y + box.height / 2 };
    await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [at] });
    await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    await expect(input).toBeFocused();
    await expect(page.locator("html.kb-open")).toHaveCount(1);
    const raised = (await input.boundingBox())!;
    expect(raised.y + raised.height).toBeLessThan(844 * 0.6);
    await expect(page.locator("html.kb-open")).toHaveCount(0, { timeout: 3000 });

    // Клавиатура открыта: вторичное прячется, переписке остаётся место.
    await page.evaluate(() => {
      const vv = window.visualViewport!;
      const height = window.innerHeight - 336;
      Object.defineProperty(vv, "height", { configurable: true, get: () => height });
      vv.dispatchEvent(new Event("resize"));
    });
    await expect(page.locator("html.kb-open")).toHaveCount(1);
    await expect(subtitle).toBeHidden();
    const typing = (await input.boundingBox())!;
    expect(typing.y + typing.height).toBeLessThanOrEqual(844 - 336);
    await page.screenshot({ path: "test-results/chat-keyboard-compact.png" });

    // Закрыли клавиатуру — всё на месте.
    await page.evaluate(() => {
      const vv = window.visualViewport!;
      const height = window.innerHeight;
      Object.defineProperty(vv, "height", { configurable: true, get: () => height });
      vv.dispatchEvent(new Event("resize"));
    });
    await expect(page.locator("html.kb-open")).toHaveCount(0);
    await expect(subtitle).toBeVisible();
  });
});

test.describe("phone back", () => {
  test.use({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 844 } });
  test("back slides the chat away and returns to the offers", async ({ expertPage: page, api }) => {
    await api.scenario("specialist", "specialist", scenario);
    await page.routeWebSocket("**/api/support/ws", () => {});
    await page.goto("/expert/procurement/41");
    await page.getByRole("button", { name: new RegExp(`^${SOFAS}`) }).click();
    await page.waitForTimeout(600);
    await page.screenshot({ path: "test-results/chat-step1-request.png" });
    await page.getByRole("article").filter({ hasText: "Северная мебельная мастерская" })
      .getByRole("button", { name: /^Чат с Северная мебельная мастерская/ }).click();
    // Середина выезда: переписка поднимается снизу во всю высоту поверх заявки.
    await page.waitForTimeout(150);
    await page.screenshot({ path: "test-results/chat-step2-sliding.png" });
    const chat = page.getByRole("dialog", { name: "Северная мебельная мастерская" });
    await expect(chat.getByRole("textbox", { name: /Сообщение для/ })).toBeVisible();
    await chat.getByRole("button", { name: "Назад к заявке" }).click();
    await expect(chat).toBeHidden();
    // Под перепиской ждала заявка на той же вкладке, откуда открыли чат.
    const request = page.getByRole("dialog", { name: "Заявка" });
    await expect(request.getByRole("tab", { name: /Предложения/ })).toHaveAttribute("aria-selected", "true");
    await expect(request.getByRole("article").filter({ hasText: "Северная мебельная мастерская" })).toBeVisible();
  });
});

test.describe("company thread", () => {
  const companyScenario = { procurement: true, toursSeen: "procurement-company-2026-11" };
  const FIXTURE = `http://127.0.0.1:${process.env.FIXTURE_PORT ?? "8477"}`;

  test("long thread opens on the last page and loads older on scroll up", async ({ companyPage: page, api }) => {
    await api.scenario("idle", "company", companyScenario);
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.routeWebSocket("**/api/support/ws", () => {});
    const seeded = await page.request.post(`${FIXTURE}/__procurement/company/long-thread`, {
      data: { requestId: 12, count: 80 },
    });
    expect(seeded.ok()).toBeTruthy();
    const pages: string[] = [];
    page.on("request", (request) => {
      const url = new URL(request.url());
      if (url.pathname === "/api/procurement/company/requests/12/messages") pages.push(url.search);
    });
    await page.goto("/procurement/12");
    // Счётчик вкладки — вся ветка, а не загруженная страница.
    await page.getByRole("tab", { name: /Обсуждение\s*81/ }).click();
    await expect(page.getByText("Реплика №80", { exact: true })).toBeVisible();
    // Последняя страница — 50 сообщений: исходное письмо дизайнера и реплики с 32-й.
    await expect(page.getByText("Реплика №32", { exact: true })).toHaveCount(1);
    await expect(page.getByText("Реплика №31", { exact: true })).toHaveCount(0);
    // Долистали до верха: старшая страница догружается.
    await page.getByText("Реплика №32", { exact: true }).scrollIntoViewIfNeeded();
    await expect(page.getByText("Реплика №1", { exact: true })).toHaveCount(1);
    expect(pages.some((search) => search.includes("before_id="))).toBe(true);
  });
});

test.describe("company phone", () => {
  test.use({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 844 } });

  test("discussion opens as a sheet, like the designer's", async ({ companyPage: page, api }) => {
    await api.scenario("idle", "company", { procurement: true, toursSeen: "procurement-company-2026-11" });
    await page.routeWebSocket("**/api/support/ws", () => {});
    await page.goto("/procurement/12");
    await page.getByRole("tab", { name: /Обсуждение/ }).click();
    const sheet = page.getByRole("dialog");
    const input = sheet.getByRole("textbox", { name: "Сообщение дизайнеру" });
    await expect(input).toBeVisible();
    await expect(sheet.getByText(/Подскажите, есть ли в наличии/)).toBeVisible();
    // Поле ввода на экране без прокрутки страницы (когда шторка доехала).
    await expect.poll(async () => {
      const box = await input.boundingBox();
      return box ? box.y + box.height : Infinity;
    }).toBeLessThanOrEqual(844);
    await page.keyboard.press("Escape");
    await expect(input).toHaveCount(0);
  });
});
