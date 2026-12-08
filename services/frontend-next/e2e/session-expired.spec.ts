import type { Page } from "@playwright/test";

import { expect, seedRefreshDueIn, test } from "./support";

/**
 * Исчерпанная сессия обязана дойти до человека словами.
 *
 * `apiFetch` на неё не уводит и уводить не должен: человек в этот момент может
 * стоять в форме с набранным текстом, и переход стёр бы его, не спросив.
 * Вместо этого `auth-client` рассылает факт подписчикам (`subscribeSession`), а
 * окно в каркасе кабинета предлагает войти заново, помня адрес.
 *
 * Общая заглушка «Проверьте соединение» на этом месте была прямым враньём — от
 * неё и уходили. Регрессия сюда возвращается тихо: окно выглядит как окно,
 * и разница видна только по словам.
 *
 * Про снятие обеих кук на 401 здесь не проверяется ничего, и это намеренно: это
 * правило api-server (миграция 162), кука HttpOnly, и подделав его в заглушке
 * мы сторожили бы собственную выдумку о сервере. Наша половина договора — что
 * 401 поднимает окно и НЕ уводит со страницы.
 */

const DUE_MS = 1_500;

function notice(page: Page) {
  return page.getByRole("dialog", { name: "Сессия закончилась" });
}

test("окно поднимается вместо увода на вход", async ({ page, api, companyPage }) => {
  void companyPage;
  await api.scenario("session-expired");
  await seedRefreshDueIn(page, DUE_MS);

  await page.goto("/catalog-import");

  await expect(notice(page)).toBeVisible({ timeout: 15_000 });
  expect(page.url(), "человека увели со страницы, не спросив").toContain("/catalog-import");
});

test("набранный текст остаётся на месте", async ({ page, api, companyPage }) => {
  void companyPage;
  await api.scenario("session-expired");
  await seedRefreshDueIn(page, DUE_MS);

  await page.goto("/catalog-import/mapping");

  const search = page.getByPlaceholder("Найти папку поставщика");
  await search.fill("Обеденные");

  await expect(notice(page)).toBeVisible({ timeout: 15_000 });
  // Ровно тот случай, ради которого редирект и запрещён: в поле набрано, и
  // переход стёр бы набранное без спроса.
  await expect(search).toHaveValue("Обеденные");
});

test("окно помнит, откуда человека выбило", async ({ page, api, companyPage }) => {
  void companyPage;
  await api.scenario("session-expired");
  await seedRefreshDueIn(page, DUE_MS);

  await page.goto("/catalog-import/mapping");

  const enter = notice(page).getByRole("link", { name: "Войти", exact: true });
  await expect(enter).toBeVisible({ timeout: 15_000 });
  // Без возврата вход выглядит как «ничего не произошло»: залогинился и
  // оказался не там, куда шёл.
  await expect(enter).toHaveAttribute(
    "href",
    `/login?next=${encodeURIComponent("/catalog-import/mapping")}`,
  );
});

test("«Войти» доводит до формы, а не возвращает в кабинет", async ({
  page,
  api,
  companyPage,
}) => {
  void companyPage;
  // Полумёртвая сессия: продлевать нечем, а `/api/users/me` всё ещё отвечает
  // 200 — access жив до конца своего часа. Страница входа уводит обратно
  // любого, кому он ответил так, и человек возвращался ровно в тот кабинет, из
  // которого попросился наружу: окно пропадало вместе с перезагрузкой, а
  // дальше он ходил по кабинету, собирая «Не авторизован» на каждой кнопке.
  await api.scenario("session-expired");
  await seedRefreshDueIn(page, DUE_MS);

  await page.goto("/catalog-import");
  const enter = notice(page).getByRole("link", { name: "Войти", exact: true });
  await expect(enter).toBeVisible({ timeout: 15_000 });

  await enter.click();

  await page.waitForURL(/\/login/, { timeout: 15_000 });
  await expect(page.getByPlaceholder("Логин или email")).toBeVisible({ timeout: 15_000 });
  expect(page.url(), "круг: со страницы входа вернуло в тот же кабинет").toContain("/login");
});

test("окно не закрыть: под ним каждая кнопка отвечала бы отказом", async ({
  page,
  api,
  companyPage,
}) => {
  void companyPage;
  await api.scenario("session-expired");
  await seedRefreshDueIn(page, DUE_MS);

  await page.goto("/catalog-import");
  await expect(notice(page)).toBeVisible({ timeout: 15_000 });

  await page.keyboard.press("Escape");
  await expect(notice(page).getByRole("button", { name: "Закрыть" })).toHaveCount(0);
  await expect(notice(page)).toBeVisible();
});

test("на исчерпанной сессии запросы прекращаются, а не долбят сервер", async ({
  page,
  api,
  companyPage,
}) => {
  void companyPage;
  await api.scenario("session-expired");
  await seedRefreshDueIn(page, DUE_MS);

  await page.goto("/catalog-import");
  await expect(notice(page)).toBeVisible({ timeout: 15_000 });

  // Окно уже открыто, ответ известен заранее: сервер снял обе куки,
  // предъявлять больше нечего. Расписание на `expired` следующего срока не
  // ставит, и окно тишины в минуту не даёт резервным опросам звать обновление
  // заново каждые тридцать секунд.
  const after = (await api.calls())["POST /api/auth/refresh"] ?? 0;
  await page.waitForTimeout(5_000);
  expect((await api.calls())["POST /api/auth/refresh"] ?? 0).toBe(after);
});
