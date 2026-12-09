import { mkdir } from "node:fs/promises";
import path from "node:path";
import type { Page } from "@playwright/test";

import { expect, expectNoOverflow, test } from "./support";

/**
 * Предельный набор направлений: двадцать штук по двадцать тегов, длинные названия и
 * теги (пределы `MAX_DIRECTIONS` и `MAX_TAGS_PER_DIRECTION` api-server). Экран и лента
 * обязаны остаться читаемыми: лишнее сворачивается под «ещё N», длинное обрезается.
 */

async function shot(page: Page, name: string) {
  const folder = process.env.PROCUREMENT_SCREENSHOTS;
  if (!folder) return;
  await mkdir(folder, { recursive: true });
  await page.screenshot({ path: path.join(folder, `${page.viewportSize()!.width}-many-${name}.png`) });
}
const long = (i: number) => `Изготовление мебели по индивидуальным эскизам заказчика из массива дуба №${i}`.slice(0, 80);
const tags = (i: number) => Array.from({ length: 20 }, (_, t) => ({
  category_id: i * 100 + t + 1,
  label: t % 3 ? `Тег ${t}` : `Очень длинное название тега про шкафы-купе и гардеробные ${t}`.slice(0, 60),
  category_name: "Мебель",
}));
const DIRS = Array.from({ length: 20 }, (_, i) => ({
  title: i % 2 ? long(i) : `Освещение ${i}`,
  kind: i % 3 === 0 ? "service" : "product",
  quote: "очень длинная цитата из текста компании, которая занимает несколько строк на телефоне и проверяет перенос",
  tags: tags(i),
  catalog_products: i % 4 === 0 ? 12 : 0,
}));

async function mock(page: Page) {
  await page.routeWebSocket("**/api/support/ws", () => {});
  await page.route("**/api/procurement/company/directions/preview", (r) =>
    r.fulfill({ json: { directions: DIRS, reach: { will_see: 140, sees_now: 3 } } }));
  await page.route("**/api/procurement/company/directions", (r) =>
    r.fulfill({ json: { about_text: "Текст", service_area: "Москва, Московская область, Тверская, Калужская, Тульская и Рязанская области", delivery_area: "Вся Россия", directions: DIRS, updated_at: null } }));
}

for (const viewport of [{ width: 1440, height: 900 }, { width: 390, height: 844 }, { width: 360, height: 740 }]) {
  test(`двадцать направлений, ${viewport.width}px`, async ({ companyPage: page, api }) => {
    await page.setViewportSize(viewport);
    await api.scenario("idle", "company", { procurement: true, toursSeen: "procurement-company-2026-11" });
    await mock(page);
    await page.goto("/procurement/directions");
    await expect(page.getByText("Мы поняли так.")).toBeVisible();
    await expect(page.getByText(/Под это уже подходят/)).toBeVisible();
    await expectNoOverflow(page);
    await shot(page, "directions-top");
    const first = page.getByRole("listitem").filter({ has: page.getByRole("heading", { name: "Освещение 0", exact: true }) });
    await expect(first.getByRole("button", { name: /^Убрать тег/ })).toHaveCount(8);
    await first.getByRole("button", { name: "ещё 12" }).click();
    await expect(first.getByRole("button", { name: /^Убрать тег/ })).toHaveCount(20);
    await expect(first.getByRole("button", { name: "+ добавить" })).toHaveCount(0);
    await first.getByRole("button", { name: "Свернуть" }).click();
    await expectNoOverflow(page);
    await page.getByRole("button", { name: "Сохранить и смотреть заявки" }).scrollIntoViewIfNeeded();
    await shot(page, "directions-bottom");
    await page.goto("/procurement");
    await expect(page.getByText("Ваши направления:")).toBeVisible();
    await expect(page.getByRole("button", { name: "ещё 15" })).toBeVisible();
    await expectNoOverflow(page);
    await shot(page, "feed");
    await page.getByRole("button", { name: "ещё 15" }).click();
    await expectNoOverflow(page);
    await shot(page, "feed-open");
  });
}
