/**
 * Настройки поиска в админке: пресеты, синонимы, стоп-слова и отладочный поиск.
 *
 * Все четыре экрана говорят с одной парой хранилищ. Настройка живёт в
 * PostgreSQL, а работает она только внутри Typesense, и api-server пишет её
 * сразу в оба места. Отсюда главное свойство этих экранов: у каждой записи есть
 * две стороны, и они умеют разойтись. Разойтись они могут по-разному, и разница
 * между «записи нет в Typesense» и «запись есть, но другая» это разные поломки
 * с разным лечением, поэтому состояние считается один раз здесь (`syncState`),
 * а не тремя копиями по экранам.
 *
 * `in_typesense` и `values_match` приходят с сервера как `bool | None`, и
 * `None` здесь не «нет». Сервер ставит его, когда сравнивать было не с чем:
 * список просили только по одной стороне, либо запись есть лишь в одной из
 * двух. Старые скрипты приводили это через `Boolean(...)`, и запись, которую
 * никто не сверял, показывалась как «только в БД» или «значения расходятся».
 * Поэтому списки здесь всегда просятся с `source=both`, а сужение по стороне
 * делается на экране: тогда обе стороны видны и `None` не приходит вовсе.
 *
 * Клиентский модуль: `next/headers` сюда не импортируется.
 */

import { apiFetch } from "./auth-client";
import { typesenseMultiSearch, type SearchParams } from "./typesense";
import { collectionLabel, REINDEX_COLLECTIONS } from "./typesense-reindex";

// ─── Коллекции ───────────────────────────────────────────────────────────────

/**
 * Коллекции, которые Typesense наполняет сам по правилам аналитики.
 *
 * Их нет в `REINDEX_COLLECTIONS`, и это не упущение: собирать их из PostgreSQL
 * нечем, там оседают поисковые запросы живых людей. Синонимы и стоп-слова им
 * при этом нужны так же, как товарам.
 */
const ANALYTICS_COLLECTIONS: { name: string; label: string }[] = [
  { name: "popular_queries", label: "Популярные запросы" },
  { name: "search_suggestions", label: "Поисковые подсказки" },
  { name: "no_hits_queries", label: "Запросы без результатов" },
];

/**
 * Все коллекции Typesense, которые знает api-server, с русскими названиями.
 *
 * Собирается из списка переиндексации, а не пишется заново: русские названия
 * товаров, каталога и остальных пяти уже лежат в `typesense-reindex.ts`, и
 * второй такой список разошёлся бы с первым на первом же переименовании.
 * Сверх него здесь только три коллекции аналитики.
 *
 * Порядок совпадает с `COLLECTIONS` на сервере по составу, но не по алфавиту:
 * сверху то, за чем сюда приходят чаще. Имя, которого сервер не знает, вернётся
 * отказом валидации (422) сразу при запросе, а не молчанием.
 */
export const TYPESENSE_COLLECTIONS: { name: string; label: string }[] = [
  ...REINDEX_COLLECTIONS.map((c) => ({ name: c.name, label: c.label })),
  ...ANALYTICS_COLLECTIONS,
];

/** Название коллекции для человека. Неизвестное имя показываем как есть. */
export function typesenseCollectionLabel(name: string): string {
  return ANALYTICS_COLLECTIONS.find((c) => c.name === name)?.label ?? collectionLabel(name);
}

// ─── Запросы ─────────────────────────────────────────────────────────────────

export class TypesenseAdminError extends Error {
  status?: number;
  constructor(message: string, status?: number) {
    super(message);
    this.status = status;
  }
}

/**
 * Текст отказа из тела ответа.
 *
 * `detail` у FastAPI бывает строкой (наш `HTTPException`) и списком (отказ
 * валидации pydantic). Второе здесь встречается часто: пресет с полем, которого
 * нет в схеме коллекции, отбивается именно так, и человеку нужно увидеть, какое
 * поле не понравилось, а не «операция не выполнена».
 */
function detailText(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => (item as { msg?: unknown })?.msg)
      .filter((msg): msg is string => typeof msg === "string");
    if (messages.length) return messages.join(". ");
  }
  return "";
}

async function request<T>(path: string, init?: Parameters<typeof apiFetch>[1]): Promise<T> {
  const response = await apiFetch(path, init);
  if (!response) throw new TypesenseAdminError("Не удалось связаться с сервером.");
  const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
  if (!response.ok) {
    throw new TypesenseAdminError(
      detailText(body?.detail) || "Не удалось выполнить запрос. Попробуйте ещё раз.",
      response.status,
    );
  }
  return body as T;
}

const seg = encodeURIComponent;

// ─── Состояние записи: БД против Typesense ───────────────────────────────────

/**
 * Что известно про две стороны одной записи.
 *
 * `unknown` это не пятое состояние поломки, а признание: сравнения не было.
 * Экран обязан сказать это словами, а не выбрать любое из четырёх.
 */
export type SyncState = "synced" | "drift" | "db_only" | "ts_only" | "unknown";

export type SyncFlags = {
  in_db: boolean;
  in_typesense: boolean | null;
  values_match: boolean | null;
};

export function syncState(row: SyncFlags): SyncState {
  if (row.in_typesense === null) return "unknown";
  if (row.in_db && row.in_typesense) {
    if (row.values_match === null) return "unknown";
    return row.values_match ? "synced" : "drift";
  }
  return row.in_db ? "db_only" : "ts_only";
}

export const SYNC_STATE_LABEL: Record<SyncState, string> = {
  synced: "Совпадает",
  drift: "Значения разные",
  db_only: "Только в базе",
  ts_only: "Только в Typesense",
  unknown: "Не сверяли",
};

/** Пояснение к цвету. Цвет здесь несёт смысл, значит у него есть подпись. */
export const SYNC_STATE_HINT: Record<SyncState, string> = {
  synced: "В базе и в Typesense лежит одно и то же.",
  drift: "Запись есть с обеих сторон, но значения не совпали. Нужна синхронизация.",
  db_only: "В Typesense записи нет, поиск её не применяет.",
  ts_only: "В базе записи нет. При синхронизации из базы она пропадёт.",
  unknown: "Вторую сторону не запрашивали, сравнить было не с чем.",
};

export const SYNC_STATE_CHIP: Record<SyncState, string> = {
  synced: "border-emerald-200 bg-emerald-50 text-emerald-700",
  drift: "border-amber-200 bg-amber-50 text-amber-700",
  db_only: "border-sky-200 bg-sky-50 text-sky-700",
  ts_only: "border-violet-200 bg-violet-50 text-violet-700",
  unknown: "border-gray-200 bg-gray-50 text-gray-600",
};

// ─── Синхронизация: общий ответ у всех трёх экранов ──────────────────────────

/** Чья сторона считается правильной. */
export type SyncSource = "db" | "typesense";

export type SyncResultRow = {
  name: string;
  action: "upserted" | "deleted" | "skipped" | "error";
  error: string | null;
};

export type SyncReport = {
  results: SyncResultRow[];
  total_upserted: number;
  total_deleted: number;
  total_errors: number;
};

/** Имена записей, на которых сервер споткнулся. Пустой список: обошлось. */
export function syncFailures(report: SyncReport): string[] {
  return report.results.filter((row) => row.action === "error").map((row) => row.name);
}

// ─── Пресеты поиска ──────────────────────────────────────────────────────────

const PRESETS = "/api/admin/typesense/presets";

export type PresetRow = {
  name: string;
  value: Record<string, unknown>;
} & SyncFlags;

export function fetchPresets(): Promise<PresetRow[]> {
  return request<{ presets: PresetRow[] }>(`${PRESETS}?source=both`).then(
    (body) => body?.presets ?? [],
  );
}

/** Создать или заменить пресет. Пишет в базу и в Typesense одним запросом. */
export function savePreset(name: string, value: unknown): Promise<PresetRow> {
  return request<PresetRow>(`${PRESETS}/${seg(name)}`, {
    method: "PUT",
    body: { value },
  });
}

export function deletePreset(name: string): Promise<unknown> {
  return request(`${PRESETS}/${seg(name)}`, { method: "DELETE" });
}

/**
 * Синхронизация пресетов. У неё две ручки вместо параметра `source`, поэтому
 * направление выбирает адрес: `import` тянет из Typesense в базу, `resync`
 * пишет из базы в Typesense.
 */
export function syncPresets(source: SyncSource, deleteMissing: boolean): Promise<SyncReport> {
  const path = source === "db" ? "resync" : "import";
  return request<SyncReport>(`${PRESETS}/${path}?delete_missing=${deleteMissing}`, {
    method: "POST",
  });
}

// ─── Синонимы ────────────────────────────────────────────────────────────────

const SYNONYMS = "/api/admin/typesense/synonyms";
const SYNONYM_SETS = "/api/admin/typesense/synonym-sets";

export type SynonymValue = {
  synonyms: string[];
  /** Односторонний набор: всё слева сводится к этому слову. */
  root?: string | null;
  locale?: string | null;
  symbols_to_index?: string[] | null;
};

export type SynonymRow = {
  collection: string | null;
  name: string;
  value: SynonymValue;
  /**
   * Набор Typesense, в котором лежит запись. Свой набор коллекции называется
   * `{коллекция}_synonyms_index`; всё остальное это общий набор, привязанный к
   * коллекции, и правится он другой ручкой.
   */
  typesense_set: string | null;
  /** Коллекции, к которым привязан общий набор. */
  linked_collections: string[];
} & SyncFlags;

/** Имя набора, который принадлежит самой коллекции. */
export function ownSynonymSet(collection: string): string {
  return `${collection}_synonyms_index`;
}

/**
 * Набор, лежащий отдельно от коллекции, или `null` для своего.
 *
 * От этого зависит адрес записи: свой набор правится через коллекцию, общий
 * через `synonym-sets`. Перепутать их значит записать синоним не туда, где его
 * видно.
 */
export function externalSet(row: Pick<SynonymRow, "typesense_set">, collection: string): string | null {
  const set = row.typesense_set;
  return set && set !== ownSynonymSet(collection) ? set : null;
}

export function fetchSynonyms(collection: string): Promise<SynonymRow[]> {
  return request<{ synonyms: SynonymRow[] }>(
    `${SYNONYMS}/${seg(collection)}?source=both`,
  ).then((body) => body?.synonyms ?? []);
}

export function saveSynonym(
  collection: string,
  name: string,
  value: SynonymValue,
  set: string | null,
): Promise<SynonymRow> {
  const path = set
    ? `${SYNONYM_SETS}/${seg(set)}/items/${seg(name)}`
    : `${SYNONYMS}/${seg(collection)}/${seg(name)}`;
  return request<SynonymRow>(path, { method: "PUT", body: { value } });
}

export function deleteSynonym(
  collection: string,
  name: string,
  set: string | null,
): Promise<unknown> {
  const path = set
    ? `${SYNONYM_SETS}/${seg(set)}/items/${seg(name)}`
    : `${SYNONYMS}/${seg(collection)}/${seg(name)}`;
  return request(path, { method: "DELETE" });
}

/** Привязать общий набор к коллекции или отвязать от неё. */
export function linkSynonymSet(
  set: string,
  collection: string,
  linked: boolean,
): Promise<unknown> {
  return request(`${SYNONYM_SETS}/${seg(set)}/collections/${seg(collection)}`, {
    method: linked ? "POST" : "DELETE",
  });
}

export function syncSynonyms(
  collection: string,
  source: SyncSource,
  deleteMissing: boolean,
): Promise<SyncReport> {
  return request<SyncReport>(`${SYNONYMS}/${seg(collection)}/sync`, {
    method: "POST",
    body: { source, delete_missing: deleteMissing },
  });
}

// ─── Стоп-слова ──────────────────────────────────────────────────────────────

const STOPWORDS = "/api/admin/typesense/stopwords";

export type StopwordSet = {
  /** Имя набора. Сервер зовёт его `id`, потому что так его зовёт Typesense. */
  id: string;
  stopwords: string[];
  locale: string | null;
} & SyncFlags;

/**
 * Языки, которые понимает поле `locale`.
 *
 * Пустая строка это «определять самому»: сервер принимает две буквы либо
 * пустоту, и третьего значения у поля нет.
 */
export const STOPWORD_LOCALES: { value: string; label: string }[] = [
  { value: "ru", label: "Русский (ru)" },
  { value: "en", label: "Английский (en)" },
  { value: "", label: "Определять самому" },
  { value: "uk", label: "Украинский (uk)" },
  { value: "be", label: "Белорусский (be)" },
  { value: "ja", label: "Японский (ja)" },
  { value: "zh", label: "Китайский (zh)" },
  { value: "ko", label: "Корейский (ko)" },
  { value: "th", label: "Тайский (th)" },
  { value: "el", label: "Греческий (el)" },
  { value: "sr", label: "Сербский (sr)" },
];

export function fetchStopwords(): Promise<StopwordSet[]> {
  return request<{ stopwords: StopwordSet[] }>(`${STOPWORDS}?source=both`).then((body) =>
    (body?.stopwords ?? [])
      .slice()
      .sort((left, right) => left.id.localeCompare(right.id, "ru")),
  );
}

export function saveStopwords(
  name: string,
  stopwords: string[],
  locale: string,
): Promise<StopwordSet> {
  // `locale` с пустой строкой сервер принимает, а `null` нет: у поля тип
  // «две буквы либо пусто». Поэтому пустое значение уезжает как есть.
  return request<StopwordSet>(`${STOPWORDS}/${seg(name)}`, {
    method: "PUT",
    body: { stopwords, locale },
  });
}

export function deleteStopwords(name: string): Promise<unknown> {
  return request(`${STOPWORDS}/${seg(name)}`, { method: "DELETE" });
}

export function syncStopwords(source: SyncSource, deleteMissing: boolean): Promise<SyncReport> {
  return request<SyncReport>(`${STOPWORDS}/sync`, {
    method: "POST",
    body: { source, delete_missing: deleteMissing },
  });
}

// ─── Отладочный поиск ────────────────────────────────────────────────────────

/**
 * Один результат Typesense в том виде, в каком его показывает песочница.
 *
 * Тип свой, а не `SearchResult` из `lib/typesense.ts`: там описано ровно то,
 * что нужно витринам (документы и фасеты), а песочница показывает служебные
 * поля ответа. Все они необязательные, и `undefined` у `found` означает «сервер
 * числа не прислал», а не ноль найденного.
 */
export type AdminSearchHit = {
  document?: Record<string, unknown>;
  text_match?: number;
};

export type AdminSearchResult = {
  /** Отказ по этому запросу. Остальные запросы пакета при этом могли пройти. */
  error?: string;
  found?: number;
  search_time_ms?: number;
  hits?: AdminSearchHit[];
  request_params?: { collection_name?: string };
};

/** Один поиск: `collection` наше, остальное уезжает в Typesense как есть. */
export type AdminSearch = { collection: string } & Record<string, unknown>;

/**
 * Пакет поисков админским ключом.
 *
 * Ходит через общий `typesenseMultiSearch`: там кэш ключа, повтор со свежим
 * ключом на 401 и единственное место, где известен адрес узла. Своя копия
 * этого здесь означала бы второй кэш ключа и второй ответ на вопрос, что делать
 * с протухшим.
 *
 * Приведение типов нужно из-за значений: `SearchParams` описывает то, что
 * ложится в строку запроса, а сюда человек пишет произвольный JSON, и он
 * уезжает телом POST. Порядок ответов совпадает с порядком `searches`.
 */
export async function runAdminSearch(searches: AdminSearch[]): Promise<AdminSearchResult[]> {
  const results = await typesenseMultiSearch(searches as unknown as SearchParams[], "admin");
  return results as unknown as AdminSearchResult[];
}

/**
 * Коллекция пресета.
 *
 * Спрашиваем значение, а не имя: Typesense требует `collection` внутри пресета
 * всегда, а имя это подпись человека, и в ней бывают опечатки. По имени ищем
 * только тогда, когда значение молчит: пресет мог приехать со стороны
 * Typesense, где полей меньше.
 */
export function presetCollection(value: Record<string, unknown>, name: string): string {
  const declared = value?.collection;
  if (typeof declared === "string" && declared) return declared;
  const lower = name.toLowerCase();
  const names = TYPESENSE_COLLECTIONS.map((c) => c.name);
  return names.find((c) => lower.startsWith(c)) ?? names.find((c) => lower.includes(c)) ?? "";
}
