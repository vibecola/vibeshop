/**
 * Заказы площадки — `/api/admin/orders*`.
 *
 * Заглушка **не применяет фильтры**: это была бы вторая реализация того, что
 * делает SQL, и тест сторожил бы её саму. Что отбор доехал до сервера, проверка
 * читает из самого запроса браузера (`waitForRequest`). Тот же приём, что у
 * журнала действий.
 *
 * Разница делается ровно по двум параметрам, и обоих не видно иначе:
 * `page=2` — иначе «Вперёд» зеленело бы и на перезапросе первой страницы, и
 * `include_test=true` — иначе нельзя отличить «нагрузочные скрыты» от
 * «их просто нет».
 */

import {
  COMPANIES_LIST,
  EMPTY_PAGE,
  ORDER_DETAIL,
  ORDERS_PAGE,
  ORDERS_PAGE_TWO,
  ORDERS_WITH_TEST,
  STATS,
  STATS_UNKNOWN,
} from "../data/admin-orders.mjs";

export function handle({ path, method, url, json, state }) {
  if (method !== "GET" || !path.startsWith("/api/admin/orders")) return false;

  if (path === "/api/admin/orders/stats") {
    if (state.adminOrders === "down") return json(503, { detail: "сводка недоступна" });
    return json(200, state.adminOrders === "unknown" ? STATS_UNKNOWN : STATS);
  }

  if (path === "/api/admin/orders/companies") {
    return json(200, COMPANIES_LIST);
  }

  if (path === "/api/admin/orders") {
    if (state.adminOrders === "empty") return json(200, EMPTY_PAGE);
    if (url.searchParams.get("include_test") === "true") return json(200, ORDERS_WITH_TEST);
    if (url.searchParams.get("page") === "2") return json(200, ORDERS_PAGE_TWO);
    return json(200, ORDERS_PAGE);
  }

  // Карточка: /api/admin/orders/{id}
  const id = Number(path.slice("/api/admin/orders/".length));
  if (!Number.isInteger(id)) return false;
  if (id !== ORDER_DETAIL.id) return json(404, { detail: "Заказ не найден" });
  return json(200, ORDER_DETAIL);
}
