import { expect, test } from "./support";

/**
 * Журнал действий — `/admin/activity`.
 *
 * Проверяется то, что на typecheck не видно: что подписи приходят с сервера и
 * рисуются, что «было → стало» читается словами, что фильтр правда уезжает в
 * запрос, и что страница листается курсором, а не перезапрашивает первую.
 *
 * Снимков экрана тут нет намеренно (см. `notes/e2e-plan.md`): они ловят любую
 * правку отступа и не ловят ни одной ошибки смысла.
 */

test("лента показывает серверные подписи, «было → стало» и машинного актора", async ({
  adminPage,
}) => {
  await adminPage.goto("/admin/activity");

  const events = adminPage.getByTestId("activity-event");
  await expect(events).toHaveCount(4);

  // Подпись действия — из ответа, своих формулировок у экрана нет.
  const first = events.first();
  await expect(first).toContainText("Снята проверка");
  await expect(first).toContainText("Компания");
  await expect(first).toContainText("Мебельный дом");

  // Булево значение словами: «нет» вместо пустоты на месте false.
  await expect(first).toContainText("да");
  await expect(first).toContainText("нет");

  // Машинный актор подписан меткой сервиса: строки в users у него нет.
  await expect(events.nth(2)).toContainText("catalog-importer");
  await expect(events.nth(2)).toContainText("Импорт завершён");
});

test("поле вне белого списка попадает в «Поля», а не в «было → стало»", async ({
  adminPage,
}) => {
  await adminPage.goto("/admin/activity");

  const product = adminPage.getByTestId("activity-event").nth(1);
  // Цена в белом списке — у неё есть пара значений.
  await expect(product).toContainText("10000");
  await expect(product).toContainText("12000");
  // Название не в нём: оно названо полем, но без значений.
  await expect(product).toContainText("Поля:");
  await expect(product).toContainText("name");
});

test("клик по автору уезжает и в адрес, и в запрос", async ({ adminPage }) => {
  await adminPage.goto("/admin/activity");

  const request = adminPage.waitForRequest(
    (req) => req.url().includes("/api/admin/activity?") && req.url().includes("actor_user_id=1"),
  );
  await adminPage.getByRole("button", { name: "admin@example.test" }).first().click();
  await request;

  await expect(adminPage).toHaveURL(/actor_user_id=1/);
  // Отбор виден на экране по имени (его называет сводка) и снимается одной кнопкой.
  const chip = adminPage.getByRole("button", { name: /Автор: admin@example\.test/ });
  await expect(chip).toBeVisible();
  await chip.click();
  await expect(adminPage).not.toHaveURL(/actor_user_id/);
});

test("«вся история объекта» ставит и тип, и номер", async ({ adminPage }) => {
  await adminPage.goto("/admin/activity");

  await adminPage.getByRole("button", { name: "Вся история объекта" }).nth(1).click();

  // Оба параметра сразу: два вызова подряд затирали бы друг друга, и товар №48123
  // смешался бы со статьёй с тем же номером.
  await expect(adminPage).toHaveURL(/entity_type=product/);
  await expect(adminPage).toHaveURL(/entity_id=48123/);
});

test("«Показать ещё» листает курсором и дописывает страницу", async ({ adminPage }) => {
  await adminPage.goto("/admin/activity");

  const request = adminPage.waitForRequest((req) => req.url().includes("cursor="));
  await adminPage.getByRole("button", { name: /Показать ещё/ }).click();
  await request;

  await expect(adminPage.getByTestId("activity-event")).toHaveCount(5);
  await expect(adminPage.getByText("Удалено безвозвратно")).toBeVisible();
  // Последняя страница курсора не несёт: кнопки больше нет, вместо неё — точка.
  await expect(adminPage.getByRole("button", { name: /Показать ещё/ })).toHaveCount(0);
  await expect(adminPage.getByText("Это все записи по такому отбору.")).toBeVisible();
});

test("вкладка «Авторы» ведёт в ленту с фильтром по себе", async ({ adminPage }) => {
  await adminPage.goto("/admin/activity");

  await adminPage.getByRole("button", { name: "Авторы" }).click();
  const actors = adminPage.getByTestId("activity-actor");
  await expect(actors).toHaveCount(2);
  await expect(actors.first()).toContainText("413 действий");

  await actors.first().click();
  await expect(adminPage).toHaveURL(/actor_user_id=1/);
  await expect(adminPage.getByTestId("activity-event").first()).toBeVisible();
});

test("пустой журнал объясняет пустоту, а не показывает скелет", async ({ adminPage, api }) => {
  await api.scenario("activity-empty", "admin");
  await adminPage.goto("/admin/activity");

  await expect(adminPage.getByText("Событий нет")).toBeVisible();
  await expect(adminPage.getByTestId("activity-event")).toHaveCount(0);
});

test("история компании открывается с карточки и фильтрует по владельцу", async ({
  adminPage,
}) => {
  const request = adminPage.waitForRequest((req) => req.url().includes("company_id=7"));
  await adminPage.goto("/admin/activity?company_id=7");
  await request;

  // Фильтр по владельцу объекта, а не по автору: правки этой компании нужны
  // независимо от того, она их сделала или админ за неё.
  await expect(adminPage.getByRole("button", { name: /Компания: Мебельный дом/ })).toBeVisible();
  await expect(adminPage.getByTestId("activity-event").first()).toBeVisible();

  // Карточка «кого смотрим» называет компанию по имени и ведёт в её профиль.
  const owner = adminPage.getByTestId("activity-owner");
  await expect(owner).toContainText("Мебельный дом");
  await expect(owner.getByRole("link", { name: /Открыть карточку/ })).toHaveAttribute(
    "href",
    "/admin/companies/7",
  );
  await expect(owner).toContainText("5");

  // «Кто менял» сужает отбор до автора, не снимая компанию.
  const side = adminPage.getByRole("complementary", { name: "Сводка по отбору" });
  await side.getByRole("button", { name: /admin@example\.test/ }).click();
  await expect(adminPage).toHaveURL(/company_id=7/);
  await expect(adminPage).toHaveURL(/actor_user_id=1/);
});

test("поиск компании открывает историю компании, а не её действия", async ({ adminPage }) => {
  await adminPage.goto("/admin/activity?actor_user_id=1");

  const search = adminPage.getByRole("combobox", { name: "Чью историю смотреть" });
  await search.fill("мебель");
  const list = adminPage.getByRole("listbox", { name: "Найденные" });
  await expect(list.getByRole("group", { name: "Компании" })).toBeVisible();
  await expect(list.getByRole("group", { name: "Администраторы" })).toBeVisible();
  // Пустая группа не рисуется вовсе.
  await expect(list.getByRole("group", { name: "Специалисты" })).toHaveCount(0);

  // Enter берёт первую строку — компанию. Прежний автор снимается.
  await search.press("Enter");
  await expect(adminPage).toHaveURL(/company_id=7/);
  await expect(adminPage).not.toHaveURL(/actor_user_id/);
  await expect(list).toHaveCount(0);
});

test("поиск администратора ставит отбор по автору", async ({ adminPage }) => {
  await adminPage.goto("/admin/activity");

  await adminPage.getByRole("combobox", { name: "Чью историю смотреть" }).fill("admin");
  await adminPage.getByRole("option", { name: /admin@example\.test/ }).click();

  await expect(adminPage).toHaveURL(/actor_user_id=1/);
  await expect(adminPage).not.toHaveURL(/company_id/);
});

test("период по умолчанию — неделя, и он уезжает в запрос", async ({ adminPage }) => {
  const first = adminPage.waitForRequest(
    (req) => req.url().includes("/api/admin/activity?") && req.url().includes("date_from="),
  );
  await adminPage.goto("/admin/activity");
  await first;
  await expect(adminPage.getByRole("button", { name: "7 дней", pressed: true })).toBeVisible();

  // Свой период: две даты, обе уходят в запрос днём целиком.
  await adminPage.getByRole("button", { name: "Период" }).click();
  await expect(adminPage).toHaveURL(/period=custom/);
  const custom = adminPage.waitForRequest(
    (req) =>
      req.url().includes("/api/admin/activity?") &&
      decodeURIComponent(req.url()).includes("date_from=2026-09-01T00:00:00+03:00"),
  );
  await adminPage.getByLabel("Начало периода").fill("2026-09-01");
  await custom;
  await expect(adminPage.getByRole("button", { name: /Период: с 1 сентября/ })).toBeVisible();
});

test("несколько действий уезжают в запрос одним списком", async ({ adminPage }) => {
  await adminPage.goto("/admin/activity");

  await adminPage.getByRole("button", { name: /Действие/ }).click();
  const sheet = adminPage.getByRole("dialog", { name: "Действия" });
  // Группы и подписи — со сводки сервера.
  await expect(sheet.getByRole("group", { name: "Объект" })).toBeVisible();
  await sheet.getByRole("checkbox", { name: /Создано/ }).check();
  await sheet.getByRole("checkbox", { name: /Изменено/ }).check();

  const request = adminPage.waitForRequest(
    (req) =>
      req.url().includes("/api/admin/activity?") &&
      decodeURIComponent(req.url()).includes("action=created,updated"),
  );
  await sheet.getByRole("button", { name: "Готово" }).click();
  await request;

  await expect(adminPage.getByRole("button", { name: /2 выбрано/ })).toBeVisible();
  await expect(
    adminPage.getByRole("button", { name: /Действие: Создано, Изменено/ }),
  ).toBeVisible();
});

test("лента поделена на дни", async ({ adminPage }) => {
  await adminPage.goto("/admin/activity");

  // Все события фикстуры в один день: один заголовок над четырьмя карточками.
  const days = adminPage.getByRole("heading", { level: 2, name: /сентября/ });
  await expect(days).toHaveCount(1);
  await expect(adminPage.getByTestId("activity-event")).toHaveCount(4);
});
