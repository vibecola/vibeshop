/**
 * Аналитика компании — те же пять экранов в кабинете и в админке.
 *
 * Адрес у ручек один (`/api/companies/{id}/analytics/…`) независимо от того,
 * кто смотрит: область различает только ссылки на нашей стороне
 * (`lib/analytics-scope.ts`). Поэтому и здесь один набор маршрутов — иначе
 * сравнение «кабинет и админка показывают одно и то же» сравнивало бы две
 * разные фикстуры и всегда сходилось бы.
 */

import {
  breakdown,
  cities,
  overview,
  overviewUnknown,
  productList,
  productListUnknown,
  timeline,
  videoList,
  videoListUnknown,
} from "../data/analytics.mjs";

/** Отвечать ли неизвестными величинами вместо посчитанных. */
function unknown(state) {
  return state.analytics === "unknown";
}

export function handle({ path, method, url, json, state }) {
  if (method !== "GET") return false;

  if (path === "/api/cities/") return json(200, cities);

  if (!path.includes("/analytics")) return false;

  // 503 от сервиса аналитики — не критичный путь: страница обязана нарисовать
  // каркас и сказать «аналитика временно недоступна» с кнопкой повтора, а не
  // разлогинить и не отдать ошибку вместо всего кабинета.
  if (state.analytics === "down") return json(503, { detail: "аналитика недоступна" });

  if (path.endsWith("/analytics/overview")) {
    return json(200, unknown(state) ? overviewUnknown : overview);
  }
  if (path.endsWith("/analytics/timeline")) return json(200, timeline);
  if (path.endsWith("/analytics/products")) {
    return json(200, unknown(state) ? productListUnknown : productList);
  }
  if (path.endsWith("/analytics/videos")) {
    return json(200, unknown(state) ? videoListUnknown : videoList);
  }
  if (path.endsWith("/analytics/breakdown")) {
    return json(
      200,
      breakdown(url.searchParams.get("dimension") ?? "city", url.searchParams.get("scope") ?? "products"),
    );
  }

  return false;
}
