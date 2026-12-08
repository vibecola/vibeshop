import type { Page } from "@playwright/test";

import { expect, test } from "./support";

/**
 * Покупатель с заказом к выдаче — `PICKUP_CUSTOMER` из
 * `fixtures/data/orders.mjs`. Повторён здесь, а не импортирован: спеки на TS,
 * а `allowJs` в сервисе выключен, и соседние спеки держат ожидания так же.
 */
const PICKUP_CUSTOMER = { code: "yizerum", name: "Иван Петров" };

/**
 * Сканер QR покупателя на /orders (NEC-515).
 *
 * Камеру и распознавание подменяем, и это подстановка ВХОДА, а не поведения:
 * поток приходит из холста, а встроенный детектор «видит» то, что тест положил
 * в `window.__scanValue`. Весь путь от `getUserMedia` через опрос кадров до
 * сужения списка при этом проходит настоящим кодом шторки и экрана.
 *
 * Чего набор НЕ проверяет: что jsQR читает настоящий QR с настоящей камеры.
 * Кодировщика QR в проекте нет, а тащить его ради одного теста — ставить
 * второй кодек рядом с тем, что в приложении. Это проверяется телефоном.
 */
async function fakeCamera(page: Page, mode: "ok" | "denied" = "ok"): Promise<void> {
  await page.addInitScript((how) => {
    const w = window as unknown as Record<string, unknown>;
    const tracks: MediaStreamTrack[] = [];
    w.__cameraTracks = tracks;
    w.__scanValue = null;

    Object.defineProperty(navigator, "mediaDevices", {
      configurable: true,
      value: {
        async getUserMedia() {
          if (how === "denied") throw new DOMException("Permission denied", "NotAllowedError");
          const canvas = document.createElement("canvas");
          canvas.width = 640;
          canvas.height = 480;
          const ctx = canvas.getContext("2d")!;
          // Холст отдаёт кадр только на перерисовке: без неё видео так и не
          // получило бы данных, и опрос ждал бы их вечно.
          let shade = 0;
          setInterval(() => {
            shade = (shade + 1) % 32;
            ctx.fillStyle = `rgb(${20 + shade}, 30, 40)`;
            ctx.fillRect(0, 0, canvas.width, canvas.height);
          }, 50);
          const stream = canvas.captureStream(20);
          tracks.push(...stream.getTracks());
          return stream;
        },
      },
    });

    class FakeDetector {
      static async getSupportedFormats() {
        return ["qr_code"];
      }
      async detect() {
        const value = w.__scanValue as string | null;
        return value ? [{ rawValue: value }] : [];
      }
    }
    w.BarcodeDetector = FakeDetector;
  }, mode);
}

const showToCamera = (page: Page, value: string) =>
  page.evaluate((v) => {
    (window as unknown as Record<string, unknown>).__scanValue = v;
  }, value);

test("QR из приложения сужает список до покупателя и открывает заказ к выдаче", async ({
  companyPage: page,
}) => {
  await fakeCamera(page);
  await page.goto("/orders");
  await expect(page.locator(".order-row").first()).toBeVisible();

  await page.getByRole("button", { name: "Сканировать QR", exact: true }).click();
  const sheet = page.getByRole("dialog", { name: "QR-код покупателя" });
  await expect(sheet).toBeVisible();

  await showToCamera(page, PICKUP_CUSTOMER.code);

  // Нашлось — шторка уходит сама, человеку нечего закрывать руками.
  await expect(sheet).toBeHidden();
  const bar = page.locator(".orders-customer-bar");
  await expect(bar).toContainText(PICKUP_CUSTOMER.name);
  await expect(bar).toContainText("2 заказа");
  await expect(bar).toContainText("1 к выдаче");
  await expect(page.locator(".order-row")).toHaveCount(2);

  // Готовый к выдаче стоит первым и открыт: за ним человек и подошёл.
  await expect(page).toHaveURL(/[?&]order=501\b/);

  // Камера выключена вместе со шторкой, а не оставлена гореть до ухода со
  // страницы.
  const live = await page.evaluate(() =>
    ((window as unknown as { __cameraTracks: MediaStreamTrack[] }).__cameraTracks).filter(
      (t) => t.readyState !== "ended",
    ).length,
  );
  expect(live, "дорожка камеры осталась включённой").toBe(0);

  await page.getByRole("button", { name: "Показать все заказы" }).click();
  await expect(bar).toBeHidden();
  await expect(page.getByRole("tablist", { name: "Состояние заказов" })).toBeVisible();
});

test("чужой QR и покупатель без заказов получают разные ответы", async ({
  companyPage: page,
}) => {
  await fakeCamera(page);
  await page.goto("/orders");
  await expect(page.locator(".order-row").first()).toBeVisible();
  await page.getByRole("button", { name: "Сканировать QR", exact: true }).click();
  const sheet = page.getByRole("dialog", { name: "QR-код покупателя" });

  await showToCamera(page, "https://example.com/p/abc");
  await expect(sheet.getByRole("status")).toContainText("Это не QR-код покупателя");

  // Семь букв — формат верный, но таких заказов у компании нет.
  await showToCamera(page, "qqqqqqq");
  await expect(sheet.getByRole("status")).toContainText("нет заказов в вашей компании");
  await expect(sheet).toBeVisible();
});

test("ручной сканер в русской раскладке находит покупателя", async ({ companyPage: page }) => {
  await fakeCamera(page, "denied");
  await page.goto("/orders");
  await expect(page.locator(".order-row").first()).toBeVisible();
  await page.getByRole("button", { name: "Сканировать QR", exact: true }).click();
  const sheet = page.getByRole("dialog", { name: "QR-код покупателя" });

  // Без камеры экран объясняет почему и оставляет путь через сканер.
  await expect(sheet.getByText("Нет доступа к камере")).toBeVisible();
  await expect(sheet.getByRole("button", { name: "Попробовать снова" })).toBeVisible();

  // Сканер штрихкодов печатает клавишами: при русской раскладке `yizerum`
  // приезжает как `ншяукгь`.
  const field = sheet.getByLabel("Код покупателя со сканера");
  await field.fill("ншяукгь");
  await field.press("Enter");

  await expect(sheet).toBeHidden();
  await expect(page.locator(".orders-customer-bar")).toContainText(PICKUP_CUSTOMER.name);
});
