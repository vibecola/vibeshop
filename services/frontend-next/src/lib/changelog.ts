/**
 * Что нового в кабинете: записи для страницы «Что нового».
 *
 * Это не журнал выкатов. Обновления выходят каждый день, и полный список
 * никто бы не читал; сюда попадает только то, что меняет привычное действие
 * или добавляет раздел. Запись говорит, что изменилось и где это теперь, за
 * две-три фразы. Кому показывать, решает `audience`: у компании, эксперта,
 * мастера и админа разные разделы, и одна лента на всех перечисляла бы каждому
 * чужое.
 *
 * Запись с `tour` умеет показать себя на экране: кнопка «Показать где» ведёт
 * на адрес подсказки с `?tour=<id>`, и та запускается заново. Это единственный
 * способ увидеть подсказку второй раз, и он должен быть: закрыл не глядя,
 * потом искал.
 *
 * Файл без рантайм-импортов: его читает `tests/tours.test.mjs`.
 */

import type { TourAudience, TourFeature, TourFeatures } from "./tours";

export type ChangelogEntry = {
  /** Дата выхода, ISO `YYYY-MM-DD`. Лента отсортирована по ней, новое сверху. */
  date: string;
  audience: TourAudience[];
  title: string;
  /** Две-три фразы. Без тире: правила текста в CLAUDE.md. */
  body: string;
  /** Идентификатор подсказки из `lib/tours.ts`: «Показать где». */
  tour?: string;
  /** Адрес раздела, о котором речь: «Открыть». */
  href?: string;
  /** Только тем, кому открыт раздел: как `feature` у подсказки. */
  feature?: TourFeature;
};

export const CHANGELOG: ChangelogEntry[] = [
  {
    date: "2026-09-25",
    audience: ["company", "expert", "master", "admin"],
    title: "Переключение аккаунтов",
    body: "Нажмите на своё название в шапке меню: там панель аккаунта. В ней кнопка «Выйти», настройки и другие аккаунты этого устройства. Второй аккаунт добавляется без выхода из первого.",
    tour: "account-switcher-2026-09",
  },
  {
    date: "2026-11-07",
    audience: ["company"],
    feature: "procurement",
    title: "Комплектация",
    body: "Дизайнеры оставляют заявки на товары для проектов. Ответьте товаром из каталога или тем, которого на сайте нет: с фото, описанием и PDF. Дизайнер сравнит предложения и позвонит.",
    tour: "procurement-company-2026-11",
    href: "/procurement",
  },
  {
    date: "2026-11-07",
    audience: ["expert"],
    feature: "procurement",
    title: "Комплектация",
    body: "Напишите списком, что нужно подобрать. Компании с подходящими товарами пришлют предложения, а вы сравните цены и условия и выберете.",
    tour: "procurement-expert-2026-11",
    href: "/expert/procurement",
  },
];

/** Записи для этого кабинета, новые сверху. */
/**
 * Как `featureAllows` в `lib/tours.ts`. Копия, а не импорт: этот файл читают тесты прямо
 * из Node, и рантайм-импорт без расширения там не разрешается.
 */
function entryAllowed(feature: TourFeature | undefined, features: TourFeatures | undefined): boolean {
  return !feature || Boolean(features?.[feature]);
}

export function changelogFor(
  audience: TourAudience,
  entries: ChangelogEntry[] = CHANGELOG,
  features?: TourFeatures,
) {
  return entries
    .filter((entry) => entry.audience.includes(audience))
    .filter((entry) => entryAllowed(entry.feature, features))
    .sort((a, b) => b.date.localeCompare(a.date));
}

/** Дата самой свежей записи для кабинета; `null`, если записей нет. */
export function latestChangelogDate(
  audience: TourAudience,
  entries: ChangelogEntry[] = CHANGELOG,
  features?: TourFeatures,
): string | null {
  return changelogFor(audience, entries, features)[0]?.date ?? null;
}

/** Адрес страницы «Что нового» для кабинета. */
export const WHATS_NEW_PATH: Record<TourAudience, string> = {
  company: "/whats-new",
  expert: "/expert/whats-new",
  master: "/expert/whats-new",
  admin: "/admin/whats-new",
};
