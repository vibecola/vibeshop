import { expect, test } from "./support";

for (const section of ["companies", "specialists"]) {
  test(`выгрузка Excel из раздела ${section}`, async ({ adminPage }) => {
    await adminPage.route("**/api/admin/content-gaps.xlsx", (route) =>
      route.fulfill({
        contentType: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers: { "content-disposition": 'attachment; filename="content-gaps.xlsx"' },
        body: "xlsx fixture",
      }),
    );

    await adminPage.goto(`/admin/${section}`);

    const download = adminPage.waitForEvent("download");
    await adminPage.getByRole("button", { name: "Скачать Excel" }).click();
    expect((await download).suggestedFilename()).toBe("content-gaps.xlsx");
  });
}
