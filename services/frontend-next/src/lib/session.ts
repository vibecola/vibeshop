import { redirect } from "next/navigation";
import { apiGetAuthed } from "./api";
import type { Availability } from "./availability";

/**
 * Пускать ли посетителя в кабинет — порт protect_dashboard_html и
 * _role_redirect из services/frontend/main.py плюс той части auth-guard.js,
 * которая занималась редиректами.
 *
 * Другой проверки перед страницей нет: nginx отдаёт кабинетные пути прямо сюда,
 * и без этой страница кабинета открывалась бы анониму. Новая страница обязана звать одну из
 * `require*` отсюда, а не выводить правила заново.
 *
 * Почему решение принимает сервер, а не браузер, как раньше. auth-guard.js
 * спрашивал `/api/users/me` уже после того, как каркас чужого кабинета
 * отрисовался, и уводил из него редиректом — то есть специалист успевал увидеть
 * меню компании, а страница /expert/setup успевала мигнуть человеку, который её
 * уже прошёл. Здесь ответ известен до первого байта разметки.
 *
 * В браузере остаётся ровно то, чего сервер сделать не может: umami.identify и
 * контекст для событий — `src/components/cabinet/CabinetUserProvider.tsx`.
 */

export type Role = "company" | "specialist" | "admin";

export type User = {
  id: number;
  user_type: Role | string;
  deleted_at: string | null;
  /** UserResponse.email в api-server — необязательное поле: вход возможен по логину. */
  email: string | null;
  /** Логин. Запасное имя для сайдбара, когда профиль ещё не заполнен. */
  username?: string | null;
  /**
   * Пилот комплектации: раздел открыт не всем, список держит api-server
   * (`PROCUREMENT_PILOT_*`). Нет флага — раздела в меню нет.
   */
  procurement?: boolean;
  /** Письма на текущий адрес возвращаются отказом: плашка в кабинете. */
  email_problem?: EmailProblem | null;
  /** Кабинет закрыт окном согласия с политикой, пока это true. */
  privacy_consent_required?: boolean;
  privacy_policy_version?: string | null;
};

/** Отказ доставки на адрес аккаунта (`UserResponse.email_problem`). */
export type EmailProblem = {
  address: string;
  reason: string;
  bounced_at: string;
};

/** Адрес раздела комплектации у этой стороны кабинета. */
function inProcurement(path: string, root: string): boolean {
  return path === root || path.startsWith(`${root}/`);
}

/**
 * Состояний три, а не два. `unknown` — это случай, когда api-server не ответил
 * и гейт отдал каркас без данных: там `email` пуст не потому, что почты нет, а
 * потому, что спросить было не у кого. Показать в этот момент «Привяжите
 * email» значит соврать человеку, у которого почта давно привязана.
 */
export type EmailStatus = "present" | "missing" | "unknown";

/** Карточка специалиста — то, из чего auth-guard.js рисовал сайдбар эксперта. */
export type Specialist = {
  id: number;
  full_name: string | null;
  /** 'expert' | 'master'. От неё зависит состав меню кабинета. */
  role: string | null;
  avatar: string | null;
  avatar_thumbnail: string | null;
  /**
   * Проверен ли профиль модератором и открыт ли он публично.
   *
   * `null` значит «спросить не удалось», а не «нет» — ровно как у компании: на
   * портфолио об этом предупреждают баннеры, и показать их из-за молчания
   * api-server значило бы сообщить специалисту, что его работы никто не видит,
   * когда это неправда.
   */
  is_verified: boolean | null;
  is_published: boolean | null;
  /** По нему компании звонят дизайнеру по заявкам комплектации. */
  phone_number?: string | null;
  /** Города из профиля специалиста: первый подставляется по умолчанию в новом проекте комплектации. */
  cities?: { id: number; name: string }[] | null;
  /**
   * Занятость мастера. У эксперта `null`; отсутствует вовсе, если api-server
   * ещё не знает про неё, — каркас тогда просто не рисует метку статуса.
   */
  availability?: Availability | null;
};

export type Company = {
  id: number;
  name: string | null;
  logo: string | null;
  description: string | null;
  contacts: unknown[] | null;
  cities: unknown[] | null;
  is_nationwide: boolean | null;
  work_days: unknown[] | null;
  /**
   * Проверен ли профиль модератором и открыт ли он публично.
   *
   * `null` значит «спросить не удалось», а не «нет»: об этом предупреждают
   * баннеры на /products, и показать их из-за молчания api-server значило бы
   * сообщить компании, что её товары никто не видит, когда это неправда.
   */
  is_verified: boolean | null;
  is_published: boolean | null;
};

/**
 * Чем отвечает `/api/specialists/me`.
 *
 * Ручка исторически отвечает то карточкой, то обёрткой вокруг неё — оба
 * варианта разбирал и auth-guard.js. Разбор один на всех, кто её спрашивает:
 * гейт специалиста здесь и вступление установленного приложения
 * (`app/pwa/welcome`), которому нужна роль, чтобы не рассказывать мастеру про
 * разделы эксперта.
 */
export type SpecialistAnswer = Specialist | { specialist: Specialist };

export function unwrapSpecialist(raw: SpecialistAnswer | null): Specialist | null {
  return raw && typeof raw === "object" && "specialist" in raw ? raw.specialist : raw;
}

/**
 * Куда гейт уводит гостя. Это не /login: web-session обменивает
 * сессию на куку и возвращает по `next`, поэтому вход из кабинета не теряет
 * страницу, с которой человек пришёл.
 */
function webSessionRedirect(path: string): never {
  redirect(`/api/auth/web-session?next=${encodeURIComponent(path)}`);
}

/**
 * Пользователь, каким его видит гейт, когда api-server не ответил.
 *
 * Каркас в этом случае всё равно отдаётся — так же поступал
 * protect_dashboard_html: недоступность api-server не повод разлогинивать
 * человека, данные потом запросит клиент и покажет свою плашку. Тип роли берём
 * из ожидаемого страницей — на самой странице он всё равно ни на что не
 * влияет, все данные придут пустыми.
 */
function offlineUser(role: Role): User {
  return { id: 0, user_type: role, deleted_at: null, email: null, username: null };
}

/**
 * Общий первый шаг всех гейтов: кто пришёл.
 *
 * `null` — «api-server молчит». Гость и удалённый аккаунт до возврата не
 * доживают: их уводит `redirect`, который бросает исключение.
 */
async function loadUser(path: string): Promise<User | null> {
  const auth = await apiGetAuthed<User>("/api/users/me");

  // 404 на /api/users/me — это «сессия ссылается на пользователя, которого
  // больше нет»: удалили, пока кука была жива. Отличать его от истёкшей сессии
  // человеку незачем — обоим один путь на вход.
  if (auth.status === "unauthorized" || auth.status === "not_found") {
    webSessionRedirect(path);
  }

  if (auth.status === "unavailable") return null;

  if (auth.data.deleted_at) redirect("/account-disabled");
  return auth.data;
}

/**
 * Любой залогиненный пользователь, без разбора роли.
 *
 * Для страниц, общих у обоих кабинетов, — /account прежде всего. Проверок роли
 * здесь нет намеренно: единственное, что на такой странице нельзя показывать, —
 * это чужой аккаунт, а он и так определяется кукой.
 */
export async function requireAnyUser(path: string): Promise<{
  user: User;
  emailStatus: EmailStatus;
  /** api-server не ответил: страница рисует каркас и просит данные из браузера. */
  offline: boolean;
}> {
  const user = await loadUser(path);
  if (!user) {
    return { user: offlineUser("company"), emailStatus: "unknown", offline: true };
  }
  if (user.user_type !== "company" && user.user_type !== "specialist" && user.user_type !== "admin") {
    redirect("/login");
  }
  return { user, emailStatus: user.email ? "present" : "missing", offline: false };
}

export async function requireCompanyUser(
  path: string,
  requestLink?: { accountPicker: string; companyId: string | null },
): Promise<{
  user: User;
  company: Company | null;
  emailStatus: EmailStatus;
  offline: boolean;
}> {
  const user = await loadUser(path);

  if (!user) {
    return {
      user: offlineUser("company"),
      company: null,
      emailStatus: "unknown",
      offline: true,
    };
  }

  if (requestLink && (user.user_type !== "company" || !user.procurement)) {
    redirect(requestLink.accountPicker);
  }
  if (user.user_type === "specialist") redirect("/expert/portfolio");
  if (user.user_type !== "company" && user.user_type !== "admin") redirect("/login");
  if (!user.procurement && inProcurement(path, "/procurement")) redirect("/products");

  const companyResult = await apiGetAuthed<Company>("/api/companies/me");
  const company = companyResult.data;
  if (requestLink?.companyId && companyResult.status === "authenticated" &&
      String(company?.id) !== requestLink.companyId) {
    redirect(requestLink.accountPicker);
  }
  if (requestLink?.companyId && companyResult.status === "not_found") {
    redirect(requestLink.accountPicker);
  }

  // Онбординг не пройден — в мастер настройки. Порт той же проверки из
  // auth-guard.js, и условия у неё те же: только для user_type === 'company'
  // (у админа своей компании нет и быть не должно) и только когда карточка
  // действительно приехала. Молчание api-server за «профиль не заполнен» не
  // считаем — иначе таймаут уводил бы в мастер поверх заполненного профиля.
  if (
    user.user_type === "company" &&
    companyResult.status === "authenticated" &&
    !company?.name &&
    path !== "/company/setup"
  ) {
    redirect("/company/setup");
  }

  return {
    user,
    company,
    emailStatus: user.email ? "present" : "missing",
    offline: false,
  };
}

/**
 * Разделы кабинета, которых нет у мастеров: они только у экспертов.
 *
 * `/expert/analytics` в списке потому, что экран построен вокруг портфолио:
 * воронка по работам, список работ, страница одной работы. У мастера работ нет
 * вовсе, и половина экрана была бы пустой — а пустой блок читается как «данных
 * нет», то есть как поломка. Появятся у мастера свои объекты (услуги, заявки) —
 * появится и его версия экрана, со своими числами.
 */
const MASTER_BLOCKED_ROUTES = [
  "/expert/interiors",
  "/expert/ideas",
  "/expert/articles",
  "/expert/analytics",
  "/expert/procurement",
];

/** Разделы, которые есть только у мастеров: прайс работ. */
const MASTER_ONLY_ROUTES = ["/expert/services"];

export async function requireSpecialistUser(path: string): Promise<{
  user: User;
  specialist: Specialist | null;
  emailStatus: EmailStatus;
  offline: boolean;
}> {
  const user = await loadUser(path);

  if (!user) {
    return {
      user: offlineUser("specialist"),
      specialist: null,
      emailStatus: "unknown",
      offline: true,
    };
  }

  // Компания и админ в кабинете специалиста — к себе. Так же делал
  // _role_redirect: /expert/* принадлежит только специалистам.
  if (user.user_type !== "specialist") redirect("/products");
  if (!user.procurement && inProcurement(path, "/expert/procurement")) redirect("/expert/portfolio");

  const result = await apiGetAuthed<SpecialistAnswer>("/api/specialists/me");
  const specialist = unwrapSpecialist(result.data);

  // 404 — карточки нет вовсе, онбординг не начинался. `unavailable` — api-server
  // молчит, и это не то же самое: гнать в мастер настройки человека с
  // заполненным профилем нельзя.
  const needsSetup =
    result.status === "not_found" ||
    (result.status === "authenticated" && !specialist?.full_name);

  if (needsSetup && path !== "/expert/setup") redirect("/expert/setup");
  if (!needsSetup && result.status === "authenticated" && path === "/expert/setup") {
    redirect("/expert/portfolio");
  }

  if (
    specialist?.role === "master" &&
    MASTER_BLOCKED_ROUTES.some((route) => path === route || path.startsWith(`${route}/`))
  ) {
    redirect("/expert/portfolio");
  }

  // И наоборот: прайса у эксперта нет — сервер отвечает ему 403, и экран
  // открылся бы только ради сообщения об этом. Роль неизвестна (api-server
  // молчит) — не гоним: мастера с рабочим профилем уводить некуда.
  if (
    specialist &&
    specialist.role !== "master" &&
    MASTER_ONLY_ROUTES.some((route) => path === route || path.startsWith(`${route}/`))
  ) {
    redirect("/expert/portfolio");
  }

  return {
    user,
    specialist,
    emailStatus: user.email ? "present" : "missing",
    offline: false,
  };
}

/**
 * Админка. Отказ — редирект на /login, а не 404: страницы админки видит только
 * админ, но сам факт существования раздела секретом не является — он есть в
 * robots.txt.
 */
export async function requireAdminUser(path: string): Promise<{
  user: User;
  offline: boolean;
}> {
  const user = await loadUser(path);
  if (!user) return { user: offlineUser("admin"), offline: true };
  if (user.user_type !== "admin") redirect("/login");
  return { user, offline: false };
}
