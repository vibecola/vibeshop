import { expect, expectNoOverflow, test } from "./support";

/**
 * `null` — это «посчитать не удалось», а не ноль.
 *
 * На аналитике «данных нет» и «событий ноль» — разные факты. Когда сервер не
 * может посчитать долю (показов слишком мало), он присылает `null`, и `0%` на
 * этом месте — прямая ложь в самой заметной части экрана. Всё форматирование
 * идёт через `src/lib/format.ts`, где `null` превращается в прочерк.
 *
 * Проверяется НЕ подпись конкретной плитки, а текст страницы целиком: `0%` не
 * должно быть нигде. Так тест не привязан к тому, как называется поле сегодня,
 * и переживает перестановку блоков — а поймать обязан ровно то, ради чего
 * написан. В наборе «не посчиталось» события при этом непустые: показы и
 * открытия на месте, `null` только у долей. Набор с нулями во всех полях этот
 * случай пропустил бы вовсе — там `0` был бы правдой.
 */

const COMPANY_ID = 7;

/** Весь видимый текст области содержимого. */
async function screenText(page: import("@playwright/test").Page): Promise<string> {
  return (await page.locator("main").innerText()).replace(/ /g, " ");
}

/**
 * Ноль процентов как ОТДЕЛЬНОЕ число, а не хвост «70%».
 *
 * Первая попытка искала подстроку «0%» и падала на честных семидесяти
 * процентах разреза — то есть тест ловил бы правду за ложь.
 */
const ZERO_PERCENT = /(?:^|[^\d.,])0(?:[.,]0+)?\s*%/;

/** Ждём, пока сводка приедет: до этого на экране скелетоны и текста нет. */
async function ready(page: import("@playwright/test").Page) {
  await expect(page.locator("main")).toContainText("Показы", { timeout: 20_000 });
}

test.describe("кабинет компании", () => {
  test("непосчитанная доля показана прочерком, а не нулём", async ({
    page,
    api,
    companyPage,
  }) => {
    void companyPage;
    await api.scenario("analytics-unknown");
    await page.goto("/analytics");
    await ready(page);

    const text = await screenText(page);
    expect(text, "доля, которую сервер не посчитал, показана нулём").not.toMatch(ZERO_PERCENT);
    expect(text, "прочерка нет вовсе: значит, чем-то её всё-таки нарисовали").toContain("—");
  });

  test("посчитанная доля показана числом, а не прочерком", async ({
    companyPage: page,
  }) => {
    // Обратная сторона правила. Без неё «показывать прочерк всегда» проходило
    // бы предыдущую проверку и было бы такой же ложью, только в другую сторону.
    await page.goto("/analytics");
    await ready(page);

    expect(await screenText(page)).toMatch(/\d+(?:[.,]\d+)?\s*%/);
  });

  test("страница товаров держит то же правило", async ({ page, api, companyPage }) => {
    void companyPage;
    await api.scenario("analytics-unknown");
    await page.goto("/analytics/products");
    await expect(page.locator("main")).toContainText("Стол дубовый", { timeout: 20_000 });

    expect(await screenText(page)).not.toMatch(ZERO_PERCENT);
  });

  test("страница роликов держит то же правило", async ({ page, api, companyPage }) => {
    void companyPage;
    await api.scenario("analytics-unknown");
    await page.goto("/analytics/videos");
    await expect(page.locator("main")).toContainText("Сборка стола", { timeout: 20_000 });

    expect(await screenText(page)).not.toMatch(ZERO_PERCENT);
  });
});

test.describe("админка", () => {
  // Экраны аналитики одни на кабинет и админку, различие — область ссылок
  // (`lib/analytics-scope.ts`). Правило про `null` от области не зависит, и
  // разойтись эти две страницы могут только по недосмотру.
  test("админский двойник показывает то же самое", async ({ page, api, adminPage }) => {
    void adminPage;
    await api.scenario("analytics-unknown", "admin");
    await page.goto(`/admin/companies/${COMPANY_ID}/analytics`);
    await ready(page);

    expect(await screenText(page)).not.toMatch(ZERO_PERCENT);
  });
});

test.describe("сервис аналитики лежит", () => {
  test("кабинет остаётся на месте и объясняет словами", async ({
    page,
    api,
    companyPage,
  }) => {
    void companyPage;
    // 503 от аналитики — не критичный путь. Это не повод ни разлогинивать, ни
    // отдавать ошибку вместо всего кабинета: товары, заказы и профиль работают.
    await api.scenario("analytics-down");
    await page.goto("/analytics");

    await expect(page.getByText("Аналитика временно недоступна")).toBeVisible({
      timeout: 20_000,
    });
    expect(page.url()).toContain("/analytics");
    // Каркас кабинета обязан остаться: человек должен уйти отсюда в работающий
    // раздел, а не в никуда.
    await expect(page.locator('nav[aria-label="Разделы кабинета"]')).toBeAttached();
  });

  test("вместо чисел не показывают нули", async ({ page, api, companyPage }) => {
    void companyPage;
    await api.scenario("analytics-down");
    await page.goto("/analytics");
    await expect(page.getByText("Аналитика временно недоступна")).toBeVisible({
      timeout: 20_000,
    });

    expect(await screenText(page)).not.toMatch(ZERO_PERCENT);
  });
});

test("аналитика никуда не торчит вбок на телефоне", async ({ page, companyPage }) => {
  void companyPage;
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/analytics");
  await ready(page);

  await expectNoOverflow(page);
});
