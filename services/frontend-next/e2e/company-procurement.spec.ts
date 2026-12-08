import { mkdir } from "node:fs/promises";
import path from "node:path";
import type { Locator, Page } from "@playwright/test";

import { expect, test } from "./support";

const FIXTURE = `http://127.0.0.1:${process.env.FIXTURE_PORT ?? "8477"}`;
const API = "/api/procurement/company/requests";
const REQUEST = "Люстра на четыре лампы из матовой латуни для обеденной зоны";
const OTHER_REQUEST = "Два настенных светильника с молочным стеклом для спальни";
const CATALOG_PRODUCT = "Подвесная люстра Lume Brass";
const CUSTOM_PRODUCT = "Люстра из латуни на заказ";
const PHONE = "+7 900 815-48-39";
const PRIVATE_FIELDS = /"(project_id|project_title|client_note|source_text|requests|positions|designer_phone)\\?"/;
const VIEWPORTS = [
  { width: 1440, height: 900, touch: false },
  { width: 1280, height: 720, touch: false },
  { width: 1024, height: 768, touch: false },
  { width: 768, height: 1024, touch: true },
  { width: 390, height: 844, touch: true },
  { width: 360, height: 740, touch: true },
];

async function capture(page: Page, name: string) {
  const folder = process.env.PROCUREMENT_SCREENSHOTS;
  if (!folder) return;
  const { width, height } = page.viewportSize()!;
  await mkdir(folder, { recursive: true });
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({
    path: path.join(folder, `${width}x${height}-company-${name}.png`),
    animations: "disabled",
    style: "nextjs-portal { display: none }",
  });
}

async function expectHitTarget(locator: Locator, touch: boolean) {
  if (!touch) return;
  const box = await locator.boundingBox();
  expect(box?.width).toBeGreaterThanOrEqual(44);
  expect(box?.height).toBeGreaterThanOrEqual(44);
}

async function expectNoOverflow(page: Page) {
  expect(await page.evaluate(() => {
    const main = document.querySelector("main");
    const root = document.documentElement;
    return Math.max(root.scrollWidth - root.clientWidth, main ? main.scrollWidth - main.clientWidth : 0);
  })).toBe(0);
}

async function expectPrivate(page: Page, showPhone = false) {
  const html = await page.content();
  expect(PRIVATE_FIELDS.test(html)).toBe(false);
  await expect(page.getByText(OTHER_REQUEST, { exact: true })).toBeHidden();
  expect(html.includes("Красный торшер из соседней заявки")).toBe(false);
  if (!showPhone) {
    expect(html.includes(PHONE)).toBe(false);
    await expect(page.locator("a[href='tel:+79008154839']")).toHaveCount(0);
  }
  await expect(page.getByRole("button", { name: "Написать", exact: true })).toHaveCount(0);
}

async function detailFromApi(page: Page, id: number, showPhone: boolean) {
  const response = await page.request.get(`${FIXTURE}${API}/${id}`);
  expect(response.ok()).toBeTruthy();
  const payload = await response.text();
  expect(payload).not.toMatch(PRIVATE_FIELDS);
  const detail = JSON.parse(payload);
  expect(detail.id).toBe(id);
  if (id === 12) expect(payload).not.toContain(OTHER_REQUEST);
  expect(detail.contact.phone).toBe(showPhone ? PHONE : null);
}

for (const viewport of VIEWPORTS) {
  test.describe(`Кабинет компании ${viewport.width}×${viewport.height}`, () => {
    test.use({ viewport, hasTouch: viewport.touch });

    test("Компания видит отдельную заявку и управляет предложением", async ({ companyPage: page, api }) => {
      test.setTimeout(90_000);
      await api.scenario("idle", "company", {
        procurement: true,
        toursSeen: "procurement-company-2026-11",
      });
      // Статику на боевом сайте отдаёт nginx. В локальном e2e скармливаем те же файлы.
      await page.route(/\/static\/fonts\//, (route) => route.fulfill({
        path: path.resolve("static/fonts", path.basename(new URL(route.request().url()).pathname)),
      }));
      await page.route("**/favicon.ico", (route) => route.fulfill({
        path: path.resolve("static/favicon.ico"),
      }));
      await page.route(/\/\/(?:127\.0\.0\.1|localhost):3001\/(?:script|recorder)\.js$/, (route) =>
        route.fulfill({ contentType: "application/javascript", body: "" }),
      );
      const failures: string[] = [];
      page.on("pageerror", (error) => failures.push(error.message));
      page.on("console", (event) => {
        if (event.type() === "error") failures.push(event.text());
      });
      page.on("requestfailed", (request) => {
        if (request.failure()?.errorText !== "net::ERR_ABORTED") failures.push(request.url());
      });
      page.on("response", (response) => {
        if (!response.ok() && response.status() >= 400) {
          failures.push(`${response.status()} ${response.url()}`);
        }
      });
      let signal: ((id: number) => void) | undefined;
      await page.routeWebSocket("**/api/support/ws", (socket) => {
        signal = (id) => socket.send(JSON.stringify({
          event: "procurement.request.changed",
          data: { request_id: id },
        }));
      });

      const feedResponse = page.waitForResponse((response) => new URL(response.url()).pathname === API);
      await page.goto("/procurement");
      await expect(page.getByRole("heading", { name: /Нужно ваше внимание/ })).toBeVisible();
      const firstCard = page.getByRole("link", { name: new RegExp(REQUEST) });
      await expect(firstCard).toBeVisible();
      await expect(page.getByRole("link", { name: new RegExp(OTHER_REQUEST) })).toBeVisible();
      const feed = await (await feedResponse).text();
      expect(feed).not.toMatch(PRIVATE_FIELDS);
      expect(feed).not.toContain(PHONE);
      await expectNoOverflow(page);
      await expectHitTarget(firstCard, viewport.touch);
      await capture(page, "feed");
      await firstCard.focus();
      await expect(firstCard).toBeFocused();
      expect(await firstCard.evaluate((card) => getComputedStyle(card).outlineStyle)).toBe("solid");

      await page.getByRole("tab", { name: /Закрытые/ }).click();
      await expect(page.getByText("Закрытых заявок нет", { exact: true })).toBeVisible();
      await capture(page, "empty-tab");
      await page.getByRole("button", { name: "Посмотреть новые заявки" }).click();
      await firstCard.click();
      await expect(page.getByRole("heading", { name: REQUEST })).toBeVisible();
      await expectPrivate(page);
      await detailFromApi(page, 12, false);
      const unavailable = await page.request.get(`${FIXTURE}${API}/99`);
      expect(unavailable.status()).toBe(404);
      expect(await unavailable.json()).toEqual({ detail: "Заявка не найдена" });
      await expectNoOverflow(page);
      await expect(page.getByRole("tab", { name: /Задача/ })).toHaveAttribute("aria-selected", "true");
      await capture(page, "request");
      const addCatalog = page.getByRole("button", { name: "Из каталога", exact: true });
      const addCustom = page.getByRole("button", { name: "Свой товар", exact: true });
      await expectHitTarget(addCatalog, viewport.touch);
      await expectHitTarget(addCustom, viewport.touch);

      await addCatalog.click();
      const picker = page.getByRole("dialog", { name: "Товары из каталога" });
      await expectHitTarget(picker.getByRole("button", { name: "Закрыть" }), viewport.touch);
      await picker.getByText(CATALOG_PRODUCT, { exact: true }).click();
      await picker.getByRole("button", { name: "Готово" }).click();
      await addCustom.click();
      const customDialog = page.getByRole("dialog", { name: "Добавить товар не из каталога" });
      await customDialog.getByLabel("Название", { exact: true }).fill(CUSTOM_PRODUCT);
      await customDialog.getByLabel("Цена за единицу, ₽").fill("52000");
      await customDialog.getByRole("button", { name: "Готово" }).click();
      await addCatalog.scrollIntoViewIfNeeded();
      await capture(page, "offer-items");
      await page.getByLabel("Условия", { exact: true }).fill("Доставка по Казани включена");
      const manager = page.getByPlaceholder("Имя сотрудника");
      await expect(manager).toHaveValue("Ольга Котова");
      const send = page.getByRole("button", { name: "Отправить предложение" });
      await expectHitTarget(send, viewport.touch);
      if (viewport.width < 768) {
        // Полоса с кнопкой прилипает к низу `<main>`, то есть прямо над нижней панелью, а не
        // висит в воздухе: `<main>` уже укорочен на панель, второй отступ был лишним.
        const gap = await send.evaluate((button) => {
          const bar = button.closest(".sticky")!.getBoundingClientRect();
          const main = document.querySelector("main")!;
          const pad = parseFloat(getComputedStyle(main).paddingBottom);
          return main.getBoundingClientRect().bottom - pad - bar.bottom;
        });
        expect(Math.abs(gap)).toBeLessThan(2);
      }
      await capture(page, "offer-form");
      const sentResponse = page.waitForResponse((response) =>
        response.request().method() === "PUT" && new URL(response.url()).pathname === `${API}/12/offer`
      );
      await send.click();
      const sent = await sentResponse;
      expect(sent.ok()).toBeTruthy();
      expect(sent.request().postDataJSON()).toMatchObject({
        items: [{ product_id: 81 }, { name: CUSTOM_PRODUCT, price_kopecks: 5_200_000 }],
        terms: "Доставка по Казани включена",
        manager_name: "Ольга Котова",
      });
      await expect(page.getByRole("heading", { name: "Ваше предложение" })).toBeVisible();
      await expect(page.getByText("Предложение отправлено", { exact: true })).toBeVisible();
      await expectPrivate(page);
      await capture(page, "submitted");

      await page.goto("/procurement?tab=mine");
      await expect(page.getByRole("heading", { name: /Нужно ваше внимание\s*0/ })).toBeVisible();
      await expect(page.getByRole("status").filter({ hasText: "Сейчас ничего не требует внимания" })).toBeVisible();
      await expect(page.getByRole("heading", { name: /Ждём ответа дизайнеров/ })).toBeVisible();
      await expectNoOverflow(page);
      await capture(page, "caught-up");
      await page.getByRole("link", { name: new RegExp(REQUEST) }).click();

      await expect(page.getByRole("tab", { name: /Задача/ })).toHaveAttribute("aria-selected", "true");
      await page.getByRole("tab", { name: /Обсуждение/ }).click();
      await expect(page.getByRole("tab", { name: /Обсуждение/ })).toHaveAttribute("aria-selected", "true");
      await expect(page.getByText(/Подскажите, есть ли в наличии в матовой латуни/)).toBeVisible();
      const companyChatInput = page.getByRole("textbox", { name: "Сообщение дизайнеру" });
      await companyChatInput.fill("Латунь в наличии, можем отправить образцы");
      await page.getByRole("button", { name: "Отправить сообщение" }).click();
      await expect(page.getByText("Латунь в наличии, можем отправить образцы")).toBeVisible();
      await capture(page, "company-chat");
      await page.getByRole("link", { name: "Изменить предложение" }).click();
      await page.getByLabel("Условия", { exact: true }).fill("Доставка и монтаж включены");
      const ownPrice = page.getByRole("textbox", { name: "Цена, ₽", exact: true });
      await ownPrice.fill("");
      await page.getByRole("button", { name: "Сохранить изменения" }).click();
      await expect(page.getByText("Укажите цену больше нуля", { exact: true })).toBeVisible();
      await expect(page.getByRole("button", { name: "Сохранить изменения" })).toBeDisabled();
      await capture(page, "edit-errors");
      await ownPrice.fill("52000");
      await page.getByRole("button", { name: "Дата доставки", exact: true }).click();
      await page.getByRole("button", { name: "Сегодня", exact: true }).click();
      await expectNoOverflow(page);
      await capture(page, "edit");
      await page.getByRole("button", { name: "Сохранить изменения" }).click();
      await expect(page.getByText("Доставка и монтаж включены", { exact: true })).toBeVisible();

      const setChoice = async (selected: boolean) => {
        await expect.poll(() => Boolean(signal)).toBe(true);
        const res = await page.request.post(`${FIXTURE}/__procurement/company/choice`, {
          data: { requestId: 12, selected },
        });
        expect(res.ok()).toBeTruthy();
        signal?.(12);
      };
      await setChoice(true);
      await expect(page.getByText("Дизайнер выбрал вас", { exact: true })).toBeVisible();
      const call = page.getByRole("link", { name: /Позвонить дизайнеру/ });
      await expect(call).toHaveAttribute("href", "tel:+79008154839");
      await expectHitTarget(call, viewport.touch);
      await expectPrivate(page, true);
      await detailFromApi(page, 12, true);
      await detailFromApi(page, 13, false);
      await expectNoOverflow(page);
      await page.reload();
      await expect(call).toHaveAttribute("href", "tel:+79008154839");
      await page.getByText("Дизайнер выбрал вас", { exact: true }).scrollIntoViewIfNeeded();
      await call.scrollIntoViewIfNeeded();
      await capture(page, "selected");
      await setChoice(false);
      await expect(call).toHaveCount(0);
      await expectPrivate(page);
      await detailFromApi(page, 12, false);
      await page.getByRole("button", { name: "Отозвать", exact: true }).click();
      const confirm = page.getByRole("dialog", { name: "Отозвать предложение?" });
      await confirm.getByRole("button", { name: "Отозвать", exact: true }).click();
      await expect(page.getByRole("button", { name: "Отправить предложение" })).toBeVisible();
      await expectPrivate(page);
      await expectNoOverflow(page);
      expect(failures).toEqual([]);
    });
  });
}
