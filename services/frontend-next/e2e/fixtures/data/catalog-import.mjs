/**
 * Данные раздела импорта каталога.
 *
 * Статистика задачи пишется ИМЕНАМИ СЕРВЕРА (`parsed_rows`, `error_count`):
 * их переводит `normalizeStats` в `src/lib/catalog-import.ts`. Положив сюда
 * готовые `parsedRows`, фикстура выглядит правдоподобно и молча даёт `null` —
 * экран показывает «Разбираем» вместо «Разобрали 120».
 *
 * Не выдумка по виду экрана: поля взяты из типов `FeedSource`
 * (`src/lib/catalog-feeds.ts`) и `ImportJob` (`src/lib/catalog-import.ts`) и из
 * роутера `services/api-server/app/routers/imports.py`. Разойдясь с сервером,
 * эти фикстуры начнут сторожить наше представление о нём, а не его самого.
 */

import { COMPANY_ID } from "./identity.mjs";

export const feed = {
  id: "feed-1",
  company_id: COMPANY_ID,
  url: "https://example.test/feed.yml",
  raw_url: "https://example.test/feed.yml",
  title: "Каталог сайта",
  importer_slug: "yml",
  interval_hours: 6,
  enabled: true,
  delete_missing: false,
  rules: {},
  state: "active",
  last_sync_at: "2026-09-07T10:00:00Z",
  next_sync_at: "2026-09-07T16:00:00Z",
  last_sync_status: "success",
  last_sync_error: null,
  last_job_id: "job-1",
  pending_category_count: 0,
  parse_reasons: [],
  created_at: "2026-08-01T09:00:00Z",
  updated_at: "2026-09-07T10:00:00Z",
};

export const finishedJob = {
  job_id: "job-1",
  company_id: COMPANY_ID,
  phase: "done",
  status: "completed",
  progress: 100,
  feed_source_id: feed.id,
  importer_slug: "yml",
  created_at: "2026-09-07T09:58:00Z",
  finished_at: "2026-09-07T10:00:00Z",
  file_available: true,
  error_text: null,
  stats: { total_rows: 240, parsed_rows: 240, error_count: 0, parse_reasons: [] },
  image_tasks: null,
};

/**
 * Прогон был, а статистики у него нет.
 *
 * Это и есть «результат неизвестен»: `feedMissed` читает `stats.errors` у
 * задачи из `last_job_id`, и `null` там означает не ноль, а незнание. Источник
 * БЕЗ `last_job_id` сюда не годится — у него честный ноль, потому что не
 * доехать было нечему.
 */
export const jobWithoutStats = { ...finishedJob, stats: null };

/**
 * Фазы одного прогона по порядку опросов.
 *
 * Пульт НЕ спрашивает `/api/import/status/{id}` — это делает мастер загрузки.
 * Свои фазы он берёт из `uploads/active` на своём таймере (`feedsRefreshMs`:
 * две секунды, пока видит работу). Поэтому сценарий разворачивается по числу
 * опросов активных задач, а не по опросам статуса.
 *
 * Подписи шагов считает `runSteps` в ImportDashboard.tsx: `queued` это
 * «Получили файл», разбор — «Разобрали N», `phase: "apply"` — «Пишем в
 * каталог». Здесь только состояние задачи, тексты берутся оттуда.
 */
export const syncPhases = [
  {
    ...finishedJob,
    job_id: "job-2",
    status: "queued",
    phase: null,
    progress: 0,
    finished_at: null,
    stats: null,
  },
  {
    ...finishedJob,
    job_id: "job-2",
    status: "running",
    phase: "parse",
    progress: 40,
    finished_at: null,
    stats: { total_rows: 240, parsed_rows: 120, error_count: 0, parse_reasons: [] },
  },
  {
    ...finishedJob,
    job_id: "job-2",
    status: "running",
    phase: "apply",
    progress: 80,
    finished_at: null,
    stats: { total_rows: 240, parsed_rows: 240, error_count: 0, parse_reasons: [] },
  },
];

/** Источник во время работы: по нему пульт учащает опрос. */
export const runningFeed = { ...feed, last_sync_status: "running", last_job_id: "job-2" };

/**
 * Причины и строки одного прогона с ошибками (NEC-542, NEC-548).
 *
 * Две разные вещи, и обе нужны. `parse_reasons` — причины с числами, по ним
 * рисуется список «15 товаров: Не заполнена цена». `parse_issues` — сами
 * строки, и только из них берётся ТОВАР с названием и артикулом: `samples` у
 * причины отчёт не читает вовсе.
 *
 * Код `price_missing` не выдуман: он из словаря `src/lib/import-codes.ts`,
 * который повторяет `IssueCode` в парсере.
 */
const parseReasons = [
  {
    code: "price_missing",
    reason: "цена — цена пуста",
    count: 15,
    samples: ["Стол дубовый «Ясень»"],
  },
];

const parseIssues = [
  {
    code: "price_missing",
    subject: "row-12",
    text: "цена — цена пуста",
    name: "Стол дубовый «Ясень»",
    sku: "ST-1201",
  },
  {
    code: "price_missing",
    subject: "row-18",
    text: "цена — цена пуста",
    name: "Стул венский",
    sku: "ST-1802",
  },
];

export const feedWithErrors = { ...feed, parse_reasons: parseReasons };

export const jobWithErrors = {
  ...finishedJob,
  stats: {
    total_rows: 240,
    parsed_rows: 225,
    error_count: 15,
    parse_reasons: parseReasons,
    parse_issues: parseIssues,
  },
};

/**
 * Очередь категорий и наш каталог.
 *
 * Поля из `CategoryMapping` в `src/lib/category-mappings.ts`: путь поставщика
 * лежит в `source_path_raw`, ответ в `target_category_id`, и `null` там
 * означает «ждёт ответа». Каталог отдаётся ПЛОСКИМ списком `{id, path}`, а
 * дерево собирает `buildCategoryTree` — разделитель у него " / ", и другой
 * разделитель молча дал бы один узел с длинным именем.
 */
export const pendingMappings = [
  {
    id: 1,
    source_path_raw: "Столы / Обеденные",
    source_path_norm: "столы / обеденные",
    target_category_id: null,
    product_count: 34,
    sample_names: ["Стол дубовый «Ясень»"],
    last_seen_at: "2026-09-07T10:00:00Z",
  },
  {
    id: 2,
    source_path_raw: "Стулья / Барные",
    source_path_norm: "стулья / барные",
    target_category_id: null,
    product_count: 12,
    sample_names: ["Стул венский"],
    last_seen_at: "2026-09-07T10:00:00Z",
  },
];

export const catalogCategories = [
  { id: 10, path: "Мебель" },
  { id: 11, path: "Мебель / Столы" },
  { id: 12, path: "Мебель / Стулья" },
];
