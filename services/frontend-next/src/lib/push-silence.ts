/**
 * Когда service worker вправе не показывать системное уведомление: человек уже
 * смотрит на кабинет, и то же событие ему покажет плашка комплектации
 * (`components/cabinet/ProcurementBanner.tsx`) или сам экран раздела.
 *
 * Воркер получает это подстановкой (`src/app/sw.js/route.ts`), своих значений у
 * него нет. Оба списка — разрешения молчать, а не запреты: всё, что в них не
 * попало, показывается. Поэтому ошибка здесь стоит лишнего уведомления, а не
 * потерянного.
 */

/**
 * Страницы, где стоит каркас кабинета (`CabinetShell` / `ExpertShell`), а с ним
 * сокет и плашка. Публичная половина, вход, онбординг и админка сюда не входят:
 * там событие увидеть негде, и push обязан прозвучать.
 *
 * Совпадение по границе сегмента: `/products` и `/products/7`, но не `/productsx`.
 * Что каждая страница кабинета здесь учтена, сторожит `npm run test:offline`.
 */
export const CABINET_PREFIXES = [
  "/account",
  "/add-product",
  "/analytics",
  "/catalog-import",
  "/discounts",
  "/edit-product",
  "/orders",
  "/procurement",
  "/products",
  "/profile",
  "/services",
  "/support",
  "/videos",
  "/whats-new",
  "/expert/analytics",
  "/expert/articles",
  "/expert/catalog",
  "/expert/favorites",
  "/expert/interiors",
  "/expert/portfolio",
  "/expert/procurement",
  "/expert/profile",
  "/expert/services",
  "/expert/support",
  "/expert/videos",
  "/expert/whats-new",
] as const;

/**
 * Push, у которых в кабинете есть двойник на экране. Сопоставляется по началу
 * `tag` из api-server (`services/procurement_notifications.py`):
 * `procurement-request-*` — «Новая заявка» компании, `procurement-offer-*` —
 * «Новое предложение» дизайнеру. «Вас выбрали» (`procurement-won-*`) плашки не
 * имеет, новый заказ тоже — они звучат всегда.
 */
export const SILENT_TAG_PREFIXES = ["procurement-request-", "procurement-offer-"] as const;

export const PUSH_SILENCE_CONFIG = {
  cabinetPrefixes: CABINET_PREFIXES,
  silentTagPrefixes: SILENT_TAG_PREFIXES,
};

/** Тот же ответ, что даёт воркер: страница кабинета или нет. */
export function isCabinetPath(pathname: string): boolean {
  return CABINET_PREFIXES.some((prefix) => pathname === prefix || pathname.startsWith(`${prefix}/`));
}
