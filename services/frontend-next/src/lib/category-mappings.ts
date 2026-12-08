/**
 * Сопоставление категорий поставщика с категориями нашего каталога.
 *
 * Третья сущность раздела, рядом с ЗАДАЧЕЙ (`catalog-import.ts`) и ИСТОЧНИКОМ
 * (`catalog-feeds.ts`), и от обеих отличается временем жизни: задача живёт
 * минуты, источник — годами, а сопоставление это ОТВЕТ компании на вопрос
 * «куда класть товары вот этого пути», и он переживает и то и другое.
 *
 * Главное, что должен помнить любой, кто правит этот раздел: категория в
 * очереди — НЕ ОШИБКА (NEC-542, третий исход). Импорт прошёл, файл прочитан,
 * товары разобраны; просто мы не знаем полку и потому не выкладываем их на
 * витрину. Отсюда весь тон экрана: это не «почините», это «скажите нам».
 */

import { authedFetch } from "@/lib/auth-client";
import type { ImportScope } from "@/lib/catalog-import-scope";
import { apiDetail, ImportApiError } from "@/lib/import-api";

/** Один путь поставщика и наш ответ на него. */
export type CategoryMapping = {
  id: number;
  /** Путь как он пришёл из выгрузки: «Мебель > Кресла > Офисные». */
  source_path_raw: string;
  source_path_norm: string;
  /** `null` — очередь: путь встречался, а ответа ещё нет. */
  target_category_id: number | null;
  /**
   * Сколько товаров под этим путём ждут. Считает сервер по последнему импорту.
   *
   * Ноль здесь означает «сервер не посчитал», а не «товаров нет»: до NEC-540
   * поле не заполнялось вовсе, и старые строки очереди несут ноль. Поэтому на
   * экране число показывается только когда оно больше нуля.
   */
  product_count: number;
  /**
   * Несколько имён товаров под этим путём.
   *
   * Всегда пустой: `upsert_pending` перезаписывает его `[]` на каждом импорте,
   * так что и у старых строк примеры стираются первым же синком. Товары папки
   * видны в каталоге. Поле держится только ради формы ответа.
   */
  sample_names: string[];
  last_seen_at: string;
};

/** Наша категория плоско: id и полный путь корень→лист. */
export type CatalogCategory = { id: number; path: string };

/** Тот же список деревом — для выбора. */
export type CategoryNode = {
  name: string;
  /** Полный путь до узла включительно. */
  path: string;
  /**
   * `null` у промежуточного узла, которого нет в списке целей.
   *
   * Так бывает: сервер отдаёт только проверенные категории, а родитель
   * проверенным может и не быть. Такой узел раскрывается, но не выбирается, и
   * это не поломка — просто на эту полку класть нельзя.
   */
  id: number | null;
  children: CategoryNode[];
};

/**
 * Сколько строк очереди берём разом.
 *
 * Потолок ручки — 500, и он же взят как размер запроса: обе вкладки, оба
 * счётчика и поиск считаются по одному и тому же списку, а страничная выдача
 * заставила бы считать «сколько всего ждёт» вторым запросом. У компании с
 * очередью длиннее пятисот путей счётчик занизит, но такой очереди мы пока не
 * видели: рекорд — 137 путей у компании с 1С.
 */
const LIST_LIMIT = 500;

export async function fetchMappings(scope: ImportScope): Promise<CategoryMapping[]> {
  const response = await authedFetch(`${scope.mappingEndpoint}?limit=${LIST_LIMIT}`);
  if (!response) throw new ImportApiError("Не удалось связаться с сервером.");
  if (!response.ok) {
    throw new ImportApiError(
      await apiDetail(response, "Не удалось получить очередь категорий."),
      response.status,
    );
  }
  const data = (await response.json().catch(() => null)) as { mappings?: unknown } | null;
  return Array.isArray(data?.mappings) ? (data.mappings as CategoryMapping[]) : [];
}

/**
 * Наши категории — цели сопоставления.
 *
 * Адрес один на кабинет и админку: ручка спрашивает не «чьи категории», а
 * «какие вообще есть», и компании у неё нет. Отдаёт только проверенные.
 */
export async function fetchCatalogCategories(): Promise<CatalogCategory[]> {
  const response = await authedFetch("/api/import/category-tree");
  if (!response) throw new ImportApiError("Не удалось связаться с сервером.");
  if (!response.ok) {
    throw new ImportApiError(
      await apiDetail(response, "Не удалось получить каталог категорий."),
      response.status,
    );
  }
  const data = (await response.json().catch(() => null)) as unknown;
  return Array.isArray(data) ? (data as CatalogCategory[]) : [];
}

/**
 * Записать ответ. `null` в цели — вернуть путь в очередь.
 *
 * Снятие связи идёт этим же запросом, а не DELETE, и это важно: DELETE убирает
 * строку из очереди совсем, и путь вернётся в неё только со следующим
 * импортом. Человек, снявший связь, ждёт увидеть путь в очереди сейчас же.
 */
export async function saveMapping(
  scope: ImportScope,
  sourcePath: string,
  targetCategoryId: number | null,
): Promise<void> {
  const response = await authedFetch(scope.mappingEndpoint, {
    method: "POST",
    json: { source_path: sourcePath, target_category_id: targetCategoryId },
  });
  if (!response) throw new ImportApiError("Не удалось связаться с сервером.");
  if (!response.ok) {
    throw new ImportApiError(
      await apiDetail(response, "Не удалось сохранить сопоставление."),
      response.status,
    );
  }
}

/**
 * Одна цель для нескольких папок — одним запросом. Экран зовёт с `null`:
 * массовый возврат в очередь. Товары этих папок теряют категорию на сервере
 * сразу, в той же ручке.
 */
export async function saveMappingsBatch(
  scope: ImportScope,
  sourcePaths: string[],
  targetCategoryId: number | null,
): Promise<void> {
  const response = await authedFetch(`${scope.mappingEndpoint}/batch`, {
    method: "POST",
    json: { source_paths: sourcePaths, target_category_id: targetCategoryId },
  });
  if (!response) throw new ImportApiError("Не удалось связаться с сервером.");
  if (!response.ok) {
    throw new ImportApiError(
      await apiDetail(response, "Не удалось сохранить сопоставление."),
      response.status,
    );
  }
}

/**
 * Плоский список путей — в дерево.
 *
 * Узлы собираются по ПОЛНОМУ пути, а не по имени: «Кресла» под «Мебелью» и
 * «Кресла» под «Садом» — разные полки, и сложись они в один узел, товары
 * поехали бы не туда.
 */
export function buildCategoryTree(flat: CatalogCategory[]): CategoryNode[] {
  const idByPath = new Map(flat.map((row) => [row.path, row.id]));
  type Draft = {
    name: string;
    path: string;
    id: number | null;
    children: Map<string, Draft>;
  };
  const roots = new Map<string, Draft>();

  for (const row of flat) {
    let level = roots;
    const walked: string[] = [];
    for (const name of row.path.split(" / ")) {
      walked.push(name);
      const path = walked.join(" / ");
      let node = level.get(name);
      if (!node) {
        node = { name, path, id: idByPath.get(path) ?? null, children: new Map() };
        level.set(name, node);
      }
      level = node.children;
    }
  }

  const toArray = (level: Map<string, Draft>): CategoryNode[] =>
    Array.from(level.values())
      .map((node) => ({
        name: node.name,
        path: node.path,
        id: node.id,
        children: toArray(node.children),
      }))
      .sort((a, b) => a.name.localeCompare(b.name, "ru"));

  return toArray(roots);
}

/** id категории → её полный путь. Для подписи уже сопоставленной строки. */
export function pathsById(flat: CatalogCategory[]): Map<number, string> {
  return new Map(flat.map((row) => [row.id, row.path]));
}

/**
 * Путь поставщика по частям.
 *
 * Разделитель у каждого магазина свой, и угадывать его не приходится: делим по
 * любому из встреченных. Пустой результат отдаём одной частью — целой строкой,
 * потому что показать путь всё равно надо.
 */
export function splitSourcePath(raw: string): string[] {
  const parts = String(raw || "")
    .split(/\s*[>/›»|\\]\s*/)
    .map((part) => part.trim())
    .filter(Boolean);
  return parts.length ? parts : [String(raw || "")];
}

/**
 * Когда путь последний раз приезжал в импорте.
 *
 * Не дата, а «сколько прошло»: точное время здесь не нужно, нужен ответ на
 * вопрос «это живая категория или остаток от прошлогодней выгрузки».
 */
export function lastSeenLabel(iso: string | null | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const hours = Math.floor((Date.now() - date.getTime()) / 3600000);
  if (hours < 1) return "меньше часа назад";
  if (hours < 24) return `${hours} ${plural(hours, ["час", "часа", "часов"])} назад`;
  const days = Math.floor(hours / 24);
  if (days === 1) return "вчера";
  if (days < 30) return `${days} ${plural(days, ["день", "дня", "дней"])} назад`;
  return date.toLocaleDateString("ru-RU");
}

function plural(n: number, forms: [string, string, string]): string {
  const mod10 = n % 10;
  const mod100 = n % 100;
  if (mod10 === 1 && mod100 !== 11) return forms[0];
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return forms[1];
  return forms[2];
}
