/**
 * Раскладка товаров папки поставщика по полкам.
 *
 * Папку сопоставили с разделом («Декор»), а не с полкой: товары лежат в разделе,
 * и покупатель не находит их ни на одной полке. Сервер подсказывает полку по
 * названию каждого товара, компания соглашается или выбирает сама. Положенное на
 * полку импорт больше не двигает (api-server, миграция 170).
 */

import { authedFetch } from "@/lib/auth-client";
import { adminImportScope, cabinetImportScope, type ImportScope } from "@/lib/catalog-import-scope";
import { apiDetail, ImportApiError } from "@/lib/import-api";

export type PlacementCategory = { id: number; path: string };
export type PlacementNode = PlacementCategory & { is_leaf: boolean };

/** Одна группа товаров папки. `matched` — слова, по которым узнана полка. */
export type PlacementCard = {
  group_id: number;
  name: string;
  thumbnail: string | null;
  products: number;
  matched?: string[];
};

/**
 * `waiting` — сколько групп надо разложить: лежат в разделе или ещё без категории.
 * `manual` — разложены человеком, импорт их не двигает. `following` — следуют за папкой.
 */
export type PlacementTotals = {
  groups: number;
  products: number;
  in_section: number;
  waiting: number;
  manual: number;
  following: number;
};

export type PlacementSuggestion = { category: PlacementCategory; groups: PlacementCard[] };

export type PlacementOverview = {
  folder: { source_path_raw: string; source_path_norm: string; target: PlacementNode | null };
  section: PlacementNode | null;
  totals: PlacementTotals;
  suggestions: PlacementSuggestion[];
  unsuggested: PlacementCard[];
  placed: { category: PlacementCategory; groups: number }[];
};

export type PlacementResult = { moved: number; category: PlacementCategory | null };

export type SectionSummaryRow = {
  source_path_norm: string;
  category: PlacementCategory;
  groups: number;
  products: number;
};

async function readJson<T>(response: Response | null, fallback: string): Promise<T> {
  if (!response) throw new ImportApiError("Не удалось связаться с сервером.");
  if (!response.ok) throw new ImportApiError(await apiDetail(response, fallback), response.status);
  return (await response.json()) as T;
}

/** `sectionId` — раздел, выбранный в шторке, но ещё не сохранённый. */
export async function fetchPlacement(
  scope: ImportScope,
  folder: string,
  sectionId?: number | null,
): Promise<PlacementOverview> {
  const params = new URLSearchParams({ folder });
  if (sectionId != null) params.set("section_id", String(sectionId));
  return readJson(
    await authedFetch(`${scope.placementEndpoint}?${params.toString()}`),
    "Не удалось получить товары папки.",
  );
}

export async function placeGroups(
  endpoint: string,
  groupIds: number[],
  categoryId: number,
): Promise<PlacementResult> {
  return readJson(
    await authedFetch(endpoint, { method: "POST", json: { group_ids: groupIds, category_id: categoryId } }),
    "Не удалось разложить товары.",
  );
}

export async function followFolder(endpoint: string, groupIds: number[]): Promise<PlacementResult> {
  return readJson(
    await authedFetch(endpoint, { method: "POST", json: { group_ids: groupIds, follow_folder: true } }),
    "Не удалось вернуть товары к папке.",
  );
}

export async function fetchPlacementSummary(scope: ImportScope): Promise<SectionSummaryRow[]> {
  const data = await readJson<unknown>(
    await authedFetch(scope.placementSummaryEndpoint),
    "Не удалось посчитать товары в разделах.",
  );
  return Array.isArray(data) ? (data as SectionSummaryRow[]) : [];
}

/**
 * Адрес записи раскладки для карточки товара, у которой есть только компания.
 * Берётся из тех же областей импорта, чтобы адрес жил в одном месте.
 */
export function placementEndpointForCompany(companyId: number | null): string {
  return companyId == null
    ? cabinetImportScope(0).placementEndpoint
    : adminImportScope(companyId).placementEndpoint;
}
