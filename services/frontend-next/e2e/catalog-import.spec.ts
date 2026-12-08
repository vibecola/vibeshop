import { expect, test } from "./support";

// Плитки ищем по меткам, а не по подписям: «На витрине» встречается ещё и в
// тексте карточки очереди категорий, и поиск по словам ловил обе.
test("пульт открывается и показывает три плитки", async ({ companyPage: page }) => {
  await page.goto("/catalog-import");

  await expect(page.getByTestId("tile-on-shelf")).toBeVisible();
  await expect(page.getByTestId("tile-updated")).toBeVisible();
  await expect(page.getByTestId("tile-missed")).toBeVisible();
});

test("неизвестный результат показан прочерком, а не нулём", async ({
  companyPage: page,
  api,
}) => {
  await api.scenario("unknown-stats");
  await page.goto("/catalog-import");

  // Ноль здесь означал бы «всё доехало», то есть прямую ложь о каталоге в
  // самом заметном месте экрана.
  await expect(page.getByTestId("tile-missed")).toHaveText("—");
});

// Запас по времени не от медленной машины: `onSync` делает один немедленный
// load(), а следующий автоматический опрос приходит по СТАРОМУ расписанию, до
// 15 секунд. Быстрый ритм (две секунды) включается только со следующего тика.
test("запущенная синхронизация проговаривает фазы", async ({ companyPage: page }) => {
  test.setTimeout(60_000);
  await page.goto("/catalog-import");

  await page.getByTitle("Синхронизировать сейчас").click();

  // Приёмка NEC-541: экран обязан СКАЗАТЬ, что работа идёт. Прежний опрос
  // обновлялся только когда работу уже видно, и короткий разбор не показывался
  // вовсе: компания видела молчащий экран и заводила лишние источники.
  await expect(page.getByText("Идёт сейчас")).toBeVisible();

  const steps = page.getByTestId("run-step");
  await expect(steps.filter({ hasText: "Разобрали" })).toHaveAttribute(
    "data-state",
    "now",
    { timeout: 25_000 },
  );
  await expect(steps.filter({ hasText: "Пишем в каталог" })).toHaveAttribute(
    "data-state",
    "now",
    { timeout: 25_000 },
  );
});

test("«не загрузилось» раскрывается по товарам с причиной", async ({
  companyPage: page,
  api,
}) => {
  await api.scenario("sync-with-errors");
  await page.goto("/catalog-import");

  await expect(page.getByTestId("tile-missed")).toHaveText("15");
  await page.getByTestId("tile-missed").click();

  // Приёмка NEC-542. Число без списка возвращает раздел туда, откуда его
  // вытаскивали: причину компания узнавала перепиской, а не экраном.
  await page.getByText("15 товаров: Не заполнена цена").click();

  await expect(page.getByText("Стол дубовый «Ясень»")).toBeVisible();
  await expect(page.getByText("ST-1802")).toBeVisible();
});
