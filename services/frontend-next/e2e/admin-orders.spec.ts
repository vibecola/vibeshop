import { expect, test } from "./support";

/**
 * Заказы площадки — `/admin/orders`.
 *
 * Проверяется то, чего не видно ни на typecheck, ни в герметичных тестах:
 * что компания правда стоит в строке, что отбор доезжает до сервера тем же
 * набором параметров, которым он записан в адресе, что `null` в сводке
 * остаётся словами, а не превращается в ноль, и что отказ сводки не уносит с
 * собой ленту.
 *
 * Отбор заглушка не применяет: это была бы вторая реализация SQL. Что условие
 * уехало на сервер, читается из самого запроса браузера.
 *
 * Снимков экрана тут нет намеренно (`notes/e2e-plan.md`): они ловят любую
 * правку отступа и не ловят ни одной ошибки смысла.
 */

test("лента показывает компанию, сумму и просроченный перезвон", async ({ adminPage }) => {
  await adminPage.goto("/admin/orders");

  const rows = adminPage.getByTestId("admin-order-row");
  await expect(rows).toHaveCount(3);

  // Компания в строке — то, ради чего раздел и существует.
  await expect(rows.first()).toContainText("ПлиткаСтрой");
  await expect(rows.first()).toContainText("Иван Петров");
  await expect(rows.first()).toContainText("15 000 ₽");
  await expect(rows.first()).toContainText("Новый");

  // Перезвон в прошлом назван просроченным, а не просто датой.
  await expect(rows.nth(1)).toContainText("СанТехМир");
  await expect(rows.nth(1)).toContainText("просрочен");

  // Безымянный заказ не оставляет пустое место: пустота читалась бы как сбой.
  await expect(rows.nth(2)).toContainText("Без имени");
});

test("нагрузочные заказы скрыты, пока их не попросят, и подписаны, когда показаны", async ({
  adminPage,
}) => {
  await adminPage.goto("/admin/orders");
  await expect(adminPage.getByTestId("admin-order-row")).toHaveCount(3);

  const request = adminPage.waitForRequest(
    (req) => req.url().includes("/api/admin/orders?") && req.url().includes("include_test=true"),
  );
  await adminPage.getByLabel("Показывать нагрузочные (k6)").check();
  await request;

  const rows = adminPage.getByTestId("admin-order-row");
  await expect(rows).toHaveCount(4);
  await expect(rows.nth(3)).toContainText("нагрузочный");
  await expect(adminPage).toHaveURL(/test=1/);
});

test("плитка «Перезвон просрочен» ставит отбор, а не просто показывает число", async ({
  adminPage,
}) => {
  await adminPage.goto("/admin/orders");

  const request = adminPage.waitForRequest(
    (req) => req.url().includes("/api/admin/orders?") && req.url().includes("overdue_callback=true"),
  );
  await adminPage.getByRole("button", { name: /Перезвон просрочен/ }).click();
  await request;

  await expect(adminPage).toHaveURL(/overdue=1/);
});

test("плитка «Висят больше суток» ставит тот же отбор, что считает", async ({ adminPage }) => {
  await adminPage.goto("/admin/orders");

  const request = adminPage.waitForRequest(
    (req) =>
      req.url().includes("/api/admin/orders?") &&
      req.url().includes("stuck=true") &&
      req.url().includes("sort=oldest") &&
      !req.url().includes("status="),
  );
  await adminPage.getByRole("button", { name: /Висят больше суток/ }).click();
  await request;

  await expect(adminPage).toHaveURL(/stuck=1/);
  await expect(adminPage.getByLabel("Только висящие больше суток")).toBeChecked();
});

test("статус из чипа уезжает и в адрес, и в запрос", async ({ adminPage }) => {
  await adminPage.goto("/admin/orders");

  const request = adminPage.waitForRequest(
    (req) => req.url().includes("/api/admin/orders?") && req.url().includes("status=cancelled"),
  );
  await adminPage.getByRole("button", { name: /^Отменён/ }).click();
  await request;

  await expect(adminPage).toHaveURL(/status=cancelled/);
});

test("стадия выбирается своим списком и уезжает в адрес и в запрос", async ({ adminPage }) => {
  await adminPage.goto("/admin/orders");
  await expect(adminPage.getByTestId("admin-order-row")).toHaveCount(3);

  const stage = adminPage.getByRole("button", { name: /^Стадия/ });
  await expect(stage).toHaveText(/все/);

  const request = adminPage.waitForRequest(
    (req) => req.url().includes("/api/admin/orders?") && req.url().includes("active=true"),
  );
  await stage.click();
  await adminPage.getByRole("listbox", { name: "Стадия" }).getByRole("option", { name: "в работе" }).click();
  await request;

  await expect(adminPage).toHaveURL(/active=1/);
  await expect(stage).toHaveText(/в работе/);
  await expect(adminPage.getByRole("listbox", { name: "Стадия" })).toBeHidden();
});

test("порядок меняется с клавиатуры, как у системного списка", async ({ adminPage }) => {
  await adminPage.goto("/admin/orders");
  await expect(adminPage.getByTestId("admin-order-row")).toHaveCount(3);

  const sort = adminPage.getByRole("button", { name: /^Сначала/ });
  const request = adminPage.waitForRequest(
    (req) => req.url().includes("/api/admin/orders?") && req.url().includes("sort=created"),
  );
  await sort.focus();
  await adminPage.keyboard.press("ArrowDown");
  await expect(adminPage.getByRole("listbox", { name: "Сначала" })).toBeVisible();
  await adminPage.keyboard.press("ArrowDown");
  await adminPage.keyboard.press("Enter");
  await request;

  await expect(adminPage).toHaveURL(/sort=created/);
  // Фокус вернулся на кнопку: следующий Tab идёт дальше по строке, а не с начала.
  await expect(sort).toBeFocused();
});

test("нажатие по компании в строке фильтрует ленту по ней", async ({ adminPage }) => {
  await adminPage.goto("/admin/orders");

  const request = adminPage.waitForRequest(
    (req) => req.url().includes("/api/admin/orders?") && req.url().includes("company_id=12"),
  );
  await adminPage.getByRole("button", { name: "СанТехМир", exact: true }).first().click();
  await request;

  await expect(adminPage).toHaveURL(/company=12/);
});

test("правка отбора возвращает на первую страницу", async ({ adminPage }) => {
  await adminPage.goto("/admin/orders?page=2");
  await expect(adminPage.getByTestId("admin-order-row")).toContainText(["Второй экран"]);

  const request = adminPage.waitForRequest(
    (req) => req.url().includes("/api/admin/orders?") && req.url().includes("page=1"),
  );
  await adminPage.getByRole("button", { name: /^Выполнен/ }).click();
  await request;

  await expect(adminPage).not.toHaveURL(/page=2/);
});

test("окно сводки меняет числа сверху и НЕ перезапрашивает ленту", async ({
  adminPage,
  api,
}) => {
  await adminPage.goto("/admin/orders");
  await expect(adminPage.getByTestId("admin-order-row")).toHaveCount(3);
  const before = (await api.calls())["GET /api/admin/orders"];

  const statsRequest = adminPage.waitForRequest(
    (req) => req.url().includes("/api/admin/orders/stats?") && req.url().includes("days=7"),
  );
  await adminPage.getByRole("button", { name: "7 дней" }).click();
  await statsRequest;
  await expect(adminPage).toHaveURL(/days=7/);

  // Окно живёт в том же адресе, что и отбор, но лентой не является: список
  // ушёл бы за тем же ответом, и на каждом переключении периода мигал бы
  // скелетом поверх строк, которые не изменились.
  expect((await api.calls())["GET /api/admin/orders"]).toBe(before);
});

test("открытие заказа не перезапрашивает ленту", async ({ adminPage, api }) => {
  await adminPage.goto("/admin/orders");
  await expect(adminPage.getByTestId("admin-order-row")).toHaveCount(3);
  const before = (await api.calls())["GET /api/admin/orders"];

  await adminPage.getByTestId("admin-order-row").first().click();
  await expect(adminPage.getByRole("dialog")).toContainText("Заказ №7 · #1024");

  // Открытая карточка записана в адрес, но отбором не является: иначе админ,
  // идущий по ленте подряд, перезагружал бы её на каждом заказе.
  expect((await api.calls())["GET /api/admin/orders"]).toBe(before);
});

test("средний чек и доля отмен без завершённых заказов — словами, а не нулём", async ({
  adminPage,
  api,
}) => {
  await api.scenario("idle", "admin", { adminOrders: "unknown" });
  await adminPage.goto("/admin/orders");

  const tiles = adminPage.getByTestId("admin-orders-tile");
  await expect(tiles.filter({ hasText: "Выручка" })).toContainText(
    "Средний чек считать не из чего",
  );
  await expect(tiles.filter({ hasText: "Доля отмен" })).toContainText(
    "ни один заказ ещё не завершился",
  );
  // Ноль на месте «не посчитали» — ровно то, чего здесь быть не должно.
  await expect(tiles.filter({ hasText: "Доля отмен" })).not.toContainText("0%");
});

test("упавшая сводка не уносит с собой ленту", async ({ adminPage, api }) => {
  await api.scenario("idle", "admin", { adminOrders: "down" });
  await adminPage.goto("/admin/orders");

  await expect(adminPage.getByText("Сводка не загрузилась")).toBeVisible();
  await expect(adminPage.getByTestId("admin-order-row")).toHaveCount(3);
});

test("пустая выдача по отбору предлагает его сбросить", async ({ adminPage, api }) => {
  await api.scenario("idle", "admin", { adminOrders: "empty" });
  await adminPage.goto("/admin/orders?status=cancelled");

  await expect(adminPage.getByText("По этому отбору заказов нет")).toBeVisible();
  await adminPage.getByRole("button", { name: "Сбросить отбор" }).click();
  await expect(adminPage).not.toHaveURL(/status=/);
});

test("карточка открывается шторкой, помнится в адресе и ничего не предлагает менять", async ({
  adminPage,
}) => {
  await adminPage.goto("/admin/orders");
  await adminPage.getByTestId("admin-order-row").first().click();

  await expect(adminPage).toHaveURL(/order=1024/);
  const sheet = adminPage.getByRole("dialog");
  await expect(sheet).toContainText("Заказ №7 · #1024");
  await expect(sheet).toContainText("Плитка «Марсель»");
  await expect(sheet).toContainText("Создан клиентом");
  // Раздел только читает: пишущих действий в карточке нет.
  await expect(sheet).toContainText("Раздел только показывает");
  await expect(sheet.getByRole("button", { name: /Принять|Отменить заказ|Сохранить/ })).toHaveCount(
    0,
  );
});
