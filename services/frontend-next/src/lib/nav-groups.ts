/**
 * Какие группы меню админки раскрыты.
 *
 * Хранится в куке, а не в localStorage, потому что меню рисует сервер. Хранилище
 * читают после гидрации: первый кадр каждой страницы показывал бы группы
 * закрытыми, а следующий раскрывал бы их, и меню дёргалось бы на каждом
 * переходе. Куку `AdminShell` читает на сервере вместе с запросом, в том числе
 * на клиентском переходе: запрос RSC несёт куки так же, как загрузка документа.
 *
 * Имя и разбор живут здесь, а не в `CabinetChrome` или `AdminShell`: пишет куку
 * браузер, читает сервер, и разные копии имени разошлись бы на первой правке.
 * Серверных импортов здесь нет, поэтому файл годится обеим сторонам.
 *
 * В куке названия групп, а не номера. Переставленные группы свои состояния не
 * теряют, а переименованная просто закрывается: это безобидно.
 */

export const NAV_GROUPS_COOKIE = "admin_nav_open";

/** Год: состояние меню не сессионное, человек его настроил под себя. */
const MAX_AGE = 60 * 60 * 24 * 365;

/** `null` — куки нет, человек меню ещё не трогал, действует раскладка по умолчанию. */
export function parseOpenGroups(raw: string | undefined): string[] | null {
  if (!raw) return null;
  try {
    const value: unknown = JSON.parse(decodeURIComponent(raw));
    if (!Array.isArray(value)) return null;
    return value.filter((item): item is string => typeof item === "string");
  } catch {
    return null;
  }
}

/**
 * `path=/admin`: группы есть только у админки, и остальным страницам сайта
 * носить эту куку незачем.
 */
export function writeOpenGroups(groups: string[]): void {
  const value = encodeURIComponent(JSON.stringify(groups));
  document.cookie = `${NAV_GROUPS_COOKIE}=${value}; path=/admin; max-age=${MAX_AGE}; samesite=lax`;
}
