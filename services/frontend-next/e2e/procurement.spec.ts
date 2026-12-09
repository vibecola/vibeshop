import { mkdir } from "node:fs/promises";
import path from "node:path";

import type { Locator, Page } from "@playwright/test";

import { expect, test } from "./support";

const sizes = [
  { width: 1440, height: 900, touch: false },
  { width: 1280, height: 720, touch: false },
  { width: 768, height: 1024, touch: true },
  { width: 390, height: 844, touch: true },
  { width: 360, height: 740, touch: true },
];

const scenario = { procurement: true, toursSeen: "procurement-expert-2026-11" };
const example = "Два дивана";
const sofas = "Два дивана в светлой ткани для гостиной";
const project = "Квартира на Петровском острове";
const LAMP = "Красный торшер с направленным светом";
const photo = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 540 360"><path fill="#e5dfd3" d="M0 0h540v360H0z"/><path fill="#d6c7b5" d="M0 248h540v112H0z"/><rect x="38" y="48" width="215" height="136" rx="6" fill="#f0ebe2"/><path fill="#b8a281" d="M98 274h336v17H98z"/><rect x="107" y="159" width="317" height="114" rx="24" fill="#68756a"/><rect x="122" y="180" width="136" height="65" rx="16" fill="#84958a"/><rect x="272" y="180" width="136" height="65" rx="16" fill="#84958a"/><rect x="91" y="209" width="351" height="66" rx="16" fill="#75877b"/><rect x="153" y="199" width="58" height="57" rx="10" fill="#e5d9bc" transform="rotate(-12 182 227)"/><rect x="345" y="196" width="58" height="57" rx="10" fill="#b7c0ad" transform="rotate(12 374 224)"/></svg>';

async function fixtures(page: Page) {
  await page.route(/\/static\/fonts\//, (route) => route.fulfill({
    path: path.resolve("static/fonts", path.basename(new URL(route.request().url()).pathname)),
  }));
  await page.route("**/favicon.ico", (route) => route.fulfill({ path: path.resolve("static/favicon.ico") }));
  await page.route(/\/\/(?:127\.0\.0\.1|localhost):3001\/(?:script|recorder)\.js$/, (route) =>
    route.fulfill({ contentType: "application/javascript", body: "" }),
  );
  await page.routeWebSocket("**/api/support/ws", () => {});
  await page.route("**/procurement-fixture-photo.svg", (route) => route.fulfill({
    contentType: "image/svg+xml", body: photo,
  }));
  await page.route("**/procurement-fixture-upload", (route) => route.fulfill({ status: 204 }));
  const failures: string[] = [];
  page.on("pageerror", (error) => failures.push(error.message));
  page.on("requestfailed", (request) => {
    if (request.failure()?.errorText !== "net::ERR_ABORTED") failures.push(request.url());
  });
  page.on("response", (response) => {
    const status = response.status();
    const pathname = new URL(response.url()).pathname;
    if (status >= 400 && !(status === 503 && pathname === "/api/procurement/parse")) {
      failures.push(`${status} ${response.url()}`);
    }
  });
  return failures;
}

async function capture(page: Page, name: string, subject?: Locator) {
  const dir = process.env.PROCUREMENT_SCREENSHOTS;
  if (!dir) return;
  await mkdir(dir, { recursive: true });
  if (subject) await subject.evaluate((element) => element.scrollIntoView({ block: "center" }));
  await page.evaluate(() => document.fonts.ready);
  const viewport = page.viewportSize();
  await page.screenshot({
    path: path.join(dir, `${viewport?.width}x${viewport?.height}-designer-${name}.png`),
    animations: "disabled",
  });
}

async function noOverflow(page: Page) {
  await expect.poll(() => page.locator("main").evaluate((main) => ({
    page: document.documentElement.scrollWidth - window.innerWidth,
    main: main.scrollWidth - main.clientWidth,
  }))).toEqual({ page: 0, main: 0 });
}

async function touchTarget(target: Locator) {
  const size = await target.boundingBox();
  expect(size?.height).toBeGreaterThanOrEqual(44);
  expect(size?.width).toBeGreaterThanOrEqual(44);
}

for (const size of sizes) {
  test.describe(`${size.width}×${size.height}`, () => {
    test.describe.configure({ timeout: 60_000 });
    test.use({ viewport: { width: size.width, height: size.height }, hasTouch: size.touch });

    test("Список проектов показывает охват и архив", async ({ expertPage: page, api }) => {
      const failures = await fixtures(page);
      await api.scenario("procurement-empty", "specialist", scenario);
      await page.goto("/expert/procurement");
      await expect(page.getByText("Напишите, что нужно подобрать")).toBeVisible();
      await noOverflow(page);
      await capture(page, "projects-empty");

      await api.scenario("specialist", "specialist", scenario);
      await page.reload();
      await expect(page.getByRole("link", { name: new RegExp(project) })).toBeVisible();
      // Понятными словами, а не «Охват»: сколько заявок уже с предложениями.
      await expect(page.getByText("Заявки с предложениями").first()).toBeVisible();
      await expect(page.getByRole("link", { name: `Смотреть предложения: ${project}` })).toBeVisible();
      await noOverflow(page);
      await capture(page, "projects-open");
      await page.getByRole("tab", { name: "Архив" }).click();
      await expect(page.getByText("Апартаменты для сдачи")).toBeVisible();
      await capture(page, "projects-archive");
      expect(failures).toEqual([]);
    });

    test("Мастер разбирает описание и восстанавливает убранную заявку", async ({ expertPage: page, api }) => {
      await api.scenario("specialist", "specialist", scenario);
      const failures = await fixtures(page);
      const source = page.getByRole("textbox", { name: "Что нужно подобрать" });
      const next = page.getByRole("button", { name: "Разобрать описание" });
      const send = page.getByRole("button", { name: "Отправить компаниям" });
      await page.goto("/expert/procurement/new");
      await expect(next).toBeDisabled();
      if (size.touch) {
        await touchTarget(next);
        await touchTarget(page.getByRole("button", { name: /Добавить фото или PDF/ }));
      }
      await noOverflow(page);
      await capture(page, "brief-empty");
      await page.getByRole("button", { name: example, exact: true }).click();
      await expect(source).toHaveValue(/Два дивана шириной/);
      await expect(next).toBeEnabled();
      await capture(page, "brief-filled");

      const imageBytes = await page.evaluate(async (svg) => {
        const icon = new Image();
        icon.src = `data:image/svg+xml,${encodeURIComponent(svg)}`;
        await icon.decode();
        const canvas = document.createElement("canvas");
        canvas.width = 540;
        canvas.height = 360;
        canvas.getContext("2d")!.drawImage(icon, 0, 0, 540, 360);
        return canvas.toDataURL("image/jpeg").split(",")[1];
      }, photo);
      await page.locator('input[type="file"]').setInputFiles([
        { name: "Референс.jpg", mimeType: "image/jpeg", buffer: Buffer.from(imageBytes, "base64") },
        { name: "План.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.7") },
      ]);
      const uploaded = page.getByText("Загружено 2 из 2");
      const removeFile = page.getByRole("button", { name: "Убрать План.pdf" });
      await expect(uploaded).toBeVisible();
      if (size.touch) await touchTarget(removeFile);
      await capture(page, "brief-materials", uploaded);
      await removeFile.click();
      await expect(page.getByText("Загружено 1 из 1")).toBeVisible();

      let fail!: () => void;
      const failure = new Promise<void>((resolve) => { fail = resolve; });
      await page.route("**/api/procurement/parse", async (route) => {
        await failure;
        await route.fulfill({ status: 503, json: { detail: "Разбор временно недоступен" } });
      }, { times: 1 });
      try {
        await next.click();
        await expect(page.getByText("Читаем ваше описание…")).toBeVisible();
        await capture(page, "brief-loading");
      } finally {
        fail();
      }
      const parseError = page.getByText("Разбор временно недоступен");
      await expect(parseError).toBeVisible();
      await capture(page, "brief-error", parseError);
      await page.getByRole("button", { name: "Повторить разбор" }).click();
      const requestOne = page.getByRole("textbox", { name: "Заявка 1", exact: true });
      const requestTwo = page.getByRole("textbox", { name: "Заявка 2", exact: true });
      await expect(requestOne).toHaveValue(sofas);
      await expect(requestTwo).toHaveCount(0);
      await expect(page.getByText("Увидят 19 компаний")).toBeVisible();
      await noOverflow(page);
      await capture(page, "review-one");

      await page.getByRole("button", { name: "Назад к тексту" }).click();
      await page.getByRole("button", { name: "Свет для гостиной" }).click();
      await next.click();
      await expect(requestTwo).toBeVisible();
      await expect(send).toBeDisabled();
      await expect(page.getByText("Выберите категорию для каждой заявки")).toBeVisible();
      await noOverflow(page);
      await capture(page, "review-missing");

      const removeDraft = page.getByRole("button", { name: "Убрать заявку 2" });
      const splitDraft = page.getByRole("button", { name: "Разбить на отдельные заявки" }).first();
      if (size.touch) {
        await touchTarget(removeDraft);
        await touchTarget(splitDraft);
      }
      await removeDraft.click();
      await page.getByRole("button", { name: "Убрать", exact: true }).click();
      await expect(requestTwo).toHaveCount(0);
      const restore = page.getByRole("button", { name: "Вернуть", exact: true });
      await capture(page, "review-undo", restore);
      await restore.click();
      await expect(requestTwo).toBeVisible();
      const category = page.getByRole("button", { name: "Выбрать категорию" });
      if (size.touch) await touchTarget(category);
      await category.click();
      const search = page.getByRole("searchbox", { name: "Поиск по категориям" });
      await expect(search).toBeFocused();
      await search.fill("напольные");
      await search.press("ArrowDown");
      const flooring = page.getByRole("button", { name: /Напольные светильники/ });
      await expect(flooring).toBeFocused();
      await expect(flooring).toHaveCSS("outline-width", "2px");
      await expect(flooring).toHaveCSS("outline-style", "solid");
      if (size.touch) await touchTarget(flooring);
      await noOverflow(page);
      await capture(page, "review-category");
      await flooring.press("Enter");
      await expect(page.getByRole("button", { name: /Категория: Напольные светильники/ })).toBeFocused();
      await expect(page.getByText("Увидят 8 компаний")).toBeVisible();
      await capture(page, "review-two");

      await splitDraft.click();
      await expect(requestOne).toHaveValue("Угловой диван");
      await expect(page.getByRole("textbox", { name: "Заявка 3", exact: true })).toBeVisible();
      await capture(page, "review-split");

      await page.getByRole("button", { name: "Назад к тексту" }).click();
      await source.fill("Нужен длинный список предметов для всего этажа");
      await next.click();
      await expect(page.getByRole("textbox", { name: "Заявка 11", exact: true })).toBeVisible();
      const textFullyVisible = await requestOne.evaluate((field) => field.scrollHeight <= field.clientHeight + 1);
      expect(textFullyVisible).toBeTruthy();
      await noOverflow(page);
      await capture(page, "review-many");
      await capture(page, "review-last", page.getByRole("textbox", { name: "Заявка 11", exact: true }));
      await page.getByLabel("Ваш телефон", { exact: true }).fill("+7 999 200-30-40");
      const created = page.waitForResponse((response) => response.url().endsWith("/api/procurement/projects") && response.request().method() === "POST");
      await send.click();
      const response = await created;
      expect(response.ok()).toBeTruthy();
      expect(response.request().postDataJSON()).toMatchObject({
        designer_phone: "+7 999 200-30-40", requests: Array.from({ length: 11 }, () => expect.objectContaining({ category_id: expect.any(Number) })),
      });
      // После отправки — экран «Заявки отправлены» со списком, а не мгновенный уход в проект.
      await expect(page.getByRole("heading", { name: "Заявки отправлены" })).toBeVisible();
      await capture(page, "sent");
      await page.getByRole("button", { name: "Открыть проект" }).click();
      await expect(page).toHaveURL(/\/expert\/procurement\/61$/);
      expect(failures).toEqual([]);
    });

    test("Предложения можно выбрать независимо, отклонить и вернуть", async ({ expertPage: page, api }) => {
      await api.scenario("specialist", "specialist", scenario);
      const failures = await fixtures(page);
      const phone = size.width < 768;
      // Строка заявки открывает её в панели справа, а на телефоне — шторкой.
      const openRequest = (text: string) => page.getByRole("button", { name: new RegExp(`^${text}`) }).click();

      await page.goto("/expert/procurement/43");
      await openRequest(LAMP);
      const noOffers = page.getByText("Предложений пока нет");
      await expect(noOffers).toBeVisible();
      await capture(page, "detail-no-offers", noOffers);

      await page.goto("/expert/procurement/42");
      await openRequest(sofas);
      await expect(page.getByRole("button", { name: "Выбрать", exact: true })).toHaveCount(1);
      await capture(page, "detail-one-offer");

      await page.goto("/expert/procurement/41");
      // Шапка говорит, что требует внимания: новые предложения и сообщения компаний.
      await expect(page.getByRole("button", { name: "3 новых предложения", exact: true })).toBeVisible();
      await expect(page.getByRole("region", { name: "Требуют внимания" })).toBeVisible();
      await openRequest(sofas);
      await expect(page.getByRole("button", { name: "Выбрать", exact: true })).toHaveCount(3);
      await noOverflow(page);
      await capture(page, "detail-offers");
      if (size.touch) {
        await touchTarget(page.getByRole("button", { name: "Выбрать", exact: true }).first());
        await touchTarget(page.getByRole("tab", { name: /Чаты/ }));
      }
      const offer = (company: string) => page.getByRole("article").filter({ hasText: company });
      await offer("Северная мебельная мастерская").getByRole("button", { name: "Выбрать", exact: true }).click();
      await offer("Forma").getByRole("button", { name: "Выбрать", exact: true }).click();
      await expect(page.getByRole("button", { name: "Снять выбор", exact: true })).toHaveCount(2);
      await expect(page.getByText("Компания увидит ваш телефон")).toHaveCount(2);
      await capture(page, "detail-two-selected");
      await offer("Дом и ткань").getByRole("button", { name: "Не подходит", exact: true }).click();
      await expect(offer("Дом и ткань").getByText("Отклонено")).toBeVisible();
      await capture(page, "detail-rejected", offer("Дом и ткань").getByText("Отклонено"));
      await offer("Дом и ткань").getByRole("button", { name: "Вернуть", exact: true }).click();
      await offer("Forma").getByRole("button", { name: "Снять выбор", exact: true }).click();
      await expect(page.getByRole("button", { name: "Снять выбор", exact: true })).toHaveCount(1);

      // Вкладка «Чаты»: компании, писавшие по заявке, и та, что спросила до предложения.
      await page.getByRole("tab", { name: /Чаты/ }).click();
      await expect(page.getByRole("button", { name: /^Ателье Диванов/ })).toBeVisible();
      await capture(page, "detail-chat-list");
      await page.getByRole("tab", { name: /Предложения/ }).click();
      await offer("Северная мебельная мастерская").getByRole("button", { name: /^Чат с Северная мебельная мастерская/ }).click();
      // На широком экране ветка открывается во вкладке «Чаты», на телефоне — своей шторкой
      // во весь экран поверх заявки, без её вкладок.
      if (!phone) await expect(page.getByRole("tab", { name: /Чаты/ })).toHaveAttribute("aria-selected", "true");
      await expect(page.getByText(/Подскажите, нужна ли раскладная секция/).first()).toBeVisible();
      const chatInput = page.getByRole("textbox", { name: "Сообщение для Северная мебельная мастерская" });
      await chatInput.fill("Пришлите фото ткани при дневном свете");
      await page.getByRole("button", { name: "Отправить сообщение" }).click();
      await expect(page.getByText("Пришлите фото ткани при дневном свете", { exact: true })).toBeVisible();
      await capture(page, "detail-chat-panel");
      if (phone) {
        const chat = page.getByRole("dialog", { name: "Северная мебельная мастерская" });
        await chat.getByRole("button", { name: "Назад к заявке" }).click();
        await expect(chat).toBeHidden();
        const sheet = page.getByRole("dialog", { name: "Заявка" });
        await sheet.getByRole("tab", { name: /Чаты/ }).click();
        await expect(sheet.getByRole("button", { name: /^Северная мебельная мастерская.*Вы: Пришлите фото/ })).toBeVisible();
        await sheet.getByRole("button", { name: "Закрыть" }).click();
      } else {
        await page.getByRole("button", { name: "Назад к списку чатов" }).click();
        await expect(page.getByRole("button", { name: /^Северная мебельная мастерская.*Вы: Пришлите фото/ })).toBeVisible();
        await page.getByRole("button", { name: "Закрыть заявку в панели" }).click();
      }

      // Параметры проекта — одной формой в шторке.
      await page.getByRole("button", { name: "Параметры проекта" }).click();
      const params = page.getByRole("dialog", { name: "Параметры проекта" });
      await expect(params.getByRole("textbox", { name: "Название" })).toHaveValue(project);
      await expect(params.getByRole("textbox", { name: "Телефон" })).toHaveValue("+7 999 123-45-67");
      await capture(page, "detail-params");
      await params.getByRole("button", { name: "Отмена" }).click();
      await expect(params).toBeHidden();
      await noOverflow(page);

      await page.getByRole("button", { name: "Завершить подбор", exact: true }).click();
      await page.getByRole("dialog").getByRole("button", { name: "Завершить подбор", exact: true }).click();
      await expect(page.getByText("Завершён", { exact: true })).toBeVisible();
      await openRequest(sofas);
      await expect(page.getByRole("button", { name: "Выбрать", exact: true })).toHaveCount(0);
      await capture(page, "detail-completed");
      if (phone) await page.getByRole("dialog").getByRole("button", { name: "Закрыть" }).click();
      await page.getByRole("button", { name: "Возобновить подбор" }).click();
      await expect(page.getByText("Открыт", { exact: true })).toBeVisible();
      await openRequest(sofas);
      await expect(page.getByRole("button", { name: "Выбрать", exact: true })).toHaveCount(2);
      expect(failures).toEqual([]);
    });

    test("Новая заявка: текст, разбор, создание", async ({ expertPage: page, api }) => {
      await api.scenario("specialist", "specialist", scenario);
      const failures = await fixtures(page);
      await page.goto("/expert/procurement/41");
      await page.getByRole("button", { name: "Добавить заявку" }).click();
      const source = page.getByRole("textbox", { name: "Что ещё нужно" });
      await expect(source).toBeFocused();
      await source.fill(sofas);
      await capture(page, "add-request-input");
      await page.getByRole("button", { name: "Разобрать на заявки" }).click();
      await expect(page.getByText("Получилось 2 заявки.")).toBeVisible();
      await expect(page.getByRole("textbox", { name: "Заявка 1", exact: true })).toHaveValue("Угловой диван");
      await expect(page.getByRole("textbox", { name: "Заявка 2", exact: true })).toHaveValue("Отдельный прямой диван");
      await noOverflow(page);
      await capture(page, "add-request-result");
      await page.getByRole("button", { name: "Создать 2 заявки" }).click();
      const added = page.getByRole("region", { name: "Только что добавлены" });
      await expect(added.getByRole("button", { name: /^Угловой диван/ })).toBeVisible();
      await expect(added.getByRole("button", { name: /^Отдельный прямой диван/ })).toBeVisible();
      await capture(page, "add-request-done", added);
      expect(failures).toEqual([]);
    });
  });
}

test("Отклонённое предложение остаётся в истории разделённой заявки", async ({ expertPage: page, api }) => {
  await api.scenario("specialist", "specialist", scenario);
  const failures = await fixtures(page);
  await page.goto("/expert/procurement/42");
  await page.getByRole("button", { name: new RegExp(`^${sofas}`) }).click();
  const offers = page.getByRole("article").filter({ hasText: "Северная мебельная мастерская" });
  await offers.getByRole("button", { name: "Не подходит", exact: true }).click();
  await expect(offers.getByText("Отклонено", { exact: true })).toBeVisible();

  // «Завершить подбор» в шапке, редкое «Удалить проект» — в меню «⋯» рядом.
  await expect(page.getByRole("button", { name: "Завершить подбор" })).toBeVisible();
  await page.getByRole("button", { name: "Ещё действия с проектом" }).click();
  await expect(page.getByRole("menu").getByRole("menuitem", { name: "Удалить проект" })).toBeVisible();
  await capture(page, "project-header-actions");
  await page.keyboard.press("Escape");

  const actions = page.getByRole("button", { name: `Действия с заявкой: ${sofas}` });
  await actions.click();
  const menu = page.getByRole("menu");
  await expect(menu.getByRole("menuitem", { name: "Закрыть заявку" })).toBeVisible();
  await expect.soft(menu.getByRole("menuitem", { name: "Удалить", exact: true })).toHaveCount(0);
  const menuTop = await menu.evaluate((node) => {
    const rect = node.getBoundingClientRect();
    const hit = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2);
    return node.contains(hit);
  });
  expect(menuTop).toBe(true);
  await capture(page, "request-row-menu");
  await menu.getByRole("menuitem", { name: /Разбить на отдельные заявки/ }).click();

  const split = page.getByRole("dialog", { name: "Разделить заявку" });
  await expect(split.getByRole("textbox", { name: "Заявка 1" })).toHaveValue("Угловой диван");
  await split.getByRole("button", { name: "Применить" }).click();
  await expect(page.getByRole("button", { name: /^Угловой диван/ })).toBeVisible();
  const closed = page.getByRole("region", { name: "Закрытые" });
  await expect(closed.getByText("Разделена", { exact: true })).toBeVisible();
  await expect(offers.getByText("Отклонено", { exact: true })).toBeVisible();
  expect(failures).toEqual([]);
});
