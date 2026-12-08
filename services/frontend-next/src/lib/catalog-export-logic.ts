/**
 * Выгрузка каталога в шаблон: выбор, счёт и подписи — без сети и без React.
 *
 * Отдельно от `catalog-export.ts`, чтобы проверяться `node --test`: экран
 * называет числа («выгрузим 197 товаров»), и ошибка в счёте выглядит на живой
 * странице правдоподобно.
 */

/** Столько товаров помещается в один файл (`EXPORT_MAX_ROWS` импортёра). */
export const EXPORT_MAX_PRODUCTS = 10000;

export type ExportCategory = {
  id: number;
  path: string;
  products: number;
  /** Из них без артикула: в файл они не попадут. */
  without_sku?: number;
  is_verified: boolean;
};

export type ExportOverview = {
  total: number;
  uncategorized: number;
  without_sku?: number;
  uncategorized_without_sku?: number;
  categories: ExportCategory[];
};

/**
 * Сколько товаров войдёт в файл (`products`) и сколько не войдёт из-за пустого
 * артикула (`withoutSku`). Без артикула товар не загрузить обратно: импорт
 * узнаёт товары по артикулу и завёл бы дубль, поэтому сервер такие пропускает.
 */
export type ExportCount = { products: number; withoutSku: number };

/**
 * Что выгружаем. `all` — весь каталог, товары без категории тоже; `picked` —
 * отмеченные категории и, если отмечено, товары без категории.
 */
export type ExportSelection =
  | { mode: "all" }
  | { mode: "picked"; categoryIds: number[]; uncategorized: boolean };

const SEP = " / ";

function inside(path: string, parent: string): boolean {
  return path === parent || path.startsWith(parent + SEP);
}

/**
 * Сколько товаров попадёт в файл.
 *
 * Сервер берёт категорию вместе с подкатегориями, а список плоский: в нём и
 * «Свет», и «Свет / Люстры». Поэтому считаем по пути, а не складываем отмеченные
 * строки — иначе отмеченные родитель и ребёнок посчитали бы люстры дважды.
 */
export function selectedProducts(overview: ExportOverview, selection: ExportSelection): ExportCount {
  let all: number;
  let missing: number;
  if (selection.mode === "all") {
    all = overview.total;
    missing = overview.without_sku ?? 0;
  } else {
    const picked = overview.categories.filter((c) => selection.categoryIds.includes(c.id));
    const inScope = overview.categories.filter((c) => picked.some((p) => inside(c.path, p.path)));
    all = inScope.reduce((sum, c) => sum + c.products, 0);
    missing = inScope.reduce((sum, c) => sum + (c.without_sku ?? 0), 0);
    if (selection.uncategorized) {
      all += overview.uncategorized;
      missing += overview.uncategorized_without_sku ?? 0;
    }
  }
  return { products: all - missing, withoutSku: missing };
}

/** Сколько товаров строки войдёт в файл. */
export function exportableProducts(category: ExportCategory): number {
  return category.products - (category.without_sku ?? 0);
}

/** Подпись под строкой категории: модерация и товары без артикула. */
export function categoryNote(category: ExportCategory): string | null {
  const parts: string[] = [];
  if (!category.is_verified) parts.push("На проверке");
  const missing = category.without_sku ?? 0;
  if (missing > 0) parts.push(`без артикула ${number(missing)} — не войдут`);
  return parts.length ? parts.join(" · ") : null;
}

/** Строка запроса к ручке файла. Пустая — весь каталог. */
export function exportQuery(selection: ExportSelection): string {
  if (selection.mode === "all") return "";
  const params = new URLSearchParams();
  // Пустой список сервер читает как «все категории»; `0` — «ни одной», и
  // остаются только товары без категории.
  const ids = selection.categoryIds.length ? selection.categoryIds : [0];
  for (const id of ids) params.append("category_id", String(id));
  params.set("uncategorized", selection.uncategorized ? "true" : "false");
  return `?${params.toString()}`;
}

/** Поиск по пути без учёта регистра и «ё». */
export function filterCategories(list: ExportCategory[], query: string): ExportCategory[] {
  const norm = (text: string) => text.toLowerCase().replaceAll("ё", "е");
  const needle = norm(query.trim());
  if (!needle) return list;
  return list.filter((c) => norm(c.path).includes(needle));
}

/** Имя файла из `Content-Disposition`; без него — запасное. */
export function fileNameFromDisposition(header: string | null, fallback: string): string {
  const match = header?.match(/filename="?([^";]+)"?/i);
  return match?.[1]?.trim() || fallback;
}

export function pluralProducts(count: number): string {
  const mod10 = count % 10;
  const mod100 = count % 100;
  if (mod10 === 1 && mod100 !== 11) return "товар";
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return "товара";
  return "товаров";
}

function number(value: number): string {
  return value.toLocaleString("ru-RU");
}

/** Надпись на кнопке и причина, по которой она неактивна. */
export function downloadState(counts: ExportCount, selection: ExportSelection): {
  label: string;
  disabled: boolean;
  hint: string | null;
} {
  const count = counts.products;
  const missing = counts.withoutSku;
  if (selection.mode === "picked" && selection.categoryIds.length === 0 && !selection.uncategorized) {
    return { label: "Скачать файл", disabled: true, hint: "Отметьте хотя бы одну категорию." };
  }
  if (count === 0 && missing > 0) {
    return {
      label: "Скачать файл",
      disabled: true,
      hint: `У ${missing === 1 ? "этого товара" : "этих товаров"} нет артикула, а без него товар не загрузить обратно из файла. Добавьте артикул в карточке товара.`,
    };
  }
  if (count === 0) {
    return { label: "Скачать файл", disabled: true, hint: "В выбранном нет товаров." };
  }
  if (count > EXPORT_MAX_PRODUCTS) {
    return {
      label: "Скачать файл",
      disabled: true,
      hint: `В один файл помещается ${number(EXPORT_MAX_PRODUCTS)} товаров, а выбрано ${number(count)}. Выгрузите каталог частями — по категориям.`,
    };
  }
  return {
    label: `Скачать ${number(count)} ${pluralProducts(count)}`,
    disabled: false,
    hint:
      missing > 0
        ? `Не войдут товары без артикула: ${number(missing)}. Без него товар не загрузить обратно — добавьте артикул в карточке.`
        : null,
  };
}

/** Что сказать после скачивания. `skipped` — товары без артикула, их в файле нет. */
export function downloadedToast(products: number, skipped: number): string {
  const head = `Файл скачан: ${number(products)} ${pluralProducts(products)}`;
  if (skipped <= 0) return head;
  return `${head}. Не вошли товары без артикула: ${number(skipped)} — добавьте его в карточке.`;
}
