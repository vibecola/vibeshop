import { expect, seedRefreshDueIn, test } from "./support";

/**
 * Токен обновляется заранее, а не только на 401.
 *
 * Реактивного обновления мало: единственным источником периодических запросов в
 * кабинете был резервный опрос бейджа поддержки, а он выключен, пока сокет
 * онлайн. Кука спокойно доживала до смерти, и первым о ней узнавал человек.
 *
 * Заглушка в этих проверках НЕ отвечает 401 ни на что. Значит, любое обращение
 * к `/api/auth/refresh` здесь может быть только плановым: реактивному пути
 * нечем сработать. Это и есть способ отличить одно от другого — на экране они
 * выглядят одинаково, то есть никак.
 */

const REFRESH = "POST /api/auth/refresh";
const REFRESH_EVERY_MS = 45 * 60_000;

test("свежая вкладка не бежит обновлять куку сразу", async ({ companyPage: page, api }) => {
  await page.goto("/catalog-import");
  await page.waitForTimeout(5_000);

  // Отметки нет — вкладка только открылась, а страница за гейтом уже
  // отрисовалась, значит кука была жива секунду назад. Отсчёт идёт от этого
  // момента, и обновление на каждом открытии означало бы ротацию на каждый
  // переход по кабинету.
  expect((await api.calls())[REFRESH] ?? 0).toBe(0);
});

test("срок подошёл — кука обновляется без всякого 401", async ({
  page,
  api,
  companyPage,
}) => {
  void companyPage;
  await seedRefreshDueIn(page, 1_500);

  await page.goto("/catalog-import");
  await page.waitForTimeout(6_000);

  expect((await api.calls())[REFRESH] ?? 0).toBe(1);
});

test("после обновления следующий срок отодвигается на полный круг", async ({
  page,
  api,
  companyPage,
}) => {
  void companyPage;
  await seedRefreshDueIn(page, 1_500);

  await page.goto("/catalog-import");
  await page.waitForTimeout(6_000);
  expect((await api.calls())[REFRESH] ?? 0).toBe(1);

  // Успех пишет отметку, и следующий срок считается от неё. Иначе вкладка,
  // однажды опоздавшая, обновляла бы куку в цикле.
  await page.waitForTimeout(6_000);
  expect((await api.calls())[REFRESH] ?? 0).toBe(1);
});

test("вкладка, открытая после чужого обновления, своего не делает", async ({
  page,
  api,
  companyPage,
}) => {
  void companyPage;
  // Отметка общая на весь origin — ровно затем, чтобы пять открытых вкладок не
  // обновили куку пять раз. Здесь та же отметка с другой стороны: вкладка
  // видит чужое свежее обновление и ставит свой срок от него.
  await seedRefreshDueIn(page, REFRESH_EVERY_MS);

  await page.goto("/catalog-import");
  await page.waitForTimeout(6_000);

  expect((await api.calls())[REFRESH] ?? 0).toBe(0);
});

test("возврат на вкладку догоняет просроченный срок", async ({
  page,
  api,
  companyPage,
}) => {
  void companyPage;
  // Уснувший ноутбук: таймеры в нём не идут, и по возвращении срок обновления
  // уже прошёл. Ловит это только `visibilitychange` — единственное событие,
  // которое в такой вкладке вообще случается.
  await page.goto("/catalog-import");
  await page.waitForTimeout(2_000);
  expect((await api.calls())[REFRESH] ?? 0).toBe(0);

  await page.evaluate((every) => {
    localStorage.setItem("buildshop:auth:refreshed-at", String(Date.now() - every + 1_000));
    document.dispatchEvent(new Event("visibilitychange"));
  }, REFRESH_EVERY_MS);

  await expect
    .poll(async () => (await api.calls())[REFRESH] ?? 0, { timeout: 10_000 })
    .toBe(1);
});
