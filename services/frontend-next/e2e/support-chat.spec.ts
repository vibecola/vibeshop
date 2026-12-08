/**
 * Переписка с поддержкой на общем мессенджере (`components/chat`, адаптер
 * `components/support/SupportChat`): та же скрепка, то же меню удержанием и та же стойкость к
 * клавиатуре, что у обсуждения заявок, плюс своё — «Удалить» в меню и нет ответов с цитатой
 * (сервер поддержки их не хранит). Касания — настоящие (`Input.dispatchTouchEvent`).
 */
import { expect, test } from "./support";

const scenario = { toursSeen: "" };

test.describe("phone", () => {
  test.use({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 844 } });

  test("support ticket uses the shared messenger", async ({ expertPage: page, api }) => {
    await api.scenario("specialist", "specialist", scenario);
    await page.routeWebSocket("**/api/support/ws", () => {});
    await page.goto("/expert/support?ticket=7");
    const input = page.getByRole("textbox", { name: "Сообщение в поддержку" });
    await expect(input).toBeVisible();
    await expect(input).toHaveAttribute("placeholder", "Сообщение");
    await expect(page.locator("section").getByText("Пришлите, пожалуйста, скриншот ошибки")).toBeVisible();

    // Та же скрепка, что у заявок; у поддержки — только фото.
    const clip = page.getByRole("button", { name: "Приложить фото" });
    await expect(clip).toBeVisible();
    const png = Buffer.from(
      "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=",
      "base64",
    );
    await clip.locator('xpath=following-sibling::input[@type="file"]').setInputFiles({ name: "ошибка.png", mimeType: "image/png", buffer: png });
    await expect(page.getByRole("list", { name: "Вложения" }).getByRole("img")).toHaveCount(1);
    await input.fill("Вот ещё один скриншот");
    await page.getByRole("button", { name: "Отправить сообщение" }).click();
    // Лента — внутри обращения: та же строка есть и превью в списке обращений.
    const thread = page.locator("section");
    await expect(thread.getByText("Вот ещё один скриншот")).toBeVisible();
    await expect(page.getByRole("list", { name: "Вложения" })).toHaveCount(0);

    // Удержание своего сообщения — меню мессенджера: изменить и удалить, ответа нет.
    const mine = thread.getByText("Вот ещё один скриншот");
    const box = (await mine.boundingBox())!;
    const cdp = await page.context().newCDPSession(page);
    await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x: box.x + 20, y: box.y + 5 }] });
    await page.waitForTimeout(600);
    await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    const menu = page.getByRole("menu", { name: "Действия с сообщением" });
    await expect(menu.getByRole("menuitem", { name: "Изменить" })).toBeVisible();
    await expect(menu.getByRole("menuitem", { name: "Удалить" })).toBeVisible();
    await expect(menu.getByRole("menuitem", { name: "Ответить" })).toHaveCount(0);
    await page.waitForTimeout(400);
    await menu.getByRole("menuitem", { name: "Удалить" }).click();
    await page.getByRole("button", { name: "Удалить" }).last().click();
    await expect(page.getByText("Сообщение удалено")).toBeVisible();

    // Клавиатура: слой обращения встаёт на видимую область, поле над клавиатурой.
    await page.evaluate(() => {
      const vv = window.visualViewport!;
      const height = window.innerHeight - 336;
      Object.defineProperty(vv, "height", { configurable: true, get: () => height });
      vv.dispatchEvent(new Event("resize"));
    });
    await page.waitForTimeout(300);
    const field = (await input.boundingBox())!;
    expect(field.y + field.height).toBeLessThanOrEqual(844 - 336);
    await page.screenshot({ path: "test-results/support-chat-keyboard.png" });
  });
});
