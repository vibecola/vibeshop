/**
 * Вступление при первом запуске установленного приложения: `/pwa/welcome`.
 *
 * Здесь всё, что нужно знать с обеих сторон: серверной странице (кому какие
 * страницы показывать, куда уводить после), запуску `/pwa/launch` (по какой
 * куке считать вступление уже показанным) и обработчику «Начать» (какую куку
 * ставить). Тексты тоже здесь, а не в разметке: их правят чаще, чем
 * раскладку, и править их удобнее списком, чем вылавливая из JSX.
 *
 * ### Кому что показывать
 *
 * Читателей четыре: компания, эксперт, мастер и «все». «Все» — это гость,
 * который открыл приложение до входа, и админ: обоим показываем полный набор,
 * потому что первому мы ещё не знаем, кто он, а второму полезно видеть, что
 * видят остальные. Мастер отличается от эксперта тем, что у него нет статей и
 * аналитики (`MASTER_BLOCKED_ROUTES` в `session.ts`): рассказывать ему про
 * редактор статей значило бы обещать раздел, которого в его меню нет.
 *
 * ### Почему кука, а не localStorage
 *
 * Решение «показать вступление или сразу кабинет» принимает сервер на
 * `/pwa/launch`, потому что у запуска нет экрана: любая разметка там — лишний
 * кадр между заставкой и кабинетом. Сервер localStorage не видит, куку видит.
 * Ставит её тоже сервер (`/pwa/welcome/done`), а не `document.cookie`: куку,
 * записанную скриптом, Safari режет до семи дней, и вступление возвращалось
 * бы каждую неделю.
 */

import type { Role } from "./session";

export const PWA_WELCOME_PATH = "/pwa/welcome";
export const PWA_WELCOME_DONE_PATH = "/pwa/welcome/done";

/** Кука «вступление показано». Значение не важно, важно наличие. */
export const PWA_WELCOME_COOKIE = "pwa_welcome_seen";
/** Год: дольше живёт редкий ярлык на домашнем экране. */
export const PWA_WELCOME_COOKIE_MAX_AGE = 60 * 60 * 24 * 365;

export type Reader = "company" | "expert" | "master";
export type Audience = Reader | "everyone";

export type WelcomePageKey = "app" | "orders" | "qr" | "portfolio" | "articles" | "analytics";

type WelcomePageSource = {
  key: WelcomePageKey;
  /** Кому показывать. «Всем» — это объединение трёх, отдельного значения нет. */
  readers: readonly Reader[];
  title: string;
  /** Одна-две короткие фразы. Функция — когда слово зависит от читателя. */
  text: string | ((audience: Audience) => string);
};

/** Страница, какой её получает экран: текст уже подобран под читателя. */
export type WelcomePage = {
  key: WelcomePageKey;
  title: string;
  text: string;
};

const EVERY_READER: readonly Reader[] = ["company", "expert", "master"];

/**
 * Что человек считает «своим» в аналитике: компания смотрит на товары,
 * специалист на проекты. Гостю и админу показываем обе половины.
 */
function analyticsObjects(audience: Audience): string {
  if (audience === "company") return "ваши товары";
  if (audience === "expert" || audience === "master") return "ваши проекты";
  return "ваши товары или проекты";
}

/**
 * Порядок здесь — порядок на экране. Первая страница общая, последняя тоже,
 * между ними страницы своего кабинета. Тексты для людей, а не для
 * разработчиков: ни «PWA», ни «push», ни «стандалон» в них быть не должно.
 */
const PAGES: readonly WelcomePageSource[] = [
  {
    key: "app",
    readers: EVERY_READER,
    title: "Сайт теперь как приложение",
    text:
      "Открывайте Благоустрой с ярлыка на экране, без адресной строки. " +
      "Внизу панель разделов: всё нужное в одно нажатие.",
  },
  {
    key: "orders",
    readers: ["company"],
    title: "Заказы под рукой",
    text:
      "Новые заказы видно сразу после запуска. " +
      "О каждом заказе приложение сообщит уведомлением, даже если оно закрыто.",
  },
  {
    key: "qr",
    readers: ["company"],
    title: "Заказы клиента по коду",
    text:
      "У покупателя в приложении есть свой код. " +
      "Наведите на него камеру, и его заказы откроются у вас на экране.",
  },
  {
    key: "portfolio",
    readers: ["expert", "master"],
    title: "Портфолио с телефона",
    text:
      "Добавляйте проекты и фотографии прямо с телефона, сразу после объекта. " +
      "Заказчики увидят их в вашей карточке.",
  },
  {
    key: "articles",
    readers: ["expert"],
    title: "Статьи о вашей работе",
    text:
      "Пишите статьи в удобном редакторе: текст, фото, товары. " +
      "Так заказчики узнают о вашем опыте.",
  },
  {
    key: "analytics",
    readers: ["company", "expert"],
    title: "Аналитика всегда рядом",
    text: (audience) =>
      `Смотрите, сколько людей видели ${analyticsObjects(audience)} и что они делали дальше.`,
  },
];

/** Страницы вступления для читателя, тексты уже подставлены. */
export function welcomePagesFor(audience: Audience): WelcomePage[] {
  return PAGES.filter(
    (page) => audience === "everyone" || page.readers.includes(audience),
  ).map(({ key, title, text }) => ({
    key,
    title,
    text: typeof text === "function" ? text(audience) : text,
  }));
}

/**
 * Кто читает, по типу аккаунта и роли специалиста.
 *
 * Роль спрашивается только у специалиста: у компании и админа её нет.
 * `null` в роли — карточки нет или сервер промолчал; показываем как эксперту,
 * то есть полный набор специалиста, а не урезанный.
 */
export function welcomeAudienceFor(
  userType: Role | string | null | undefined,
  specialistRole: string | null | undefined,
): Audience {
  if (userType === "company") return "company";
  if (userType === "specialist") return specialistRole === "master" ? "master" : "expert";
  return "everyone";
}

/**
 * Куда уходить после «Начать»: только относительный адрес на этом же сайте.
 *
 * Значение приезжает из скрытого поля формы, то есть из разметки, которую мы
 * сами и отдали, но проверить его всё равно обязательно: поле можно подменить,
 * и открытый редирект наружу — это ровно та дыра, которой на странице без
 * данных быть не должно. Всё, что не начинается с одного слеша, уходит на
 * главную.
 */
export function safeWelcomeNext(raw: FormDataEntryValue | null): string {
  if (typeof raw !== "string") return "/";
  if (!raw.startsWith("/") || raw.startsWith("//") || raw.startsWith("/\\")) return "/";
  return raw;
}
