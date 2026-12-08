/**
 * Журнал действий — `/api/admin/activity` и `/api/admin/activity/actors`.
 *
 * Страница по курсору, а не по номеру: вторую отдаём только когда курсор правда
 * предъявлен. Иначе «Показать ещё» зеленело бы и в том случае, если экран
 * потерял курсор и просто перезапросил первую страницу.
 *
 * Фильтры заглушка не применяет вовсе: это была бы вторая реализация того, что
 * делает SQL, и тест сторожил бы её саму. Что фильтр доехал до сервера, проверка
 * читает из самого запроса браузера (`waitForRequest`).
 */

import {
  actors,
  emptyPage,
  firstPage,
  OWNERS,
  secondPage,
  subjects,
  summary,
} from "../data/activity.mjs";

export function handle({ path, method, url, json, state }) {
  if (method !== "GET") return false;

  if (path === "/api/admin/activity/actors") {
    return json(200, state.activity === "empty" ? { items: [] } : actors);
  }

  if (path === "/api/admin/activity/subjects") {
    return json(200, subjects);
  }

  if (path === "/api/admin/activity/summary") {
    // Владелец отбора — эхо параметра, как у сервера: карточке нужно имя, а
    // экран, открытый по ссылке, знает только номер. Числа не пересчитываются:
    // это была бы вторая реализация SQL.
    const params = url.searchParams;
    const owner = params.get("company_id")
      ? OWNERS.company
      : params.get("actor_user_id")
        ? OWNERS.actor
        : null;
    if (state.activity === "empty") {
      return json(200, { ...summary, total: 0, actions: [], actors: [], entities: [], owner });
    }
    return json(200, { ...summary, owner });
  }

  if (path !== "/api/admin/activity") return false;

  if (state.activity === "down") return json(503, { detail: "журнал недоступен" });

  if (state.activity === "empty") return json(200, emptyPage);
  if (url.searchParams.get("cursor")) return json(200, secondPage);
  return json(200, firstPage);
}
