/**
 * Заказы компании: список и деталь.
 *
 * Поиск (`?q=`) заглушка не исполняет: сканер ищет по загруженному списку и
 * серверный поиск на открытии сбрасывает, а сам серверный поиск сторожит
 * api-server.
 *
 * А вот `?active=` исполняет: по нему сайт решает, чьи карточки держать на
 * телефоне без связи, и заглушка, отдающая на этот вопрос ВСЕ заказы, тихо
 * сохраняла выполненный 502 — вместе с ним пропадал единственный
 * несохранённый заказ, на котором держится проверка «этот заказ не сохранён».
 * Отбор повторяет `get_orders_list` в
 * api-server/app/routers/company_orders.py и его SQL в
 * repositories/orders.py: `true` — всё, кроме `completed` и `cancelled`,
 * `false` — только они, без параметра — всё подряд.
 */

import { detailOf, orders, stats } from "../data/orders.mjs";

/** `active=true` → незавершённые, `active=false` → завершённые, без него → все. */
function selectOrders(active) {
  if (active === null) return orders;
  const wantActive = active === "true";
  return orders.filter(
    (order) => ["completed", "cancelled"].includes(order.status) !== wantActive,
  );
}

export function handle({ path, method, url, json }) {
  if (path === "/api/company/orders" && method === "GET") {
    // `stats` у сервера считается по всем заказам компании и от отбора не
    // зависит, а `total` — это COUNT(*) OVER () отобранных.
    const items = selectOrders(url.searchParams.get("active"));
    return json(200, {
      items,
      total: items.length,
      page: 1,
      page_size: 100,
      pages: 1,
      stats,
    });
  }

  const detail = path.match(/^\/api\/company\/orders\/(\d+)$/);
  if (detail && method === "GET") {
    const order = orders.find((o) => o.id === Number(detail[1]));
    return order ? json(200, detailOf(order)) : json(404, { detail: "Заказ не найден" });
  }

  return false;
}
