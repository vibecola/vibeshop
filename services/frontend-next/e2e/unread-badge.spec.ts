import { expect, test } from "./support";

/**
 * Бейдж непрочитанного: число приходит событием, а не опросом.
 *
 * Раньше здесь стоял `setInterval` на тридцать секунд, и это был единственный
 * способ узнать про ответ: у бейджа получалась своя правда, отстающая на
 * полминуты от экрана поддержки в соседней вкладке. Теперь считает сервер и
 * присылает `unread.changed`, а опрос остался ровно на то время, пока сокет
 * закрыт.
 *
 * Проверять это опросом бессмысленно — тридцать секунд ожидания в тесте
 * сторожили бы таймер, а не правило. Проверяется само правило: пришло событие —
 * бейдж изменился, и НИ ОДНОГО лишнего похода за числом при этом не было.
 *
 * Второе, что здесь закреплено: запрос идёт через `apiFetch`. Сырой `fetch`
 * мимо него был в этом хуке единственным на весь кабинет и после часа на
 * открытой вкладке молча упирался в 401 — бейдж просто застывал. Увидеть это
 * можно только по числу походов: на экране застывший бейдж неотличим от
 * честного нуля.
 */

const COUNT = "GET /api/support/unread-count";

/**
 * Пункт поддержки в сайдбаре — там, где бейдж и живёт.
 *
 * В нижней панели его нет: она закреплена за четырьмя адресами
 * (`/products`, `/orders`, `/analytics`, `/profile`), а поддержка лежит в ящике
 * «Ещё». Первая попытка искала число в панели и не находила ничего — то есть
 * сторожила бы не тот элемент.
 */
const SUPPORT = 'a[href="/support"]';

/**
 * Сокет, который поднимается и остаётся живым. Держит его сам тест.
 *
 * `ready` ждёт НЕ открытия соединения, а того, что о нём узнало приложение.
 * Разница не теоретическая: обработчик перехвата срабатывает, когда страница
 * только открыла сокет, а подписчик на события регистрируется эффектом React —
 * событие, посланное между этими двумя моментами, теряется. Тест из-за этого
 * падал примерно раз из десяти, и падал бы тем чаще, чем медленнее машина.
 *
 * Признак «узнало» берётся с той стороны: на подъёме сокета хук идёт за
 * стартовым числом второй раз (первый — на первом кадре). Появился второй
 * поход — значит дерево увидело `online`, а вместе с ним подписалось и на
 * события.
 */
async function liveSocket(
  page: import("@playwright/test").Page,
  api: { calls: () => Promise<Record<string, number>> },
) {
  let send: ((data: string) => void) | null = null;
  await page.routeWebSocket("**/api/support/ws", (ws) => {
    send = (data) => ws.send(data);
  });
  return {
    ready: async () => {
      await expect
        .poll(async () => (await api.calls())[COUNT] ?? 0, { timeout: 20_000 })
        .toBeGreaterThanOrEqual(2);
    },
    unread: (count: number) =>
      send?.(JSON.stringify({ event: "unread.changed", ticket_id: null, data: { count } })),
  };
}

test("число приезжает событием, без похода за ним", async ({ page, companyPage, api }) => {
  void companyPage;
  const socket = await liveSocket(page, api);

  await page.goto("/catalog-import");
  await socket.ready();

  // Контракт называет эти запросы прямо: событие приходит на ИЗМЕНЕНИЕ, а
  // стартовое значение взять неоткуда. Их ровно два — первый кадр и подъём
  // сокета, — и дальше число обязано жить событиями.
  const asked = (await api.calls())[COUNT] ?? 0;

  socket.unread(3);

  await expect(page.locator(SUPPORT).first()).toContainText("3", { timeout: 10_000 });
  expect(
    (await api.calls())[COUNT] ?? 0,
    "за числом сходили ещё раз, хотя оно приехало событием",
  ).toBe(asked);
});

test("бейдж исчезает, когда непрочитанного не осталось", async ({
  page,
  companyPage,
  api,
}) => {
  void companyPage;
  const socket = await liveSocket(page, api);

  await page.goto("/catalog-import");
  await socket.ready();
  socket.unread(2);

  const item = page.locator(SUPPORT).first();
  await expect(item).toContainText("2", { timeout: 10_000 });

  // Ноль — это не «показать ноль», а «убрать бейдж»: кружок с нулём сообщает,
  // что смотреть нечего, занимая место как раз там, где сообщают обратное.
  socket.unread(0);
  await expect(item).not.toContainText("2");
});

test("сотня и больше подписаны «99+», а не числом в четыре знака", async ({
  page,
  companyPage,
  api,
}) => {
  void companyPage;
  const socket = await liveSocket(page, api);

  await page.goto("/catalog-import");
  await socket.ready();
  socket.unread(1240);

  // В колонке шириной в пятую часть экрана четырёхзначное число разъезжает
  // подпись пункта.
  await expect(page.locator(SUPPORT).first()).toContainText("99+", { timeout: 10_000 });
});
