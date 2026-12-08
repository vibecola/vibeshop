import { announceLogin, expect, openTab, signOut, test } from "./support";

/**
 * Выход и вход в одной вкладке — факт для всех остальных.
 *
 * Куки у вкладок общие, а сервер соседям ничего не скажет. Разбор случая: админ
 * вышел, вошёл компанией, вышел и ею, а открытая вкладка админки через два
 * часа сказала «сессия закончилась» — неправду, человек вышел сам.
 *
 * Самое дорогое здесь — вход в ДРУГОЙ аккаунт. Куки после него принадлежат
 * тому аккаунту, и кнопка, которая по старой привычке сперва закрывает сессию,
 * разлогинила бы новый вход из вкладки, где его никто не трогал.
 */

/** `companyUser` из `e2e/fixtures/data/identity.mjs`: личность прогона. */
const OWN_USER_ID = 42;
const LOGOUT = "POST /api/auth/logout";

test("выход в одной вкладке открывает окно в другой", async ({ page, api, companyPage }) => {
  void companyPage;
  const other = await openTab(page);
  await other.goto("/catalog-import");
  await page.goto("/catalog-import");

  await signOut(page);

  const notice = other.getByRole("dialog", { name: "Вы вышли из аккаунта" });
  await expect(notice).toBeVisible({ timeout: 15_000 });
  expect(other.url(), "вкладку увели со страницы, не спросив").toContain("/catalog-import");

  // Закрывать уже нечего: вышли в той вкладке. Второй выход был бы лишним
  // 401, а CrowdSec считает именно их.
  const before = (await api.calls())[LOGOUT] ?? 0;
  await notice.getByRole("link", { name: "Войти", exact: true }).click();
  await other.waitForURL(/\/login/, { timeout: 15_000 });
  expect((await api.calls())[LOGOUT] ?? 0).toBe(before);
});

test("вход в другой аккаунт просит обновить страницу и не выходит из него", async ({
  page,
  api,
  companyPage,
}) => {
  void companyPage;
  const other = await openTab(page);
  await other.goto("/catalog-import");
  await page.goto("/catalog-import");

  await announceLogin(page, OWN_USER_ID + 1000);

  const notice = other.getByRole("dialog", { name: "Вы вошли в другой аккаунт" });
  await expect(notice).toBeVisible({ timeout: 15_000 });
  await expect(notice.getByRole("button", { name: "Обновить страницу" })).toBeVisible();
  await expect(
    notice.getByRole("link", { name: /Войти/ }),
    "«Войти» здесь сперва закрыло бы сессию, то есть тот, новый вход",
  ).toHaveCount(0);
  expect((await api.calls())[LOGOUT] ?? 0).toBe(0);
});

test("вход под тем же человеком закрывает окно, набранное остаётся", async ({
  page,
  companyPage,
}) => {
  void companyPage;
  const other = await openTab(page);
  await other.goto("/catalog-import/mapping");
  const search = other.getByPlaceholder("Найти папку поставщика");
  await search.fill("Обеденные");

  await page.goto("/catalog-import");
  await signOut(page);

  const notice = other.getByRole("dialog", { name: "Вы вышли из аккаунта" });
  await expect(notice).toBeVisible({ timeout: 15_000 });

  // Ровно то, ради чего в окне есть «Войти в новой вкладке»: человек входит
  // там, а здесь его ждёт недописанное.
  await page.waitForURL((url) => !url.pathname.startsWith("/catalog-import"));
  await announceLogin(page, OWN_USER_ID);

  await expect(notice).toHaveCount(0, { timeout: 15_000 });
  await expect(search).toHaveValue("Обеденные");
});
