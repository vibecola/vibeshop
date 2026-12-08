import { expect, expectNoOverflow, positionOf, test } from "./support";

/**
 * Верхний край: безопасная зона снаружи прокрутки и одна липкая полоса на два
 * состояния.
 *
 * Первый кадр здесь всегда правильный — ломается на прокрутке, то есть глазами
 * при беглой проверке не видно. Верхний отступ прокручиваемого блока лежит
 * ВНУТРИ его области прокрутки: содержимое проезжает под часы и батарею
 * установленного приложения, а `sticky top-0` прилипает туда же.
 *
 * `env(safe-area-inset-top)` не эмулирует ни один движок Playwright, и
 * подставить его как `--safe-bottom` нельзя: это не переменная, а функция.
 * Поэтому проверяется не величина зоны, а её МЕСТО — то, из-за чего ошибка и
 * случилась. Оно выражается числами и без выреза: у `<main>` не должно быть
 * своего верхнего отступа, его край не должен ехать при прокрутке, а липкая
 * полоса обязана липнуть к краю `<main>`, а не к краю окна.
 */

const PHONE = { width: 390, height: 844 };

test.use({ viewport: PHONE });

/**
 * Прокрутить область прокрутки кабинета: прокручивается `<main>`, а не окно.
 *
 * Присваиванием `scrollTop`, а не `scrollTo({ behavior: "instant" })`. Значение
 * `instant` WebKit не принимает, и весь вызов там уходил впустую: страница
 * оставалась на месте, липкая полоса честно не меняла фон, и проверка падала
 * на WebKit, оставаясь зелёной на двух других движках. Ровно та цена, за
 * которую и держат кроссбраузерный прогон, только заплаченная стендом.
 *
 * Возвращаем действительное смещение: не прокрутившаяся страница обязана
 * ронять тест громко, а не тихо проходить его как «фон не изменился».
 */
async function scrollMain(page: import("@playwright/test").Page, by: number) {
  const moved = await page.evaluate((amount) => {
    const main = document.querySelector("main");
    if (!main) return 0;
    main.scrollTop = amount;
    return main.scrollTop;
  }, by);
  expect(moved, "страница не прокрутилась: проверять нечего").toBeGreaterThan(4);
  return moved;
}

test("верхнего отступа у области прокрутки нет", async ({ companyPage: page }) => {
  await page.goto("/products");

  // Отступ стоит на колонке ВОКРУГ `<main>`. Появившись на самом `<main>`, он
  // тут же оказался бы внутри прокрутки — и содержимое поехало бы под строку
  // состояния на первом же движении пальца.
  const padding = await page.evaluate(() => {
    const main = document.querySelector("main");
    return main ? getComputedStyle(main).paddingTop : null;
  });
  expect(padding, "у <main> появился свой верхний отступ").toBe("0px");
});

/**
 * Открыть профиль и дождаться ЗАГРУЖЕННОЙ формы, а не скелетона.
 *
 * До подстановки данных страница короче экрана, и прокручивать там нечего:
 * замер на скелетоне показывал бы, что полоса не прилипла, — но не потому, что
 * она сломана, а потому, что её не двигали.
 */
async function openProfile(page: import("@playwright/test").Page) {
  await page.goto("/profile");
  await expect(page.getByPlaceholder("Например: Мебельная фабрика")).toBeVisible({
    timeout: 20_000,
  });
}

test("край области прокрутки не едет при прокрутке", async ({ companyPage: page }) => {
  await openProfile(page);

  const before = await page.evaluate(
    () => document.querySelector("main")!.getBoundingClientRect().top,
  );
  await scrollMain(page, 400);
  const after = await page.evaluate(
    () => document.querySelector("main")!.getBoundingClientRect().top,
  );

  // На этот край опираются пороги липких полос в карточке товара и в детали
  // заказа. Поехав, он увёл бы за собой все их замеры разом.
  expect(after, "верх содержимого сместился на прокрутке").toBeCloseTo(before, 0);
});

test.describe("липкая полоса профиля", () => {
  test("полоса одна и она липкая", async ({ companyPage: page }) => {
    await openProfile(page);

    const bar = page.getByTestId("profile-top-bar");
    await expect(bar).toBeVisible();
    expect(await positionOf(bar)).toBe("sticky");
    // Двумя полосами на два состояния это разъехалось бы на первой же правке
    // отступа — так уже было на `/products`.
    await expect(page.getByTestId("profile-top-bar")).toHaveCount(1);
  });

  test("полоса липнет к верху содержимого, а не к верху окна", async ({
    companyPage: page,
  }) => {
    await openProfile(page);
    const bar = page.getByTestId("profile-top-bar");
    await expect(bar).toBeVisible();

    await scrollMain(page, 600);

    const [barTop, mainTop] = await page.evaluate(() => {
      const main = document.querySelector("main")!;
      const header = main.querySelector('[data-testid="profile-top-bar"]')!;
      return [header.getBoundingClientRect().top, main.getBoundingClientRect().top];
    });
    expect(barTop, "полоса прилипла не к тому краю").toBeCloseTo(mainTop, 0);
  });

  test("полоса получает фон, только когда под ней поехало", async ({
    companyPage: page,
  }) => {
    await openProfile(page);
    const bar = page.getByTestId("profile-top-bar");
    await expect(bar).toBeVisible();

    // Прозрачная полоса над непрокрученной страницей — это просто ряд под
    // заголовком. Фон ей нужен ровно тогда, когда под ней есть чему проезжать.
    const quiet = await bar.evaluate((el) => getComputedStyle(el).borderBottomColor);
    await scrollMain(page, 600);
    await expect
      .poll(async () => bar.evaluate((el) => getComputedStyle(el).borderBottomColor))
      .not.toBe(quiet);
  });

  test("полоса не уезжает вместе со страницей", async ({ companyPage: page }) => {
    // `sticky` не выходит за пределы родителя: стоило бы полосе оказаться не
    // прямым ребёнком колонки страницы, и она уехала бы вверх вместе с той
    // секцией, внутри которой очутилась.
    await openProfile(page);
    const bar = page.getByTestId("profile-top-bar");
    await expect(bar).toBeVisible();

    await scrollMain(page, 2_000);
    await expect(bar).toBeVisible();
  });

  test("страница профиля никуда не торчит вбок", async ({ companyPage: page }) => {
    await openProfile(page);
    await expectNoOverflow(page);
  });
});
