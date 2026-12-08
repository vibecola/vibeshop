import { test as base, expect, type Locator, type Page } from "@playwright/test";

// Порт задаёт playwright.config.ts и кладёт в окружение: один номер на набор.
const FIXTURE = `http://127.0.0.1:${process.env.FIXTURE_PORT ?? "8477"}`;

/**
 * Браузерные `/api/**` уходят в ту же заглушку, что и серверный гейт.
 *
 * Это перенаправление запроса, а не подмена ответа: в проде эти адреса разводит
 * nginx, которого в прогоне нет, и без этого они упёрлись бы в 404 от Next.
 * Держать фикстуры в двух местах нельзя — сервер и браузер должны видеть одну
 * компанию, иначе тест сторожит расхождение, которого в проде не бывает.
 */
async function routeApi(page: Page): Promise<void> {
  await page.route("**/api/**", (route) => {
    const url = new URL(route.request().url());
    return route.continue({ url: `${FIXTURE}${url.pathname}${url.search}` });
  });
}

/**
 * Кука сессии в браузерном контексте.
 *
 * Без неё `apiGetAuthed` возвращает `unauthorized`, НЕ спрашивая api-server
 * вовсе (`src/lib/api.ts`), и гейт уводит на вход раньше, чем заглушка успеет
 * что-либо ответить. Значение произвольное: подпись проверяет настоящий
 * api-server, а заглушка отвечает всем. Тот же приём, что в
 * `services/frontend/tests/e2e/conftest.py`, только без похода за токеном.
 *
 * Домен без порта — и это не небрежность, а условие работы всей схемы: куки
 * портов не различают, поэтому одна кука на `127.0.0.1` видна и приложению на
 * 3099, и заглушке на 8477.
 */
async function addSessionCookie(page: Page): Promise<void> {
  await page.context().addCookies([
    {
      name: "access_token",
      value: "e2e-token",
      domain: "127.0.0.1",
      path: "/",
      httpOnly: true,
      sameSite: "Lax",
    },
  ]);
}

/** Поля состояния заглушки, которые тест вправе задать напрямую. */
export type ScenarioOptions = Record<string, string | number | boolean>;

type Api = {
  /**
   * Сбросить состояние заглушки и задать новое.
   *
   * `name` — именованный набор полей из `state.mjs`, `options` — что дослать
   * поверх него. Второе нужно, чтобы новый случай не требовал нового имени:
   * имён иначе становится больше, чем тестов.
   */
  scenario: (
    name: string,
    role?: "company" | "specialist" | "admin",
    options?: ScenarioOptions,
  ) => Promise<void>;
  /** Сколько раз спросили каждый адрес: ключи вида `POST /api/auth/refresh`. */
  calls: () => Promise<Record<string, number>>;
};

/**
 * Отметка «куку обновляли тогда-то» — общая на весь origin (`auth-client.ts`).
 *
 * Ею `SessionGuard` считает следующий срок. Подставив её состаренной ровно на
 * столько, чтобы до срока осталось несколько секунд, тест получает настоящее
 * плановое обновление вместо часа ожидания — и получает его во всех вкладках
 * сразу, то есть ту самую гонку, ради которой лок и написан.
 *
 * Это подстановка ВХОДА, а не подмена поведения: считает срок по-прежнему сам
 * `SessionGuard` своей формулой.
 */
const REFRESH_STAMP_KEY = "buildshop:auth:refreshed-at";
const REFRESH_EVERY_MS = 45 * 60_000;

export async function seedRefreshDueIn(page: Page, ms: number): Promise<void> {
  await page.addInitScript(
    ([key, every, due]) => {
      try {
        localStorage.setItem(key as string, String(Date.now() - (every as number) + (due as number)));
      } catch {
        /* приватный режим: тест на такой вкладке просто не про расписание */
      }
    },
    [REFRESH_STAMP_KEY, REFRESH_EVERY_MS, ms] as const,
  );
}

/**
 * Вторая вкладка того же браузера: куки и localStorage у неё общие с первой.
 *
 * Ровно так в проде выглядит «вышел в одной вкладке, а другая осталась
 * открытой». Маршруты к заглушке у Playwright заводятся на страницу, а не на
 * контекст, поэтому новой вкладке их нужно завести заново.
 */
export async function openTab(page: Page): Promise<Page> {
  const tab = await page.context().newPage();
  await routeApi(tab);
  return tab;
}

/**
 * Вход, сделанный в этой вкладке, глазами соседних: запись того же вида, что
 * оставляет `redirectAfterAuth` в `auth-client.ts`.
 *
 * Настоящий вход через форму здесь не пройти: у него капча и ручка `/api/auth`,
 * которой в заглушке нет. Вход другим аккаунтом в заглушке и вовсе не
 * выразить: личность у неё одна на прогон. Поэтому подставляется запись, а
 * отвечает на неё соседняя вкладка своим настоящим кодом. Выход подставлять не
 * нужно: его тест нажимает по-настоящему.
 */
const AUTH_SIGNAL_KEY = "buildshop:auth:signal";

export async function announceLogin(page: Page, userId: number): Promise<void> {
  await page.evaluate(
    ([key, id]) => {
      localStorage.setItem(key as string, JSON.stringify({ kind: "login", userId: id, at: Date.now() }));
    },
    [AUTH_SIGNAL_KEY, userId] as const,
  );
}

/**
 * Вкладка старого Safari: Web Locks там нет, и `tryRefreshToken` обязан уйти
 * запасным путём, а не упасть. Запасной путь в `auth-client.ts` написан ровно
 * под этот случай, и проверить его больше нечем — все три движка Playwright
 * Web Locks поддерживают.
 */
export async function withoutWebLocks(page: Page): Promise<void> {
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "locks", { get: () => undefined, configurable: true });
  });
}

type Fixtures = {
  api: Api;
  companyPage: Page;
  expertPage: Page;
  /** Мастер: разделов меньше, нижней панели нет, на телефоне бургер. */
  masterPage: Page;
  adminPage: Page;
  /**
   * Куда гейт уводит с этого адреса. `null` — никуда, страница отдалась сама.
   *
   * Через `request`, а не через `page.goto`, намеренно. Гейт отвечает 307 с
   * `Location`, и это ответ СЕРВЕРА: браузер его выполнит и покажет уже
   * следующую страницу, а гостя вдобавок уведёт на `/api/auth/web-session`,
   * которого в Next нет вовсе. Читая заголовок, тест видит решение гейта, а не
   * последствия его исполнения.
   */
  gate: (path: string) => Promise<string | null>;
};

export const test = base.extend<Fixtures>({
  api: async ({ request }, use) => {
    await use({
      async scenario(name, role, options) {
        const params = new URLSearchParams({ name });
        if (role) params.set("role", role);
        for (const [key, value] of Object.entries(options ?? {})) {
          params.set(key, String(value));
        }
        const res = await request.post(`${FIXTURE}/__scenario?${params}`);
        // Опечатка в имени поля иначе тихо ничего не меняет, и тест зеленеет
        // по неверной причине.
        expect(res.ok(), await res.text()).toBeTruthy();
      },
      async calls() {
        const res = await request.get(`${FIXTURE}/__calls`);
        return (await res.json()) as Record<string, number>;
      },
    });
  },

  companyPage: async ({ page, api }, use) => {
    await api.scenario("idle", "company");
    await addSessionCookie(page);
    await routeApi(page);
    await use(page);
  },

  expertPage: async ({ page, api }, use) => {
    await api.scenario("specialist");
    await addSessionCookie(page);
    await routeApi(page);
    await use(page);
  },

  masterPage: async ({ page, api }, use) => {
    await api.scenario("master");
    await addSessionCookie(page);
    await routeApi(page);
    await use(page);
  },

  adminPage: async ({ page, api }, use) => {
    await api.scenario("idle", "admin");
    await addSessionCookie(page);
    await routeApi(page);
    await use(page);
  },

  gate: async ({ page }, use) => {
    await use(async (path) => {
      const res = await page.context().request.get(path, { maxRedirects: 0 });
      return res.headers()["location"] ?? null;
    });
  },
});

/**
 * Выйти из аккаунта так, как это делает человек: шапка сайдбара (имя и
 * логотип), затем «Выйти» во всплывшем меню (NEC-584). Отдельной кнопки
 * выхода в сайдбаре нет: она стоит у аккаунта, из которого выходят.
 */
export async function signOut(page: Page): Promise<void> {
  await page.locator('aside [aria-haspopup="menu"]').click();
  await page.getByRole("menu", { name: "Аккаунты" }).getByRole("button", { name: "Выйти" }).click();
}

/**
 * Кука для запросов гейта. Отдельно от `companyPage`, потому что половина
 * проверок гейта — про гостя, а гость это именно отсутствие куки.
 */
export async function signIn(page: Page): Promise<void> {
  await addSessionCookie(page);
}

/* ------------------------------------------------------------------ */
/* Инварианты вёрстки                                                  */
/* ------------------------------------------------------------------ */

/**
 * Помощники здесь, а не по месту, потому что это одни и те же четыре вопроса на
 * каждом экране, и заданные по-разному они разойдутся в допусках. Формулировки
 * числовые намеренно: разницу движков в сглаживании шрифтов такой тест не
 * замечает, а настоящую поломку раскладки замечает на любом.
 *
 * Допуск в один пиксель везде один и тот же и нужен из-за дробных размеров:
 * `getBoundingClientRect` возвращает не целые числа, а вёрстка на `rem`
 * регулярно даёт хвосты вроде 55.99.
 */
const SLACK = 1;

async function box(target: Locator) {
  const found = await target.boundingBox();
  expect(found, "элемента нет на экране, мерить нечего").not.toBeNull();
  return found!;
}

/**
 * Замер повторяется, пока не сойдётся.
 *
 * Половина проверяемых полос приезжает движением: полоса сохранения уезжает
 * вниз и возвращается, шторка выходит снизу. Единственный замер попадает в
 * середину перехода и показывает координату, которой на экране не будет ни
 * через кадр, ни на скриншоте. Первая же попытка так и провалилась: кнопка
 * «Сохранить» ещё ехала снизу, и тест назвал это заездом под панель.
 *
 * Ожидание не прячет поломку: настоящая раскладка не сходится и за таймаут, и
 * сообщение остаётся тем же. Оно убирает единственный источник мигания —
 * длительность перехода, которая к раскладке отношения не имеет.
 */
async function settle(check: () => Promise<void>): Promise<void> {
  await expect(check).toPass({ timeout: 5_000, intervals: [100, 200, 400] });
}

/**
 * Верхний элемент целиком выше нижнего.
 *
 * Ошибка «одна и та же высота, посчитана дважды» проявляется ровно так: полоса
 * сохранения заезжает под нижнюю панель или зависает над ней в воздухе. Первое
 * ловится этой проверкой, второе — `expectSitsOn`.
 */
export async function expectStackedAbove(upper: Locator, lower: Locator): Promise<void> {
  await settle(async () => {
    const [top, bottom] = [await box(upper), await box(lower)];
    expect(
      top.y + top.height,
      "верхний элемент заезжает под нижний: где-то высота панели посчитана второй раз",
    ).toBeLessThanOrEqual(bottom.y + SLACK);
  });
}

/**
 * Элемент стоит ВПЛОТНУЮ к верхнему краю другого, а не парит над ним.
 *
 * Полоса со своим отступом под панель зависает посреди формы — это вторая
 * половина той же ошибки, и без этой проверки она проходит `expectStackedAbove`
 * с запасом.
 */
export async function expectSitsOn(upper: Locator, lower: Locator, gap = 0): Promise<void> {
  await settle(async () => {
    const [top, bottom] = [await box(upper), await box(lower)];
    expect(
      Math.abs(bottom.y - (top.y + top.height)),
      `между элементами ${Math.round(bottom.y - (top.y + top.height))}px вместо ${gap}px`,
    ).toBeLessThanOrEqual(gap + SLACK);
  });
}

/**
 * Страница никуда не торчит вбок.
 *
 * Горизонтальная прокрутка в кабинете — всегда поломка: ширину держит колонка,
 * и выехать за неё может только элемент, забывший про `min-w-0`. На узком
 * экране это самый частый способ сломать раскладку, и заметен он не сразу.
 */
export async function expectNoOverflow(page: Page): Promise<void> {
  const overflow = await page.evaluate(() => {
    const main = document.querySelector("main");
    const scroller = main ?? document.documentElement;
    return {
      scroll: scroller.scrollWidth,
      client: scroller.clientWidth,
      doc: document.documentElement.scrollWidth,
      win: window.innerWidth,
    };
  });
  expect(overflow.scroll, "содержимое шире области прокрутки").toBeLessThanOrEqual(
    overflow.client + SLACK,
  );
  expect(overflow.doc, "документ шире окна").toBeLessThanOrEqual(overflow.win + SLACK);
}

/** Элемент целиком в окне: нижний край не уехал за экран. */
export async function expectInViewport(target: Locator): Promise<void> {
  const size = target.page().viewportSize();
  expect(size, "у страницы нет размера окна").not.toBeNull();
  await settle(async () => {
    const found = await box(target);
    expect(found.y, "элемент выше верхнего края окна").toBeGreaterThanOrEqual(-SLACK);
    expect(
      found.y + found.height,
      "элемент не помещается в окно целиком",
    ).toBeLessThanOrEqual(size!.height + SLACK);
  });
}

/** Как элемент прижат к экрану: `sticky` — можно, `fixed` внизу — нельзя. */
export async function positionOf(target: Locator): Promise<string> {
  return target.evaluate((el) => getComputedStyle(el).position);
}

export { expect };
