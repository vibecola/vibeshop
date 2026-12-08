import { expect, test } from "./support";

test("ширина, цвет и бренд вместе сужают выдачу и сбрасываются отдельно", async ({
  adminPage,
}) => {
  const productRequests: Record<string, unknown>[] = [];
  await adminPage.route("**/api/search", async (route) => {
    const { searches } = route.request().postDataJSON();
    const results = searches.map((branch: Record<string, unknown>) => {
      if (branch.collection !== "products") return { hits: [], found: 0 };

      if (branch.per_page === 20) productRequests.push(branch);
      const width = Array.isArray(branch.attributes)
        ? branch.attributes.find((attribute) => attribute.field === "fn_shirina")
        : undefined;
      const sofaType = Array.isArray(branch.attributes)
        ? branch.attributes.find((attribute) => attribute.field === "f_tip_divana")
        : undefined;
      const sofaSearch = branch.q === "диван";
      const found = !sofaSearch ? 42 : sofaType ? 4 : width ? (width.max === 1000 ? 0 : 16) : branch.attributes ? 29 : branch.brands ? 158 : 376;
      return {
        hits: [],
        found,
        facet_counts: [
          { field_name: "category_name", counts: found ? [{ value: sofaSearch ? "Диваны" : "Кровати", count: found }] : [] },
          { field_name: "brand", counts: [{ value: "Son and Sova", count: 158 }] },
          ...(Array.isArray(branch.facet_attributes) && branch.facet_attributes.includes("f_tsvet")
            ? [{ field_name: "f_tsvet", counts: [{ value: "Серый", count: 36 }] }]
            : []),
          ...(Array.isArray(branch.facet_attributes) && branch.facet_attributes.includes("fn_shirina")
            ? [{ field_name: "fn_shirina", counts: [], stats: { min: 1800, max: 3315 } }]
            : []),
          ...(sofaSearch && Array.isArray(branch.facet_attributes) && branch.facet_attributes.includes("f_tip_divana")
            ? [{ field_name: "f_tip_divana", counts: [{ value: "Угловой", count: 4 }] }]
            : []),
        ],
      };
    });
    await route.fulfill({ json: { results } });
  });

  await adminPage.goto("/admin/app-search");
  await adminPage.getByRole("searchbox").fill("диван");
  await adminPage.getByRole("searchbox").press("Enter");
  await adminPage.getByRole("button", { name: /^Товары/ }).click();
  await expect(adminPage.getByText("Найдено 376")).toBeVisible();
  await adminPage.getByRole("button", { name: /^Son and Sova/ }).click();
  await expect(adminPage.getByText("Найдено 158")).toBeVisible();

  const gray = adminPage.getByRole("button", { name: /^Серый/ });
  await gray.click();
  await expect(adminPage.getByText("Найдено 29")).toBeVisible();
  expect(productRequests.at(-1)).toMatchObject({
    q: "диван",
    brands: ["Son and Sova"],
    attributes: [{ field: "f_tsvet", values: ["Серый"] }],
    facet_attributes: ["f_tsvet", "fn_shirina", "f_tip_divana"],
    page: 1,
  });

  const min = adminPage.getByRole("spinbutton", { name: "Ширина от, см" });
  const max = adminPage.getByRole("spinbutton", { name: "Ширина до, см" });
  const applyWidth = adminPage.getByRole("button", { name: "Применить ширину" });
  await min.fill("200");
  await max.fill("100");
  await expect(applyWidth).toBeDisabled();
  await max.fill("260");
  await applyWidth.click();
  await expect(adminPage.getByText("Найдено 16")).toBeVisible();
  const corner = adminPage.getByRole("button", { name: /^Угловой/ });
  await corner.click();
  await expect(adminPage.getByText("Найдено 4")).toBeVisible();
  expect(productRequests.at(-1)).toMatchObject({
    attributes: [
      { field: "f_tsvet", values: ["Серый"] },
      { field: "fn_shirina", min: 2000, max: 2600 },
      { field: "f_tip_divana", values: ["Угловой"] },
    ],
  });
  await corner.click();
  await expect(adminPage.getByText("Найдено 16")).toBeVisible();
  expect(productRequests.at(-1)).toMatchObject({
    q: "диван",
    brands: ["Son and Sova"],
    category_ids: [412],
    attributes: [
      { field: "f_tsvet", values: ["Серый"] },
      { field: "fn_shirina", min: 2000, max: 2600 },
    ],
  });
  await min.clear();
  await max.fill("100");
  await applyWidth.click();
  await expect(adminPage.getByText("Найдено 0")).toBeVisible();
  expect(productRequests.at(-1)?.attributes).toContainEqual({ field: "fn_shirina", max: 1000 });
  await adminPage.getByRole("button", { name: "Сбросить ширину" }).click();
  await expect(adminPage.getByText("Найдено 29")).toBeVisible();
  expect(productRequests.at(-1)?.attributes).toEqual([{ field: "f_tsvet", values: ["Серый"] }]);

  await gray.click();
  await expect(adminPage.getByText("Найдено 158")).toBeVisible();
  expect(productRequests.at(-1)).toMatchObject({ q: "диван", brands: ["Son and Sova"] });
  expect(productRequests.at(-1)).not.toHaveProperty("attributes");

  await min.fill("200");
  await applyWidth.click();
  await expect(adminPage.getByText("Найдено 16")).toBeVisible();
  await corner.click();
  await expect(adminPage.getByText("Найдено 4")).toBeVisible();
  await adminPage.getByRole("searchbox").fill("кровать");
  await adminPage.getByRole("searchbox").press("Enter");
  await expect(adminPage.getByText("Найдено 42")).toBeVisible();
  await expect(min).toHaveCount(0);
  await expect(corner).toHaveCount(0);
  expect(productRequests.at(-1)).toMatchObject({ q: "кровать", brands: ["Son and Sova"] });
  expect(productRequests.at(-1)).not.toHaveProperty("attributes");
  expect(productRequests.at(-1)).not.toHaveProperty("category_ids");
});

test("фильтр ширины рулонных обоев сохраняет категорию и цвет", async ({ adminPage }) => {
  const productRequests: Record<string, unknown>[] = [];
  await adminPage.route("**/api/search", async (route) => {
    const { searches } = route.request().postDataJSON();
    const results = searches.map((branch: Record<string, unknown>) => {
      if (branch.collection !== "products") return { hits: [], found: 0 };
      if (branch.per_page === 20) productRequests.push(branch);
      const attributes = Array.isArray(branch.attributes) ? branch.attributes : [];
      const width = attributes.find((attribute) => attribute.field === "fn_shirina");
      const color = attributes.find((attribute) => attribute.field === "f_tsvet");
      const found = width ? 18 : color ? 80 : 2656;
      return {
        hits: [],
        found,
        facet_counts: [
          { field_name: "category_name", counts: [{ value: "Рулонные обои", count: found }] },
          { field_name: "f_tsvet", counts: [{ value: "Серый", count: 80 }] },
          { field_name: "fn_shirina", counts: [], stats: { min: 460, max: 1060 } },
        ],
      };
    });
    await route.fulfill({ json: { results } });
  });

  await adminPage.goto("/admin/app-search");
  await adminPage.getByRole("searchbox").fill("рулонные обои");
  await adminPage.getByRole("searchbox").press("Enter");
  await adminPage.getByRole("button", { name: /^Товары/ }).click();
  await adminPage.getByRole("button", { name: /^Серый/ }).click();
  await expect(adminPage.getByText("Найдено 80")).toBeVisible();

  await adminPage.getByRole("spinbutton", { name: "Ширина от, см" }).fill("52");
  await adminPage.getByRole("spinbutton", { name: "Ширина до, см" }).fill("53");
  await adminPage.getByRole("button", { name: "Применить ширину" }).click();
  await expect(adminPage.getByText("Найдено 18")).toBeVisible();
  expect(productRequests.at(-1)).toMatchObject({
    category_ids: [572],
    attributes: [
      { field: "f_tsvet", values: ["Серый"] },
      { field: "fn_shirina", min: 520, max: 530 },
    ],
  });
});
