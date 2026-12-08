import {
  expect,
  expectInViewport,
  expectNoOverflow,
  expectSitsOn,
  expectStackedAbove,
  positionOf,
  test,
} from "./support";

/**
 * Нижний край экрана: панель, липкая полоса и поправка на безопасную зону.
 *
 * Ошибка тут повторилась на четырёх экранах подряд, и каждый раз это была одна
 * и та же ошибка — одна и та же высота, посчитанная дважды. Полоса со своим
 * отступом под панель зависает в воздухе посреди формы; полоса без него, но
 * `fixed` вместо `sticky`, прячется под панелью целиком.
 *
 * Проверяется числами, а не картинкой. Разницу движков в сглаживании шрифтов
 * такой тест не замечает, а поломку раскладки замечает на любом — и на том, где
 * её ещё не видели.
 *
 * Безопасную зону подставляет сам тест: `env(safe-area-inset-*)` не эмулирует
 * ни один движок Playwright, и без подстановки поправка всегда была бы нулём,
 * то есть проверялся бы единственный случай, в котором ошибиться нельзя.
 */

const PHONE = { width: 390, height: 844 };
const NAV = 'nav[aria-label="Разделы кабинета"]';

/** Высота индикатора «домой» на iPhone. Подставляется как вход, которого в настольном браузере нет. */
const SAFE_BOTTOM = 34;

test.use({ viewport: PHONE });

async function withSafeArea(page: import("@playwright/test").Page) {
  await page.addStyleTag({
    content: `:root { --safe-bottom: ${SAFE_BOTTOM}px; }`,
  });
}

test.describe("панель кабинета", () => {
  test("панель стоит на нижнем крае и целиком видна", async ({ companyPage: page }) => {
    await page.goto("/products");
    await withSafeArea(page);

    const nav = page.locator(NAV);
    await expect(nav).toBeVisible();
    await expectInViewport(nav);
  });

  test("последняя строка списка доезжает выше панели", async ({ companyPage: page }) => {
    // Панель непрозрачна и висит поверх содержимого. Не укоротив область
    // прокрутки, до конца списка нельзя долистать вовсе.
    await page.goto("/products");
    await withSafeArea(page);

    const room = await page.evaluate(() => {
      const main = document.querySelector("main");
      if (!main) return null;
      return Number.parseFloat(getComputedStyle(main).paddingBottom);
    });
    expect(room, "у <main> нет запаса под панель").not.toBeNull();

    const nav = await page.locator(NAV).boundingBox();
    expect(room!, "запас меньше самой панели: до низа списка не долистать").toBeGreaterThanOrEqual(
      nav!.height - 1,
    );
  });

  test("страница никуда не торчит вбок", async ({ companyPage: page }) => {
    await page.goto("/products");
    await expectNoOverflow(page);
  });
});

test.describe("липкая полоса сохранения", () => {
  test("полоса липкая, а не прибитая к окну", async ({ companyPage: page }) => {
    // `fixed bottom-0` отмеряется от края ОКНА, где уже стоит панель, и полоса
    // прячется под ней целиком. `sticky` считается от области прокрутки
    // `<main>`, а её каркас уже укоротил.
    await page.goto("/profile");
    const bar = page.getByTestId("save-bar");
    await expect(bar).toBeAttached({ timeout: 15_000 });
    expect(await positionOf(bar)).toBe("sticky");
  });

  test("полоса стоит вплотную на панели, а не парит над ней", async ({
    companyPage: page,
  }) => {
    await page.goto("/profile");
    await withSafeArea(page);

    const name = page.getByPlaceholder("Например: Мебельная фабрика");
    await expect(name).toBeVisible({ timeout: 15_000 });
    await name.fill("Мебельный дом и сыновья");

    const bar = page.getByTestId("save-bar");
    await expect(bar).toHaveAttribute("data-dirty", "yes");

    // Обе половины одной ошибки сразу: заехала под панель — падает первая
    // проверка, повисла в воздухе со своим отступом — вторая.
    const nav = page.locator(NAV);
    await expectStackedAbove(bar, nav);
    await expectSitsOn(bar, nav);
  });

  test("кнопка «Сохранить» доступна пальцу, а не спрятана под панелью", async ({
    companyPage: page,
  }) => {
    await page.goto("/profile");
    await withSafeArea(page);

    const name = page.getByPlaceholder("Например: Мебельная фабрика");
    await expect(name).toBeVisible({ timeout: 15_000 });
    await name.fill("Мебельный дом и сыновья");

    const save = page.getByRole("button", { name: "Сохранить" });
    await expectInViewport(save);
    await expectStackedAbove(save, page.locator(NAV));
  });
});
