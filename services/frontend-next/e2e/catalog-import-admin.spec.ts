import type { Page } from "@playwright/test";

import { expect, test } from "./support";

const TILES = ["tile-on-shelf", "tile-updated", "tile-missed"] as const;

async function tiles(page: Page, url: string): Promise<string[]> {
  await page.goto(url);
  const values: string[] = [];
  for (const id of TILES) values.push(await page.getByTestId(id).innerText());
  return values;
}

/**
 * Требование NEC-544 одной проверкой: про один импорт оба экрана говорят одно.
 *
 * До задачи админ видел список задач без единого источника и на вопрос «почему
 * у них товары не обновляются» отвечал по переписке, а не по экрану.
 *
 * Оговорка про «На витрине»: число приходит из Typesense, которого в прогоне
 * нет, и обе стороны честно показывают прочерк. Сравнение держится на двух
 * других плитках, и это лучше, чем поднимать поиск ради одной цифры.
 */
test("админка и кабинет на одних данных показывают одно и то же", async ({
  companyPage,
  adminPage,
  api,
}) => {
  await api.scenario("sync-with-errors", "company");
  const cabinet = await tiles(companyPage, "/catalog-import");

  // Иначе сравнение прошло бы и на трёх прочерках, ничего не сторожа.
  expect(cabinet).toContain("15");

  await api.scenario("sync-with-errors", "admin");
  const admin = await tiles(adminPage, "/admin/companies/7/catalog-import");

  expect(admin).toEqual(cabinet);
});
