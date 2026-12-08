import { expect, test } from "./support";

/**
 * Барьеры индексации живьём.
 *
 * `npm run test:seo` сверяет два СПИСКА в исходниках — что `X-Robots-Tag` из
 * middleware и `Disallow` в robots.txt собраны из одного `public-pages.ts`. Чего
 * он не знает: доезжает ли заголовок до ответа. Промах здесь не виден вообще
 * ничем — страница работает, а заголовка на ней нет, и узнают об этом по чужому
 * запросу в выдаче через месяц. Так и потерялся `/admin/typesense/reindex`.
 *
 * Ответы читаются запросом без исполнения страницы: проверяется заголовок, а
 * заголовок — это ответ сервера, и браузер к нему ничего не добавляет.
 */

const NOINDEX = "noindex";

async function headerOf(page: import("@playwright/test").Page, path: string) {
  const res = await page.context().request.get(path, { maxRedirects: 0 });
  return { status: res.status(), robots: res.headers()["x-robots-tag"] ?? null };
}

test.describe("непубличное закрыто", () => {
  // Список из `lib/public-pages.ts` наизнанку: по одному представителю на
  // каждый вид непубличной поверхности. Перечислять все тридцать адресов
  // незачем — это работа `test:seo`, здесь проверяется сам механизм.
  for (const path of ["/login", "/account", "/forgot-password", "/account-disabled"]) {
    test(`${path} получает X-Robots-Tag`, async ({ page }) => {
      const { robots } = await headerOf(page, path);
      expect(robots, `${path} уходит в индекс`).toContain(NOINDEX);
    });
  }

  test("кабинет закрыт даже когда уводит на вход", async ({ page }) => {
    // Ответ-редирект — тоже ответ, и заголовок на нём обязан быть: краулер
    // видит именно его.
    const { status, robots } = await headerOf(page, "/orders");
    expect(status).toBe(307);
    expect(robots).toContain(NOINDEX);
  });
});

test.describe("публичное открыто", () => {
  for (const path of ["/", "/about", "/contact", "/privacy", "/download"]) {
    test(`${path} заголовка не получает`, async ({ page }) => {
      const { robots } = await headerOf(page, path);
      expect(robots, `${path} выпал из индекса`).toBeNull();
    });
  }

  test("robots.txt и sitemap.xml сами не закрыты", async ({ page }) => {
    // Они не страницы, но закрывать их от краулера незачем — иначе он не
    // прочитает собственно правила.
    expect((await headerOf(page, "/robots.txt")).robots).toBeNull();
    expect((await headerOf(page, "/sitemap.xml")).robots).toBeNull();
  });
});

test.describe("редиректы из конфига", () => {
  // `redirects()` срабатывает РАНЬШЕ middleware: заголовка эти адреса не
  // получают вовсе, и закрыть их можно только `Disallow`. Что каждый из них там
  // перечислен, сторожит `test:seo`; здесь проверяется вторая половина того же
  // факта — что заголовка на них правда нет, то есть `Disallow` не запасной
  // барьер, а единственный.
  for (const path of ["/admin", "/company"]) {
    test(`${path} уходит редиректом без заголовка`, async ({ page }) => {
      const { status, robots } = await headerOf(page, path);
      expect(status).toBe(307);
      expect(robots, "заголовок появился: значит, порядок обработки изменился").toBeNull();
    });
  }

  test("robots.txt закрывает то, чему заголовок не достался", async ({ page }) => {
    const res = await page.context().request.get("/robots.txt");
    const body = await res.text();
    for (const path of ["/admin", "/company", "/main-beta"]) {
      expect(body, `${path} не закрыт ничем`).toContain(`Disallow: ${path}`);
    }
  });
});

test("неизвестный адрес отдаёт фирменную 404 со статусом 404", async ({ page }) => {
  // Статус важнее вида: страница с текстом «не найдено» и кодом 200 уходит в
  // индекс как обычная.
  const res = await page.goto("/такой-страницы-нет");
  expect(res?.status()).toBe(404);
  await expect(page.getByText("Страница не найдена")).toBeVisible();
});
