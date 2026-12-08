/**
 * Заголовок, описание и бренд товара для выдачи и разметки.
 *
 * Модуль чистый — без импортов через `@/`, — чтобы тест читал его напрямую.
 *
 * **Описание раньше начиналось с цены и продавца** («35 054 ₽. ДВЕРЯГИН.
 * Барный стул…», а без текста — только «115 000 ₽. ПроЗа Юг»), и та же строка
 * уходила в `Product.description`. Аудит 2026-12-04: у всех 150 обойдённых
 * карточек описание начиналось с цифры, а поисковик видит в таких сниппетах
 * шаблон, а не описание товара. Теперь сначала то, что сказано о товаре (или
 * три его характеристики), а цена, наличие и продавец — в конце.
 *
 * **Заголовки вариантов совпадали.** Импорт заводит отдельный товар на каждую
 * отделку, и у шести «Стул Анастасия барный» был один title на шесть адресов:
 * они даже не в одной группе, осей у них нет, различаются только артикулом.
 * Поэтому к названию дописываются значения осей варианта, а если осей нет —
 * артикул, пока заголовок остаётся коротким.
 */

export type ProductStockKind = "in_stock" | "on_order" | "out_of_stock";

export type ProductSeoInput = {
  name: string;
  sku: string;
  /** Уже отформатированная цена («35 054 ₽») или `null`, если цены нет. */
  priceText: string | null;
  stock: ProductStockKind;
  /** Старое описание из фида, чаще HTML. */
  description: string;
  aboutProduct: string;
  attributes: { name: string; value: string }[];
  /** Оси варианта со значением этого товара. */
  axes: { name: string; current: string | null }[];
  companyName: string;
};

const BRAND_SUFFIX = " — Благоустрой";
/** Длиннее выдача заголовок всё равно обрежет. */
const TITLE_LIMIT = 70;
/** Артикул дописывается, только пока заголовок без суффикса укладывается сюда. */
const TITLE_WITH_SKU_LIMIT = 60;
const DESCRIPTION_LIMIT = 160;
/**
 * Хвост «цена, наличие, продавец» длиннее этого теряет продавца: название
 * вроде «Сеть салонов дверей и интерьерных решений ДВЕРЯГИН» оставляло на
 * текст о товаре полстроки. Продавец есть в разметке и на странице.
 */
const TAIL_LIMIT = 60;
/** Описание в разметке целиком, но не простынёй из фида. */
const SCHEMA_DESCRIPTION_LIMIT = 5000;

const ENTITIES: Record<string, string> = {
  amp: "&",
  quot: '"',
  apos: "'",
  lt: "<",
  gt: ">",
  nbsp: " ",
  laquo: "«",
  raquo: "»",
  mdash: "—",
  ndash: "–",
  hellip: "…",
};

/** Текст без тегов и сущностей, пробелы схлопнуты. */
export function productPlainText(raw: string): string {
  return String(raw ?? "")
    .replace(/<\s*br\s*\/?>/gi, " ")
    .replace(/<\/(p|div|li|h[1-6])>/gi, ". ")
    .replace(/<[^>]*>/g, " ")
    .replace(/&(#\d+|[a-z]+);/gi, (entity, code: string) => {
      if (code.startsWith("#")) {
        const char = Number(code.slice(1));
        return Number.isFinite(char) && char > 0 ? String.fromCodePoint(char) : " ";
      }
      return ENTITIES[code.toLowerCase()] ?? entity;
    })
    .replace(/\s+/g, " ")
    // Точка, вставленная за закрытым абзацем, не должна дублировать свою.
    .replace(/([.!?…:;])\s*\.(\s|$)/g, "$1$2")
    .replace(/^[\s.]+/, "")
    .trim();
}

const lower = (value: string) => value.toLocaleLowerCase("ru");

/**
 * Значения осей, которых ещё нет в названии: «Стул Анастасия, дуб, 45 см».
 * Название, где значение уже написано, его второй раз не получает.
 */
function axisSuffix(input: ProductSeoInput): string {
  const name = lower(input.name);
  return input.axes
    .map((axis) => axis.current?.trim() ?? "")
    .filter((value) => value && !name.includes(lower(value)))
    .join(", ");
}

export function productTitle(input: ProductSeoInput): string {
  const name = input.name.trim();
  const axes = axisSuffix(input);
  const sku = input.sku.trim();
  let title = name;
  if (axes) {
    title = `${name}, ${axes}`;
  } else if (sku && !lower(name).includes(lower(sku))) {
    const withSku = `${name}, арт. ${sku}`;
    if (withSku.length <= TITLE_WITH_SKU_LIMIT) title = withSku;
  }
  const branded = `${title}${BRAND_SUFFIX}`;
  return branded.length <= TITLE_LIMIT ? branded : title;
}

/** Три коротких характеристики словами: «Материал: дуб; ширина: 45 см». */
export function specSummary(attributes: ProductSeoInput["attributes"], count = 3): string {
  return attributes
    .map((attr) => ({
      name: attr.name.trim(),
      value: attr.value
        .split(";")
        .map((part) => part.trim())
        .filter(Boolean)
        .join(", "),
    }))
    .filter((attr) => attr.name && attr.value && attr.value.length <= 40)
    .slice(0, count)
    .map((attr, index) => `${index === 0 ? attr.name : lower(attr.name)}: ${attr.value}`)
    .join("; ");
}

/** Обрезка по границе слова. `null`, если не влезает даже первое слово. */
function cutOnWord(text: string, limit: number): string | null {
  if (text.length <= limit) return text;
  const cut = text.slice(0, limit - 1);
  const space = cut.lastIndexOf(" ");
  if (space < limit / 3) return null;
  return `${cut.slice(0, space).replace(/[\s,.;:—–-]+$/, "")}…`;
}

/** Целые предложения, пока влезают; первое длинное — по слову с «…». */
function leadOf(text: string, limit: number): string {
  if (!text || limit < 20) return "";
  const sentences = text.match(/[^.!?…]+[.!?…]*/g)?.map((s) => s.trim()).filter(Boolean) ?? [];
  let lead = "";
  for (const sentence of sentences) {
    const next = lead ? `${lead} ${sentence}` : sentence;
    if (next.length > limit) break;
    lead = next;
  }
  return lead || cutOnWord(text, limit) || "";
}

const STOCK_TEXT: Record<ProductStockKind, string> = {
  in_stock: "в наличии",
  on_order: "под заказ",
  out_of_stock: "нет в наличии",
};

/**
 * Описание для выдачи и превью, не длиннее 160 знаков: что это за товар,
 * потом цена, наличие и продавец.
 */
export function productMetaDescription(input: ProductSeoInput): string {
  const offer = `${input.priceText ? `Цена ${input.priceText}` : "Цена по запросу"}, ${STOCK_TEXT[input.stock]}`;
  const seller = input.companyName.trim();
  const withSeller = seller ? `${offer}, продавец — ${seller}.` : `${offer}.`;
  const tailText = withSeller.length <= TAIL_LIMIT ? withSeller : `${offer}.`;

  const text = productPlainText(input.aboutProduct) || productPlainText(input.description);
  const room = DESCRIPTION_LIMIT - tailText.length - 1;
  let lead = leadOf(text, room);
  if (!lead) {
    const specs = specSummary(input.attributes);
    lead = specs ? (cutOnWord(specs, room) ?? "") : "";
  }
  if (!lead) lead = cutOnWord(input.name.trim(), room) ?? "";
  if (!lead) return cutOnWord(tailText, DESCRIPTION_LIMIT) ?? tailText;

  const closed = /[.!?…]$/.test(lead) ? lead : `${lead}.`;
  return `${closed} ${tailText}`;
}

/**
 * `Product.description` в разметке: только текст о товаре, без цены и
 * продавца — они уже есть в `offers`. Текста нет — характеристики; нет и их —
 * `null`, и свойства в разметке не будет.
 */
export function productSchemaDescription(input: ProductSeoInput): string | null {
  const text = [productPlainText(input.aboutProduct), productPlainText(input.description)]
    .filter(Boolean)
    .join(" ");
  if (text) return cutOnWord(text, SCHEMA_DESCRIPTION_LIMIT) ?? text.slice(0, SCHEMA_DESCRIPTION_LIMIT);
  const specs = specSummary(input.attributes, 6);
  return specs ? `${specs}.` : null;
}

/**
 * Страны, которые фиды кладут в поле бренда. «Бренд: Беларусь» — это страна
 * производства, а не марка: в разметке она идёт в `countryOfOrigin`, на
 * странице — подписью «Страна».
 */
const COUNTRIES = new Set(
  [
    "Россия",
    "РФ",
    "Беларусь",
    "Белоруссия",
    "Республика Беларусь",
    "Казахстан",
    "Узбекистан",
    "Армения",
    "Китай",
    "КНР",
    "Турция",
    "Италия",
    "Германия",
    "Польша",
    "Испания",
    "Португалия",
    "Франция",
    "Чехия",
    "Словакия",
    "Сербия",
    "Литва",
    "Латвия",
    "Эстония",
    "Финляндия",
    "Швеция",
    "Дания",
    "Нидерланды",
    "Бельгия",
    "Австрия",
    "Швейцария",
    "Великобритания",
    "США",
    "Индия",
    "Индонезия",
    "Малайзия",
    "Вьетнам",
    "Таиланд",
    "Тайвань",
    "Корея",
    "Южная Корея",
    "Япония",
    "Египет",
    "ОАЭ",
    "Иран",
    "Бразилия",
  ].map(lower),
);

/** Название страны, а не марки. */
export function isCountryName(raw: string): boolean {
  return COUNTRIES.has(lower(raw.trim()));
}

export function brandOrCountry(raw: string): { brand: string | null; country: string | null } {
  const value = raw.trim();
  if (!value) return { brand: null, country: null };
  return isCountryName(value) ? { brand: null, country: value } : { brand: value, country: null };
}
