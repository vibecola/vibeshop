/**
 * Свёрнутый сайдбар админки: кука, а не localStorage.
 *
 * Ширину меню сервер обязан знать до первого байта: свёрнутое меню, которое
 * разворачивается после гидрации и сворачивается обратно, — это рывок на
 * каждой странице. Та же причина, что у раскрытых групп меню
 * (`nav-groups.ts`), и тот же срок: год, человек настроил это под себя.
 */

export const SIDEBAR_COOKIE = "admin_sidebar";

const MAX_AGE = 60 * 60 * 24 * 365;

export function parseSidebarCollapsed(raw: string | undefined): boolean {
  return raw === "compact";
}

export function writeSidebarCollapsed(collapsed: boolean) {
  document.cookie = `${SIDEBAR_COOKIE}=${collapsed ? "compact" : "full"}; path=/; max-age=${MAX_AGE}; samesite=lax`;
}
