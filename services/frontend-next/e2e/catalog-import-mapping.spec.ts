import { expect, test } from "./support";

/**
 * Очередь категорий — четвёртый сценарий приёмки NEC-544.
 *
 * Проверяем не «страница открылась», а что ответ доехал до сервера: заглушка
 * помнит записанное, и укоротившаяся очередь означает именно сохранение, а не
 * то, что строка спряталась в браузере.
 */
test("ответ в очереди сохраняется и очередь укорачивается", async ({
  companyPage: page,
}) => {
  await page.goto("/catalog-import/mapping");

  await expect(page.getByText("Обеденные")).toBeVisible();

  await page.getByRole("button", { name: "Выбрать полку" }).first().click();
  // Ищем внутри шторки: в сайдбаре кабинета есть переключатель аккаунта
  // «Мебельный дом», и подстрока «Мебель» без области находит и его.
  const sheet = page.getByRole("dialog");
  // «Мебель» — узел с детьми: нажатие раскрывает ветку, а не выбирает полку.
  await sheet.getByRole("button", { name: "Мебель" }).click();
  await sheet.getByRole("button", { name: "Столы" }).click();

  await expect(page.getByText("Обеденные")).toHaveCount(0);
  await expect(page.getByText("Барные")).toBeVisible();
});
