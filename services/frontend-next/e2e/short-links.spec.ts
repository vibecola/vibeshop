import { expect, test } from "./support";

/**
 * Короткие ссылки и партнёрский редирект.
 *
 * Их особенность в том, что главный потребитель — не человек, а превьюшник
 * мессенджера: он читает `og:*` из ответа сервера и страницу не исполняет
 * вовсе. Поэтому и проверяется здесь ответ сервера, а не то, что видно на
 * экране. Промах в этих тегах виден только в чужом чате, то есть не виден.
 *
 * Второе правило раздела важнее первого: **редирект партнёрской ссылки уходит
 * всегда**. Прежде ссылка вела в AppMetrica напрямую и работала при лежащем
 * сайте; теперь наш аптайм стал аптаймом всех партнёрских креативов, и любой
 * отказ здесь — потерянная установка, а не пустая страница.
 */

/** Токен вида `[0-9a-f]{8,64}` — иначе `REF_TOKEN_RE` его не примет. */
const REF = "a1b2c3d4";

// `/p/` здесь нет: найденный товар уводит на свою страницу, это проверяется ниже.
const PREFIXES = [
  { prefix: "c", title: "Компания" },
  { prefix: "e", title: "Специалист" },
  { prefix: "i", title: "Идея" },
  { prefix: "v", title: "Видео" },
];

test.describe("интерстишл открывается на всех префиксах", () => {
  for (const { prefix, title } of PREFIXES) {
    test(`/${prefix}/ — «${title}»`, async ({ page }) => {
      const res = await page.goto(`/${prefix}/found`);
      expect(res?.status()).toBe(200);

      // Видимая страница у всех префиксов одна и та же — предложение открыть
      // ссылку в приложении. Различается только карточка, и она в метаданных.
      await expect(page.getByRole("heading", { level: 1 })).toContainText(title);
      await expect(page.getByText("Откройте эту ссылку в приложении")).toBeVisible();
    });
  }
});

test.describe("карточка для мессенджера", () => {
  test("найденный товар уводит на свою страницу", async ({ page }) => {
    // Карточку для мессенджера теперь отдаёт страница товара: превьюшник идёт
    // по редиректу. Переход не проходится: страница товара ходит в api-server
    // по номеру, а фикстура отвечает только на код.
    const res = await page.context().request.get("/p/found", { maxRedirects: 0 });
    expect(res.status()).toBe(308);
    expect(res.headers()["location"]).toContain("/catalog/stol-dubovyy-yasen-101");
  });

  test("у неизвестного кода карточка родовая, а не «не найдено»", async ({ page }) => {
    // Родовая карточка префикса — это то, что делал `routers/shortlinks.py`.
    // Заголовок «Товар не найден» в чужом чате хуже отсутствия подробностей.
    const res = await page.goto("/p/нет-такого");
    expect(res?.status()).toBe(200);

    const title = await page.locator('meta[property="og:title"]').getAttribute("content");
    expect(title).toContain("Товар");
  });

  test("скрытая сущность притворяется отсутствующей", async ({ page }) => {
    // Разворачивать имя и фото непубличной компании в чужом чате мы не должны:
    // `is_published: false` отсекается раньше метаданных.
    await page.goto("/p/hidden");

    const title = await page.locator('meta[property="og:title"]').getAttribute("content");
    expect(title, "скрытая сущность попала в превью").not.toContain("Скрытый стол");
  });

  test("короткие ссылки закрыты от индексации", async ({ page }) => {
    // `/c/`, а не `/p/`: найденный товар отвечает редиректом, а у интерстишла
    // заголовок проверяется на обычном ответе.
    const res = await page.context().request.get("/c/found", { maxRedirects: 0 });
    expect(res.headers()["x-robots-tag"]).toContain("noindex");
  });
});

/**
 * Статья — единственный префикс, у которого есть страница на сайте.
 *
 * У остальных пяти видимая страница одна: предложение открыть ссылку в
 * приложении. Найденная статья вместо этого уводит на свою страницу
 * `/articles/{слова}-{id}`, и исходов у неё не два, а три.
 */
test.describe("статья: три исхода вместо двух", () => {
  test("найденная статья уводит на свою страницу, а не на интерстишл", async ({ page }) => {
    // Переход не проходится: страница статьи ходит в api-server по номеру, а
    // фикстура отвечает только на код. Проверяется то, что делает сама `/a/`.
    const res = await page.context().request.get("/a/found", { maxRedirects: 0 });
    expect(res.status()).toBe(308);
    expect(res.headers()["location"]).toContain("/articles/kak-vybrat-stoleshnitsu-5");
  });

  test("нет статьи — 404", async ({ page }) => {
    const res = await page.goto("/a/нет-такой");
    expect(res?.status()).toBe(404);
  });

  test("api-server молчит — не 404", async ({ page }) => {
    // Краулер, поймавший нас в такую минуту, выкинул бы живой адрес из индекса.
    // «Мы не знаем» и «этого нет» здесь обязаны различаться.
    const res = await page.goto("/a/unavailable");
    expect(res?.status()).toBe(200);
  });
});

test.describe("партнёрская ссылка", () => {
  test("уводит в трекер, а не на страницу", async ({ page }) => {
    const res = await page.context().request.get(`/r/${REF}`, { maxRedirects: 0 });
    expect(res.status()).toBeGreaterThanOrEqual(300);
    expect(res.headers()["location"]).toContain("appmetrica");
  });

  test("редирект уходит и при лежащем счётчике", async ({ page, api }) => {
    // Главное правило раздела. В худшем случае теряется подпись компании в
    // ссылке, а сама установка привяжется постбэком — отдельно и позже.
    await api.scenario("idle", "company", { referral: "down" });
    const res = await page.context().request.get(`/r/${REF}`, { maxRedirects: 0 });

    expect(res.status()).toBeGreaterThanOrEqual(300);
    expect(res.headers()["location"]).toContain("appmetrica");
  });

  test("неизвестный токен тоже уводит в трекер", async ({ page }) => {
    const res = await page.context().request.get("/r/не-токен", { maxRedirects: 0 });
    expect(res.status()).toBeGreaterThanOrEqual(300);
  });
});
