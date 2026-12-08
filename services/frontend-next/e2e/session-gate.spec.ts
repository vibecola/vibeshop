import { expect, signIn, test } from "./support";

/**
 * Гейт `src/lib/session.ts` — единственный на весь сайт, и у него больше
 * исходов, чем у любого экрана.
 *
 * До сих пор он проверялся побочно: три спека импорта заходили под компанией и
 * под админом, и всё. Промах в `requireSpecialistUser` не ронял ни одного
 * теста — он ронял вход мастеру. Здесь каждый исход назван и закреплён.
 *
 * Читается ЗАГОЛОВОК ответа, а не адресная строка после перехода. Гейт
 * отвечает 307 с `Location`, и это решение сервера; браузер его выполнит и
 * покажет уже следующую страницу, а гостя вдобавок уведёт на
 * `/api/auth/web-session`, которого в Next нет вовсе — в браузере такой тест
 * сторожил бы 404 от заглушки вместо решения гейта.
 */

const WEB_SESSION = "/api/auth/web-session?next=";

test.describe("гость и мёртвая сессия", () => {
  // Куки нет вовсе: `apiGetAuthed` отвечает `unauthorized`, НЕ спрашивая
  // api-server. Это отдельный путь в коде, и он самый частый.
  test("без куки кабинет уводит на обмен сессии, помня адрес", async ({ gate }) => {
    expect(await gate("/orders")).toBe(`${WEB_SESSION}${encodeURIComponent("/orders")}`);
  });

  test("кука есть, а пользователя за ней нет — тот же путь", async ({ page, api, gate }) => {
    // 404 на `/api/users/me` значит «сессия ссылается на удалённого». Отличать
    // его от истёкшей сессии человеку незачем: обоим один путь на вход.
    await api.scenario("user-gone");
    await signIn(page);
    expect(await gate("/products")).toBe(`${WEB_SESSION}${encodeURIComponent("/products")}`);
  });

  test("админка гостя тоже уводит на обмен сессии, а не на /login", async ({ gate }) => {
    // `/login` — ответ гейта залогиненному не-админу. Гостю отвечает `loadUser`
    // раньше, и путь у него общий со всем сайтом.
    expect(await gate("/admin/dashboard")).toBe(
      `${WEB_SESSION}${encodeURIComponent("/admin/dashboard")}`,
    );
  });

  test("удалённый аккаунт получает свою страницу, а не форму входа", async ({
    page,
    api,
    gate,
  }) => {
    await api.scenario("deleted");
    await signIn(page);
    expect(await gate("/orders")).toBe("/account-disabled");
  });
});

test.describe("чужая роль", () => {
  test("специалист в кабинете компании уходит к себе", async ({ page, api, gate }) => {
    await api.scenario("specialist");
    await signIn(page);
    expect(await gate("/orders")).toBe("/expert/portfolio");
  });

  test("компания в кабинете специалиста уходит к себе", async ({ page, api, gate }) => {
    // Не на `/login`: человек вошёл, роль у него есть, и форма входа была бы
    // ответом не на тот вопрос. `_role_redirect` на FastAPI делал так же.
    await api.scenario("idle", "company");
    await signIn(page);
    expect(await gate("/expert/portfolio")).toBe("/products");
  });

  test("админ в кабинете специалиста уходит туда же", async ({ page, api, gate }) => {
    await api.scenario("idle", "admin");
    await signIn(page);
    expect(await gate("/expert/portfolio")).toBe("/products");
  });

  test("админ работает в кабинете компании как есть", async ({ page, api, gate }) => {
    // Единственная роль, которую `requireCompanyUser` пускает сверх компании.
    await api.scenario("idle", "admin");
    await signIn(page);
    expect(await gate("/orders")).toBeNull();
  });

  test("компания в админке получает /login, а не 404", async ({ page, api, gate }) => {
    // Существование `/admin` не секрет — раздел назван в robots.txt. Секретно
    // его содержимое, и 404 здесь врал бы про первое ради второго.
    await api.scenario("idle", "company");
    await signIn(page);
    expect(await gate("/admin/dashboard")).toBe("/login");
  });

  test("специалист в админке получает то же самое", async ({ page, api, gate }) => {
    await api.scenario("specialist");
    await signIn(page);
    expect(await gate("/admin/companies")).toBe("/login");
  });
});

test.describe("незаконченный онбординг", () => {
  test("компания без имени уходит в мастер настройки", async ({ page, api, gate }) => {
    await api.scenario("company-setup");
    await signIn(page);
    expect(await gate("/orders")).toBe("/company/setup");
  });

  test("сам мастер настройки при этом открывается", async ({ page, api, gate }) => {
    // Иначе редирект встал бы в круг сам на себя.
    await api.scenario("company-setup");
    await signIn(page);
    expect(await gate("/company/setup")).toBeNull();
  });

  test("специалист без карточки уходит в свой мастер", async ({ page, api, gate }) => {
    await api.scenario("expert-setup");
    await signIn(page);
    expect(await gate("/expert/portfolio")).toBe("/expert/setup");
  });

  test("заполненного специалиста мастер разворачивает обратно", async ({ page, api, gate }) => {
    // Прежний auth-guard.js спрашивал роль уже после отрисовки каркаса, и
    // /expert/setup успевал мигнуть человеку, который его давно прошёл.
    await api.scenario("specialist");
    await signIn(page);
    expect(await gate("/expert/setup")).toBe("/expert/portfolio");
  });
});

test.describe("мастер", () => {
  test("разделы эксперта мастеру закрыты", async ({ page, api, gate }) => {
    // У мастера нет работ, и половина такого экрана была бы пустой, а пустой
    // блок читается как поломка, а не как «этого у вас нет».
    await api.scenario("master");
    await signIn(page);
    expect(await gate("/expert/articles")).toBe("/expert/portfolio");
  });

  test("вложенные адреса закрытого раздела тоже", async ({ page, api, gate }) => {
    await api.scenario("master");
    await signIn(page);
    expect(await gate("/expert/articles/new")).toBe("/expert/portfolio");
  });

  test("портфолио мастеру открыто", async ({ page, api, gate }) => {
    await api.scenario("master");
    await signIn(page);
    expect(await gate("/expert/portfolio")).toBeNull();
  });
});

test.describe("api-server молчит", () => {
  // Самый дорогой из исходов: молчание сервера НЕ повод разлогинивать. Гейт
  // отдаёт каркас, данные потом попросит браузер и покажет свою плашку.
  test("кабинет отдаёт каркас, а не редирект", async ({ page, api, gate }) => {
    await api.scenario("api-down");
    await signIn(page);
    expect(await gate("/orders")).toBeNull();
  });

  test("молчание не считается за незаполненный профиль", async ({ page, api, gate }) => {
    // Иначе таймаут уводил бы в мастер настройки поверх заполненного профиля.
    await api.scenario("idle", "company", { companyProfile: "unavailable" });
    await signIn(page);
    expect(await gate("/orders")).toBeNull();
  });

  test("админка тоже отдаёт каркас", async ({ page, api, gate }) => {
    await api.scenario("api-down");
    await signIn(page);
    expect(await gate("/admin/dashboard")).toBeNull();
  });
});

test.describe("страницы обоих кабинетов", () => {
  test("аккаунт открыт компании", async ({ page, api, gate }) => {
    await api.scenario("idle", "company");
    await signIn(page);
    expect(await gate("/account")).toBeNull();
  });

  test("аккаунт открыт специалисту", async ({ page, api, gate }) => {
    // `requireAnyUser` роль не разбирает намеренно: единственное, чего на этой
    // странице нельзя показывать, — чужой аккаунт, а он определяется кукой.
    await api.scenario("specialist");
    await signIn(page);
    expect(await gate("/account")).toBeNull();
  });

  test("аккаунт незаполненной компании не уводит в мастер", async ({ page, api, gate }) => {
    // Онбординг здесь не при чём: почту и пароль меняют до него и после.
    await api.scenario("company-setup");
    await signIn(page);
    expect(await gate("/account")).toBeNull();
  });
});
