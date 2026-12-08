/**
 * Чистая логика обзора каталога: секторы кольца, пробелы карточек, тон балла.
 *
 * Отдельно от `admin-catalog-overview.ts`, потому что тот тянет `auth-client`,
 * а это проверяет `node --test` без сборки (`tests/admin-categories.test.mjs`).
 * Поэтому импорты здесь только `import type`.
 */

import type { CompanyShare, QualityFacts, QualityGaps } from "./admin-catalog-overview";

/**
 * Сколько компаний получают свой сектор. Шестой сектор — «Остальные».
 *
 * Больше шести секторов кольцо не держит: соседние цвета перестают
 * различаться, и «кто сколько занял» читается уже только по легенде.
 */
export const DONUT_SLOTS = 5;

export type DonutSlice = {
  key: string;
  label: string;
  value: number;
  /** От всех товаров ветки: один знаменатель у сектора и у процента рядом. */
  share: number;
  /** Номер цвета 0..4; у «Остальных» `null`, они серые. */
  slot: number | null;
};

export function donutSlices(
  companies: Pick<CompanyShare, "company_id" | "name" | "products">[],
  total: number,
  limit: number = DONUT_SLOTS,
): DonutSlice[] {
  if (total <= 0) return [];
  const present = companies.filter((c) => c.products > 0);
  const head = present.length > limit ? present.slice(0, limit) : present;
  const tail = present.length > limit ? present.slice(limit) : [];

  const slices: DonutSlice[] = head.map((c, index) => ({
    key: String(c.company_id),
    label: c.name,
    value: c.products,
    share: c.products / total,
    slot: index,
  }));

  if (tail.length > 0) {
    const value = tail.reduce((sum, c) => sum + c.products, 0);
    slices.push({
      key: "rest",
      label: "Остальные компании",
      value,
      share: value / total,
      slot: null,
    });
  }
  return slices;
}

export type GapKey = keyof QualityGaps;

export const GAP_LABELS: Record<GapKey, string> = {
  no_description: "Мало текста для покупателя",
  few_images: "Одно фото или ни одного",
  no_attributes: "Нет характеристик",
  no_brand: "Не указан бренд",
  no_price: "Нет цены",
};

export type GapRow = { key: GapKey; label: string; count: number; share: number | null };

/**
 * Строки «чего не хватает». Доля от оценённых, а не от суммы строк: у одной
 * карточки бывает сразу несколько пробелов, и сумма строк больше числа товаров.
 */
export function gapRows(gaps: QualityGaps, rated: number): GapRow[] {
  return (Object.keys(GAP_LABELS) as GapKey[])
    .map((key) => ({
      key,
      label: GAP_LABELS[key],
      count: gaps[key],
      share: rated > 0 ? gaps[key] / rated : null,
    }))
    .sort((a, b) => b.count - a.count);
}

export type QualityTone = "weak" | "fair" | "good";

/** Порог один на обзор, таблицу компаний и карточку товара. */
export const QUALITY_FAIR_FROM = 40;
export const QUALITY_GOOD_FROM = 70;

export function qualityTone(score: number | null): QualityTone | null {
  if (score === null) return null;
  if (score < QUALITY_FAIR_FROM) return "weak";
  if (score < QUALITY_GOOD_FROM) return "fair";
  return "good";
}

export const QUALITY_TONE_LABELS: Record<QualityTone, string> = {
  weak: "Слабо",
  fair: "Средне",
  good: "Хорошо",
};

/**
 * Подписи составляющих балла. Ключи — из `PRODUCT_QUALITY_MAXES` в api-server;
 * максимумы приезжают с сервера, здесь только слова.
 */
export const QUALITY_PART_LABELS: Record<string, { label: string; hint: string }> = {
  images: { label: "Фото", hint: "Полный балл от пяти фото." },
  description: {
    label: "Текст для покупателя",
    hint: "Засчитывается текст, который видит покупатель. С новыми блоками полный балл от 300 знаков «О товаре». Без них от 600 знаков описания.",
  },
  attributes: { label: "Характеристики", hint: "Полный балл от пяти характеристик." },
  brand: { label: "Бренд", hint: "Укажите бренд товара." },
  about: { label: "О товаре", hint: "Блок засчитывается от 40 знаков." },
  equipment: { label: "Комплектация", hint: "Блок засчитывается от 40 знаков." },
  warranty: { label: "Гарантия", hint: "Блок засчитывается от 40 знаков." },
  price: { label: "Цена", hint: "Укажите цену больше нуля." },
};

/** Порог, от которого блок «О товаре», «Комплектация» или «Гарантия» засчитан. */
const BLOCK_MIN = 40;

const TEXT_BLOCKS: { key: keyof QualityFacts; label: string }[] = [
  { key: "about_len", label: "«О товаре»" },
  { key: "equipment_len", label: "«Комплектация»" },
  { key: "warranty_len", label: "«Гарантия»" },
  { key: "extra_info_len", label: "«Дополнительная информация»" },
];

const chars = (n: number) => `${n.toLocaleString("ru-RU")} зн.`;

function blockReason(length: number): string {
  if (length === 0) return "Блок пуст.";
  if (length < BLOCK_MIN) return `Длина ${chars(length)} Короче ${BLOCK_MIN} знаков, не засчитан.`;
  return `Длина ${chars(length)}`;
}

/**
 * Почему у составляющей столько очков: факт карточки словами.
 *
 * Очки считает сервер, здесь их не пересчитывают. Строка называет только то,
 * из чего очки вышли: «фото в карточке: 1», «описание скрыто блоками». Это
 * справка для отладки формулы на живых товарах, поэтому числа точные.
 */
export function qualityReason(key: string, facts: QualityFacts): string {
  switch (key) {
    case "images":
      return facts.image_count === 0 ? "Фото нет." : `Фото в карточке: ${facts.image_count}.`;
    case "attributes":
      return facts.attribute_count === 0
        ? "Характеристик нет."
        : `Характеристик в карточке: ${facts.attribute_count}.`;
    case "brand":
      return facts.has_brand ? "Бренд указан." : "Бренд не указан.";
    case "price":
      return facts.has_price ? "Цена указана." : "Цены нет или она нулевая.";
    case "about":
      return blockReason(facts.about_len);
    case "equipment":
      return blockReason(facts.equipment_len);
    case "warranty":
      return blockReason(facts.warranty_len);
    case "description": {
      if (facts.text_source === "description") {
        return facts.description_len === 0
          ? "Описания нет, новых блоков тоже."
          : `Засчитано описание: ${chars(facts.description_len)}`;
      }
      const filled = TEXT_BLOCKS.filter((b) => (facts[b.key] as number) > 0).map((b) => b.label);
      const hidden =
        facts.description_len > 0
          ? ` Описание (${chars(facts.description_len)}) покупатель не видит: заполнены ${filled.join(", ")}.`
          : "";
      return `Засчитан «О товаре»: ${facts.about_len === 0 ? "пусто" : chars(facts.about_len)}${hidden}`;
    }
    default:
      return "";
  }
}
