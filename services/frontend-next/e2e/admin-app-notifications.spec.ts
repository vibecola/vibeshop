import { expect, test } from "./support";

test("администратор видит аудиторию, проверяет пуш и подтверждает запуск", async ({ adminPage }) => {
  const audience = { enabled_accounts: 120, os_allowed_accounts: 95, reachable_accounts: 83 };
  const draft = {
    id: "1",
    title: "Скидка недели",
    body: "Новая подборка в каталоге",
    deep_link: "https://erablaga.ru/p/example",
    expires_at: "2099-12-09T12:00:00Z",
    created_at: "2099-12-02T12:00:00Z",
    started_at: null,
    status: "draft",
    accepted: 0,
    pending: 0,
    skipped: 0,
    failed: 0,
  };
  let campaign: typeof draft | undefined;
  const actions: string[] = [];

  await adminPage.route("**/api/admin/app-notifications/audience", (route) =>
    route.fulfill({ json: audience }),
  );
  await adminPage.route("**/api/admin/app-notifications/campaigns", (route) => {
    if (route.request().method() === "GET") {
      return route.fulfill({ json: { campaigns: campaign ? [campaign] : [] } });
    }
    expect(route.request().postDataJSON()).toMatchObject({
      title: draft.title,
      body: draft.body,
      deep_link: draft.deep_link,
    });
    campaign = draft;
    return route.fulfill({ status: 201, json: draft });
  });
  await adminPage.route("**/api/admin/app-notifications/campaigns/1/test", (route) => {
    expect(route.request().postDataJSON()).toEqual({ account_id: "41" });
    actions.push("test");
    return route.fulfill({ status: 204 });
  });
  await adminPage.route("**/api/admin/app-notifications/campaigns/1/start", (route) => {
    actions.push("start");
    campaign = { ...draft, status: "running", pending: 110 };
    return route.fulfill({ json: campaign });
  });

  await adminPage.goto("/admin/app-notifications");
  await expect(adminPage.getByText("Включили уведомления", { exact: true })).toBeVisible();
  await expect(adminPage.getByText("120", { exact: true })).toBeVisible();
  await expect(adminPage.getByText("Разрешили на телефоне", { exact: true })).toBeVisible();
  await expect(adminPage.getByText("95", { exact: true })).toBeVisible();
  await adminPage.getByRole("button", { name: "Новая рассылка" }).click();
  await adminPage.getByLabel("Заголовок", { exact: true }).fill(draft.title);
  await adminPage.getByLabel("Текст", { exact: true }).fill(draft.body);
  await adminPage.getByLabel("Ссылка", { exact: true }).fill(draft.deep_link);
  await adminPage.getByLabel("Срок актуальности", { exact: true }).fill("2099-12-09T12:00");
  await adminPage.getByRole("button", { name: "Сохранить", exact: true }).click();
  await adminPage.getByLabel("ID тестового аккаунта", { exact: true }).fill("41");
  await adminPage.getByRole("button", { name: "Отправить тест" }).click();
  await expect(adminPage.getByText("Тестовый пуш поставлен в очередь")).toBeVisible();

  await adminPage.getByRole("button", { name: "Запустить", exact: true }).click();
  const confirmation = adminPage.getByRole("dialog");
  await expect(confirmation.getByText("Можно отправить: 83 аккаунта.")).toBeVisible();
  expect(actions).toEqual(["test"]);
  await confirmation.getByRole("button", { name: "Запустить" }).click();
  await expect(adminPage.getByText("В обработке", { exact: true })).toBeVisible();
  await expect(adminPage.getByText("110", { exact: true })).toBeVisible();
  await expect(adminPage.getByRole("button", { name: "Сохранить", exact: true })).toHaveCount(0);
  expect(actions).toEqual(["test", "start"]);

  campaign = { ...draft, status: "completed", accepted: 109, failed: 1 };
  await expect(adminPage.getByText("109", { exact: true })).toBeVisible();
});

test("персональный пуш подтверждается и уходит только указанному аккаунту", async ({ adminPage }) => {
  const accountId = "9007199254740993";
  await adminPage.route("**/api/admin/app-notifications/audience", (route) =>
    route.fulfill({ json: {
      enabled_accounts: 0, os_allowed_accounts: 0, reachable_accounts: 0,
      guest_allowed_installations: 2, guest_reachable_installations: 2, reachable_devices: 2,
    } }),
  );
  await adminPage.route("**/api/admin/app-notifications/campaigns", (route) =>
    route.fulfill({ json: { campaigns: [] } }),
  );
  let requests = 0;
  await adminPage.route("**/api/admin/app-notifications/account-pushes", (route) => {
    requests += 1;
    expect(route.request().postDataJSON()).toEqual({
      account_id: accountId, request_id: expect.any(String),
      title: "Фото готово", body: "Результат в приложении", deep_link: "",
    });
    return route.fulfill({ status: 202, json: {
      id: "2", target_account_id: accountId, title: "Фото готово", body: "Результат в приложении",
      deep_link: "", expires_at: null, created_at: null, started_at: null,
      status: "completed", pending: 0, accepted: 1, skipped: 0, failed: 0,
    } });
  });

  await adminPage.goto("/admin/app-notifications");
  await adminPage.getByRole("button", { name: "Пуш аккаунту", exact: true }).click();
  await adminPage.getByLabel("ID аккаунта приложения").fill(accountId);
  await adminPage.getByLabel("Заголовок").fill("Фото готово");
  await adminPage.getByLabel("Текст", { exact: true }).fill("Результат в приложении");
  await adminPage.getByRole("button", { name: "Отправить пуш", exact: true }).click();
  const confirmation = adminPage.getByRole("dialog");
  await expect(confirmation.getByText(`Отправить пуш аккаунту №${accountId}?`)).toBeVisible();
  expect(requests).toBe(0);
  await confirmation.getByRole("button", { name: "Отправить пуш", exact: true }).click();
  await expect(adminPage.getByText("Пуш поставлен в очередь")).toBeVisible();
  await expect(adminPage.getByText("Принято провайдером")).toBeVisible();
  expect(requests).toBe(1);
});
