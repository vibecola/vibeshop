/**
 * Раскладка товаров папки по полкам: счёт разделов и все подписи экрана.
 *
 * Без сети и без React, поэтому её проверяет `tests/category-placement.test.mjs`
 * под `node --test`. Импорты здесь только типовые: Node снимает типы, но алиас
 * `@/` не разрешает.
 *
 * Тексты по правилам интерфейса: без тире, одна мысль в предложении.
 */

import type { ImportScope } from "./catalog-import-scope";
import type { CatalogCategory } from "./category-mappings";
import type { PlacementCard, PlacementTotals, SectionSummaryRow } from "./category-placement";

const SEP = " / ";

export function plural(n: number, forms: [string, string, string]): string {
  const mod10 = n % 10;
  const mod100 = n % 100;
  if (mod10 === 1 && mod100 !== 11) return forms[0];
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return forms[1];
  return forms[2];
}

/** Число с неразрывными пробелами между разрядами: в узкой карточке «1 234» не разорвётся. */
export function num(n: number): string {
  return new Intl.NumberFormat("ru-RU").format(n);
}

export function products(n: number): string {
  return `${num(n)} ${plural(n, ["товар", "товара", "товаров"])}`;
}

/** «из 54 товаров», «из 21 товара». */
function ofProducts(n: number): string {
  return `${num(n)} ${n % 10 === 1 && n % 100 !== 11 ? "товара" : "товаров"}`;
}

export function leafName(path: string): string {
  const parts = path.split(SEP);
  return parts[parts.length - 1] || path;
}

/** id разделов: категорий, у которых есть подкатегории. */
export function sectionIds(flat: CatalogCategory[]): Set<number> {
  const idByPath = new Map(flat.map((row) => [row.path, row.id]));
  const result = new Set<number>();
  for (const row of flat) {
    const parts = row.path.split(SEP);
    for (let i = 1; i < parts.length; i += 1) {
      const id = idByPath.get(parts.slice(0, i).join(SEP));
      if (id != null) result.add(id);
    }
  }
  return result;
}

/** Сколько полок (категорий без подкатегорий) под каждым разделом, на любой глубине. */
export function shelfCounts(flat: CatalogCategory[]): Map<number, number> {
  const sections = sectionIds(flat);
  const idByPath = new Map(flat.map((row) => [row.path, row.id]));
  const counts = new Map<number, number>();
  for (const row of flat) {
    if (sections.has(row.id)) continue;
    const parts = row.path.split(SEP);
    for (let i = 1; i < parts.length; i += 1) {
      const id = idByPath.get(parts.slice(0, i).join(SEP));
      if (id != null) counts.set(id, (counts.get(id) ?? 0) + 1);
    }
  }
  return counts;
}

export function sectionLabel(shelves: number): string {
  return `Раздел, ${num(shelves)} ${plural(shelves, ["полка", "полки", "полок"])}`;
}

/** До трёх слов, по которым сервер узнал полку. Объяснение важнее числа: ему верят. */
export function matchedHint(cards: PlacementCard[]): string {
  const words = [...new Set(cards.flatMap((card) => card.matched ?? []))].slice(0, 3);
  return words.length ? `Похоже на товары этой полки: ${words.join(", ")}` : "";
}

export function placeButtonLabel(count: number, path: string): string {
  return `Разложить ${num(count)} в «${leafName(path)}»`;
}

export function progress(totals: PlacementTotals): { placed: number; total: number; percent: number } {
  const total = totals.groups;
  const placed = Math.max(0, total - totals.waiting);
  return { placed, total, percent: total ? Math.round((placed / total) * 100) : 100 };
}

export type FolderSection = { groups: number; products: number; path: string };

/** Сводка сервера по папкам: одна папка может лежать в нескольких разделах сразу. */
export function summaryByFolder(rows: SectionSummaryRow[]): Map<string, FolderSection> {
  const result = new Map<string, FolderSection>();
  for (const row of rows) {
    const prev = result.get(row.source_path_norm);
    result.set(row.source_path_norm, {
      groups: (prev?.groups ?? 0) + row.groups,
      products: (prev?.products ?? 0) + row.products,
      path: prev?.path ?? row.category.path,
    });
  }
  return result;
}

export function placeHref(scope: Pick<ImportScope, "placementHref">, folder: string): string {
  return `${scope.placementHref}?folder=${encodeURIComponent(folder)}`;
}

export function sectionConfirmMessage(sectionPath: string, waiting: number | null, suggested: number | null): string {
  const base = `Товары появятся в разделе «${leafName(sectionPath)}», но не на полках. Покупатели ищут товары на полках.`;
  if (waiting == null || suggested == null || waiting === 0) {
    return `${base} Мы подскажем, куда разложить каждый товар.`;
  }
  return `${base} Для ${num(suggested)} из ${ofProducts(waiting)} есть подсказка.`;
}

export function retargetMessage(following: number, manual: number): string {
  return `Переедут за папкой: ${products(following)}. Разложенные вами останутся на полках: ${products(manual)}.`;
}

export function unmapMessage(following: number, manual: number): string {
  const head = `С витрины уйдут товары, которые следуют за папкой: ${products(following)}.`;
  return manual > 0 ? `${head} Разложенные вами останутся на полках: ${products(manual)}.` : head;
}

export function placedToast(moved: number, path: string): string {
  return `${products(moved)} на полке «${leafName(path)}». Импорт их больше не сдвинет.`;
}

export function followedToast(moved: number): string {
  return `${products(moved)} снова ${plural(moved, ["следует", "следуют", "следуют"])} за папкой.`;
}

/**
 * Карточка-задача в очереди: откуда взялись товары в разделе.
 *
 * Одна папка названа по имени вместе с разделом: человек узнаёт свою папку и
 * сразу видит, куда её положили. У нескольких папок имён нет, там счёт.
 */
export function sectionsBannerText(folders: number, single: { folder: string; section: string } | null): string {
  if (folders === 1 && single) {
    return `Папка «${single.folder}» положена в раздел «${leafName(single.section)}» целиком, а не на полку внутри него.`;
  }
  const where = folders % 10 === 1 && folders % 100 !== 11 ? "папке" : "папках";
  return `В ${num(folders)} ${where} выбран общий раздел, а не полка внутри него.`;
}

/**
 * `folders` — сколько папок это дали. Пульт папок не считает и передаёт число
 * товаров: «5 товаров в общих разделах» там терпимо, а в очереди, где папка
 * одна и названа по имени, «в разделах» звучало бы как две беды вместо одной.
 */
export function productsInSectionsTitle(count: number, folders: number = count): string {
  const verb = plural(count, ["лежит", "лежат", "лежат"]);
  const where = plural(folders, ["общем разделе", "общих разделах", "общих разделах"]);
  return `${products(count)} ${verb} в ${where}`;
}

/** Строка папки в очереди: сколько её товаров в разделе и почему это плохо. */
export function inSectionLine(count: number, sectionPath: string): string {
  return `${products(count)} в разделе «${leafName(sectionPath)}», а не на полке. Покупатели их не найдут.`;
}

/** Сколько товаров ещё ждёт на экране раскладки. */
export function remainingLabel(waiting: number): string {
  return `Осталось разложить: ${products(waiting)}`;
}

/** Заголовок блока «без подсказки». */
export function unsuggestedTitle(count: number): string {
  return `Выберите полку сами: ${products(count)}`;
}
