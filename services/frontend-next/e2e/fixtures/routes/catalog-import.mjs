/**
 * Пульт импорта, источники, очередь категорий.
 *
 * Переехало из `api-server.mjs` как есть: менялись только владелец состояния
 * (теперь оно приезжает в `state`, а не лежит в модуле) и место файла.
 * Комментарии про грабли сохранены — они и есть содержимое этого файла.
 */

import {
  catalogCategories,
  feed,
  feedWithErrors,
  finishedJob,
  jobWithErrors,
  jobWithoutStats,
  pendingMappings,
  runningFeed,
  syncPhases,
} from "../data/catalog-import.mjs";

/**
 * Текущая фаза прогона, либо `null`, когда сценарий не про работу.
 *
 * На последней фазе счётчик упирается и остаётся там. Иначе прогон
 * заканчивался бы через два опроса, и у теста было бы двухсекундное окно на
 * проверку — то есть тест, падающий от загрузки машины, а не от поломки.
 */
function currentPhase(state) {
  if (state.name !== "sync-running") return null;
  return syncPhases[Math.min(state.activePolls, syncPhases.length - 1)];
}

export function handle({ path, method, json, state, readBody }) {
  if (path.endsWith("/sync") && method === "POST") {
    state.name = "sync-running";
    state.activePolls = 0;
    return json(200, runningFeed);
  }

  if (path.endsWith("/feeds") && method === "GET") {
    if (state.name === "sync-with-errors") return json(200, { feeds: [feedWithErrors] });
    return json(200, { feeds: [currentPhase(state) ? runningFeed : feed] });
  }

  // Голым массивом, а не объектом: `fetchUploads` читает ответ через
  // Array.isArray и на `{ jobs: [...] }` молча отдаёт пустой список.
  if (path === "/api/import/uploads/active") {
    const phase = currentPhase(state);
    state.activePolls += 1;
    return json(200, phase ? [phase] : []);
  }

  if (path === "/api/import/uploads/completed") {
    // Пока идёт прогон, завершённой задачи ещё нет: иначе «Обновлено»
    // показывало бы прошлый успех рядом с работающим источником.
    if (currentPhase(state)) return json(200, []);
    if (state.name === "sync-with-errors") return json(200, [jobWithErrors]);
    return json(200, [state.name === "unknown-stats" ? jobWithoutStats : finishedJob]);
  }

  // Очередь категорий помнит ответы в памяти процесса: тест проверяет, что
  // выбор доехал до сервера, а не что кнопка нажалась.
  if (path.endsWith("/category-mappings") && method === "GET") {
    const rest = pendingMappings.filter((row) => !state.savedMappings.has(row.source_path_raw));
    return json(200, { mappings: rest, total: rest.length });
  }

  if (path.endsWith("/category-mappings") && method === "POST") {
    return readBody().then((body) => {
      const sent = JSON.parse(body || "{}");
      state.savedMappings.set(sent.source_path, sent.target_category_id);
      return json(200, { ok: true });
    });
  }

  // Плоским массивом: `fetchCatalogCategories` читает ответ через Array.isArray.
  if (path === "/api/import/category-tree") return json(200, catalogCategories);

  // Адресов два: компанейский без id и админский с id в пути. Различать их
  // здесь нечего — заглушка отвечает обоим одинаково, а 403 для чужой роли
  // проверяет настоящий сервер.
  if (path.endsWith("/importers") && method === "GET") {
    return json(200, { importers: [{ slug: "yml", name: "YML" }] });
  }

  return false;
}
