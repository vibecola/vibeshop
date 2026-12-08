import { expect, test } from "./support";

/**
 * Сокет поддержки на 4401.
 *
 * Задокументированная поломка, и самая тихая из всех: раньше сокет ждал
 * полсекунды в надежде, что куку обновит «соседний HTTP-запрос», которого нет
 * (резервный опрос бейджа выключен, пока сокет онлайн), ловил второй 4401 и
 * вставал в `blocked` навсегда — выхода оттуда нет, `connect` выходит на нём
 * сразу. Через час в открытом кабинете сокет умирал молча, и человек узнавал об
 * этом, не получив ответа поддержки.
 *
 * Теперь на 4401 он сам зовёт `tryRefreshToken` и решает ПО ОТВЕТУ: `ok` —
 * переподключиться, `unavailable` — ждать сервер с backoff, `expired` — встать
 * и сказать словами. Три разных исхода одного кода, и различить их можно только
 * прогоном: на экране кабинета всё это выглядит одинаково — никак.
 *
 * Сервером сокета здесь работает сам тест (`routeWebSocket`): настоящий
 * api-server кода закрытия по заказу не выдаёт, а именно код и решает всё.
 */

const WS = "**/api/support/ws";
const REFRESH = "POST /api/auth/refresh";

/**
 * Считает подключения и закрывает первое заданным кодом.
 *
 * Возвращает счётчик: «переподключился» — это второе подключение, и увидеть
 * его больше нечем.
 */
async function socketClosingWith(page: import("@playwright/test").Page, code: number) {
  const opened: number[] = [];
  await page.routeWebSocket(WS, (ws) => {
    opened.push(Date.now());
    // Первое соединение закрываем заданным кодом, следующие оставляем живыми:
    // иначе «переподключился» и «крутится в цикле» выглядели бы одинаково.
    if (opened.length === 1) ws.close({ code, reason: "" });
  });
  return { count: () => opened.length };
}

test("4401 обновляет куку и возвращает сокет", async ({ page, api, companyPage }) => {
  void companyPage;
  const socket = await socketClosingWith(page, 4401);

  await page.goto("/support");

  // Порядок именно такой: сначала обновление, потом новое соединение. Ждать
  // «соседнего запроса» было нечего — сокет единственный, кто про истёкший
  // токен вообще узнаёт.
  await expect.poll(async () => (await api.calls())[REFRESH] ?? 0, { timeout: 15_000 }).toBe(1);
  await expect.poll(() => socket.count(), { timeout: 15_000 }).toBeGreaterThanOrEqual(2);
});

test("исчерпанная сессия останавливает сокет словами, а не молча", async ({
  page,
  api,
  companyPage,
}) => {
  void companyPage;
  await api.scenario("session-expired");
  const socket = await socketClosingWith(page, 4401);

  await page.goto("/support");

  await expect.poll(async () => (await api.calls())[REFRESH] ?? 0, { timeout: 15_000 }).toBe(1);
  // `expired` — единственный исход, на котором вставать правильно: сервер снял
  // обе куки, и предъявлять больше нечего. Про то же самое и теми же словами
  // говорит окно каркаса: это одно событие, а не два.
  await expect(page.getByRole("dialog", { name: "Сессия закончилась" })).toBeVisible({
    timeout: 15_000,
  });
  // И в этом состоянии он НЕ долбится обратно.
  const seen = socket.count();
  await page.waitForTimeout(4_000);
  expect(socket.count(), "встал, а всё равно переподключается").toBe(seen);
});

test("лежащий сервер сокет не останавливает", async ({ page, api, companyPage }) => {
  void companyPage;
  // `unavailable` — api-server лежит, сессия может быть жива. Разница видна:
  // `offline` включает у подписчиков резервный опрос, а `blocked` сказал бы
  // человеку, что чинить нечего.
  await api.scenario("session-unavailable");
  await socketClosingWith(page, 4401);

  await page.goto("/support");

  await expect.poll(async () => (await api.calls())[REFRESH] ?? 0, { timeout: 15_000 }).toBe(1);
  await expect(page.getByRole("dialog", { name: "Сессия закончилась" })).toHaveCount(0);
});

test("чужая вкладка останавливает сокет без похода за токеном", async ({
  page,
  api,
  companyPage,
}) => {
  void companyPage;
  // 4429 — «чат открыт в другой вкладке». Обновлять куку тут нечего: она жива,
  // и лишний поход за ней был бы ротацией на ровном месте.
  await socketClosingWith(page, 4429);

  await page.goto("/support");
  await page.waitForTimeout(4_000);

  expect((await api.calls())[REFRESH] ?? 0).toBe(0);
});
