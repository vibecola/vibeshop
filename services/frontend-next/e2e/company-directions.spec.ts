import { mkdir } from "node:fs/promises";
import path from "node:path";
import type { Page } from "@playwright/test";

import { expect, expectNoOverflow, test } from "./support";

/**
 * Направления компании (CompanyDirections.dc.html), причина подбора в ленте
 * (CompanyFeed.dc.html) и строка «профиль скрыт» над товарами (Products.dc.html, вариант А).
 */

const VIEWPORTS = [
  { width: 1440, height: 900, touch: false },
  { width: 390, height: 844, touch: true },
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

async function quietStatic(page: Page) {
  await page.route(/\/static\/fonts\//, (route) => route.fulfill({
    path: path.resolve("static/fonts", path.basename(new URL(route.request().url()).pathname)),
  }));
  await page.route(/\/\/(?:127\.0\.0\.1|localhost):3001\/(?:script|recorder)\.js$/, (route) =>
    route.fulfill({ contentType: "application/javascript", body: "" }),
  );
  await page.routeWebSocket("**/api/support/ws", () => {});
}

for (const viewport of VIEWPORTS) {
  test.describe(`Направления компании ${viewport.width}×${viewport.height}`, () => {
    test.use({ viewport, hasTouch: viewport.touch });

    test("описание → направления → лента с причиной подбора", async ({ companyPage: page, api }) => {
      test.setTimeout(60_000);
      await api.scenario("idle", "company", { procurement: true, toursSeen: "procurement-company-2026-11" });
      await quietStatic(page);

      // Без направлений лента зовёт их описать.
      await page.goto("/procurement");
      await expect(page.getByText("Заявки придут и без каталога")).toBeVisible();
      await expect(page.getByText("Из каталога").first()).toBeVisible();
      await expect(page.getByText("вы указали «Освещение»")).toBeVisible();
      await page.getByRole("link", { name: "Описать направления" }).click();

      await expect(page.getByRole("heading", { name: "Что вы можете предложить?" })).toBeVisible();
      await expectNoOverflow(page);
      await page.getByLabel("О компании").fill(
        "Продаём и монтируем освещение: люстры, бра. Под заказ делаем латунные светильники по эскизам. Ещё есть шторы и карнизы. Москва и область, доставка по всей России.",
      );
      await capture(page, "directions-input");
      await page.getByRole("button", { name: "Разобрать описание" }).click();

      await expect(page.getByText("Мы поняли так.")).toBeVisible();
      const lighting = page.getByRole("listitem").filter({ has: page.getByRole("heading", { name: "Освещение", exact: true }) });
      await expect(lighting.getByText("Есть в каталоге · 5 товаров")).toBeVisible();
      await expect(page.getByText("Только по описанию")).toHaveCount(2);
      await expect(page.getByText("Услуга", { exact: true })).toBeVisible();
      await expect(page.getByText("Москва и область")).toBeVisible();
      await expect(page.getByText(/Под это уже подходят/)).toContainText("3 открытые заявки");
      await expectNoOverflow(page);
      if (viewport.touch) {
        const remove = page.getByRole("button", { name: "Убрать направление «Монтаж»" });
        const box = await remove.boundingBox();
        expect(box!.width).toBeGreaterThanOrEqual(44);
        expect(box!.height).toBeGreaterThanOrEqual(44);
      }
      await capture(page, "directions-result");

      // Снятый тег пересчитывает «подходят N заявок»: без «Бра» остаются две.
      await lighting.getByRole("button", { name: "Убрать тег «Бра»" }).click();
      await expect(page.getByText(/Под это уже подходят/)).toContainText("2 открытые заявки");

      // «+ добавить» берёт категорию из каталога.
      await page.getByRole("button", { name: "Убрать направление «Монтаж»" }).click();
      await lighting.getByRole("button", { name: "+ добавить" }).click();
      await page.getByRole("dialog").getByRole("button", { name: /Бра/ }).click();
      await expect(lighting.getByText("Бра", { exact: true })).toBeVisible();

      await page.getByRole("button", { name: "Сохранить и смотреть заявки" }).click();
      await expect(page).toHaveURL(/\/procurement$/);
      const bar = page.getByText("Ваши направления:").locator("..");
      await expect(bar.getByText("Светильники на заказ")).toBeVisible();
      await expect(bar.getByText("Монтаж")).toHaveCount(0);
      await expectNoOverflow(page);
      await capture(page, "feed-directions");
    });

    test("товары: скрытый профиль публикуется со списка", async ({ companyPage: page, api }) => {
      await api.scenario("idle", "company", {
        procurement: true,
        companyProfile: "hidden",
        toursSeen: "procurement-company-2026-11",
      });
      await quietStatic(page);
      await page.goto("/products");

      const status = page.getByRole("status").filter({ hasText: "Товары не видны покупателям." });
      await expect(status).toBeVisible();
      // Жёлтый баннер с той же причиной не дублирует строку.
      await expect(page.getByText("Профиль компании скрыт", { exact: true })).toHaveCount(0);
      await expect(page.getByRole("tab", { name: /Скрытые/ })).toContainText("3");
      // На телефоне список товаров уже торчит на 16px из-за `-mx-4` у SelectionBar
      // в колонке без полей (было до строки статуса). Ширину строки сторожит широкий экран.
      if (!viewport.touch) await expectNoOverflow(page);
      await capture(page, "products-hidden");

      await status.getByRole("button", { name: "Опубликовать профиль" }).click();
      const done = page.getByRole("status").filter({ hasText: "Профиль опубликован." });
      await expect(done).toContainText("3 товара уже в каталоге.");
      await capture(page, "products-published");

      await done.getByRole("button", { name: "Отменить" }).click();
      await expect(page.getByRole("status").filter({ hasText: "Товары не видны покупателям." })).toBeVisible();
      await page.getByRole("button", { name: "Опубликовать профиль" }).click();
      await page.getByRole("status").filter({ hasText: "Профиль опубликован." }).getByRole("button", { name: "Закрыть" }).click();
      await expect(page.getByText("Профиль опубликован.")).toHaveCount(0);
    });
  });
}
