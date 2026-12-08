import { expect, test } from "./support";

const job = {
  id: "8",
  generation_type: "tryon",
  status: "completed",
  created_at: "2026-12-04T10:00:00Z",
  thumbnail_url: "/history-test.svg",
};
const prompt = "Keep the room layout.\nPlace the chair inside the marked area.";

for (const width of [1440, 390]) {
  test(`история и просмотр генерации при ширине ${width}`, async ({ adminPage }) => {
    let resultDeleted = false;
    await adminPage.setViewportSize({ width, height: 900 });
    await adminPage.context().grantPermissions(["clipboard-read", "clipboard-write"]);
    await adminPage.route("**/history-test.svg", (route) =>
      route.fulfill({
        contentType: "image/svg+xml",
        body: '<svg xmlns="http://www.w3.org/2000/svg" width="600" height="400"><rect width="100%" height="100%" fill="silver"/></svg>',
      }),
    );
    await adminPage.route("**/api/admin/photo-generation/jobs*", (route) => {
      const { searchParams } = new URL(route.request().url());
      const next = searchParams.has("before_id");
      return route.fulfill({
        json: { items: [next ? { ...job, id: "7" } : job], next_before_id: next ? null : "8" },
      });
    });
    await adminPage.route("**/api/admin/photo-generation/jobs/8", (route) =>
      route.fulfill({
        json: {
          ...job,
          prompt,
          prompt_submitted: true,
          model: "image-model",
          mode: "interior",
          inputs: resultDeleted ? [] : [
            { role: "source", url: "/history-test.svg" },
            { role: "markup", url: "/history-test.svg" },
            ...(width >= 600 ? [{ role: "reference", url: "/history-test.svg" }] : []),
          ],
          inputs_complete: true,
          tryon_products: resultDeleted ? [] : [
            { product_id: 41, name: "Кресло", image_url: "/history-test.svg", input_index: width >= 600 ? 2 : null },
            ...(width < 600 ? [{ product_id: 29, name: null, image_url: null, input_index: null }] : []),
          ],
          result_url: resultDeleted ? null : "/history-test.svg",
          result_deleted: resultDeleted,
          error: null,
        },
      }),
    );

    await adminPage.goto("/admin/ai-generation");
    await adminPage.getByRole("link", { name: "История" }).click();
    await adminPage.getByRole("button", { name: "Далее" }).click();
    await expect(adminPage.getByRole("button", { name: /#7/ })).toBeVisible();
    await adminPage.getByRole("button", { name: "Назад" }).click();
    const filterRequest = adminPage.waitForRequest("**/api/admin/photo-generation/jobs?generation_type=tryon");
    await adminPage.getByRole("button", { name: "Тип генерации" }).click();
    await adminPage.getByRole("option", { name: "Примерка" }).click();
    await filterRequest;
    const request = adminPage.waitForRequest("**/api/admin/photo-generation/jobs?id=8&generation_type=tryon");
    await adminPage.getByRole("searchbox", { name: "Номер генерации" }).fill("8");
    await adminPage.getByRole("searchbox", { name: "Номер генерации" }).press("Enter");
    await request;
    await adminPage.getByRole("button", { name: /#8/ }).click();
    const original = adminPage.getByRole("button", { name: "Открыть исходное фото" });
    const result = adminPage.getByRole("button", { name: "Открыть результат" });
    await expect(original).toBeVisible();
    await expect(result).toBeVisible();
    const products = adminPage.getByRole("region", { name: "Товары в примерке" });
    await expect(products.getByText("Рамка 1 · Кресло")).toBeVisible();
    if (width < 600) {
      await expect(products.getByText("Рамка 2 · Товар #29")).toBeVisible();
      await expect(products.getByText("Фото из каталога")).toBeVisible();
    }
    await expect(adminPage.getByText("Референс в запросе №3")).toHaveCount(0);
    await products.getByRole("button", { name: "Открыть: Рамка 1 · Кресло" }).click();
    await expect(adminPage.getByRole("dialog")).toBeVisible();
    await adminPage.keyboard.press("Escape");
    const [a, b] = await Promise.all([original.boundingBox(), result.boundingBox()]);
    expect(a && b && (width < 600 ? a.y < b.y : a.x < b.x)).toBe(true);
    await adminPage.getByRole("button", { name: "Копировать промпт" }).click();
    await expect(adminPage.getByText("Промпт скопирован")).toBeVisible();
    const clipboard = await adminPage.evaluate(() => navigator.clipboard.readText());
    // Системный буфер Windows преобразует переводы строк в CRLF.
    expect(clipboard.replace(/\r\n/g, "\n")).toBe(prompt);
    await original.click();
    await expect(adminPage.getByRole("dialog")).toBeVisible();
    await adminPage.keyboard.press("Escape");
    await expect(adminPage.getByRole("dialog")).toBeHidden();
    if (width < 600) {
      await adminPage.getByRole("button", { name: "К списку" }).click();
      resultDeleted = true;
      await adminPage.getByRole("button", { name: /#8/ }).click();
      await expect(adminPage.getByText("Результат удалён пользователем")).toBeVisible();
      await expect(original).toHaveCount(0);
      await expect(products).toHaveCount(0);
    }
  });
}
