/**
 * Чистая логика экрана `/admin/catalog-attributes`: дерево, наследование,
 * поиск и подбор характеристики.
 *
 * Отдельно от `catalog-attributes.ts` потому, что тот тянет `auth-client` и
 * браузер, а это проверяет `node --test` без сборки
 * (`tests/catalog-attributes.test.mjs`). Поэтому импорты здесь только
 * `import type`: Node их стирает, а рантайм-импорт утащил бы весь клиент.
 *
 * Разбор решений — `services/api-server/docs/plans/2026-09-11-category-attributes-screen-v2-design.md`.
 */

import type {
  AttributeKind,
  AttributeValueUsage,
  ValueMapping,
  CatalogCategoryNode,
  CategoryAttributeNode,
  CategoryIndex,
  ColorValueInput,
  DictionaryAttribute,
} from "./catalog-attributes";

/** Полученная от группы характеристика вместе с группой, где её задали. */
export type InheritedAttribute = {
  attribute: CategoryAttributeNode;
  fromId: number;
  fromName: string;
};

export function indexById(nodes: CatalogCategoryNode[]): CategoryIndex {
  return new Map(nodes.map((node) => [node.id, node]));
}

/** Цепочка предков от ближнего к дальнему. Сам узел в неё не входит. */
export function ancestorsOf(node: CatalogCategoryNode, index: CategoryIndex): CatalogCategoryNode[] {
  const chain: CatalogCategoryNode[] = [];
  let current = node.parent_id === null ? undefined : index.get(node.parent_id);
  // Цикла в дереве быть не должно, но битые данные не повод повесить вкладку.
  const seen = new Set<number>([node.id]);
  while (current && !seen.has(current.id)) {
    chain.push(current);
    seen.add(current.id);
    current = current.parent_id === null ? undefined : index.get(current.parent_id);
  }
  return chain;
}

/**
 * Что категория получила от групп выше.
 *
 * Ближняя группа побеждает дальнюю — то же правило, что `DISTINCT ON ... ORDER
 * BY distance` в `get_spec_for_leaves` на сервере. Сервер собирает выгрузку
 * для нейронки, экран показывает то же человеку, и разойтись им нельзя.
 */
export function inheritedFor(
  node: CatalogCategoryNode,
  index: CategoryIndex,
): InheritedAttribute[] {
  const own = new Set(node.attributes.map((a) => a.attribute_id));
  const result: InheritedAttribute[] = [];
  const taken = new Set<number>();

  for (const ancestor of ancestorsOf(node, index)) {
    for (const attribute of ancestor.attributes) {
      if (own.has(attribute.attribute_id) || taken.has(attribute.attribute_id)) continue;
      taken.add(attribute.attribute_id);
      result.push({ attribute, fromId: ancestor.id, fromName: ancestor.name });
    }
  }
  return result;
}

/** Сколько характеристик нужно знать о товаре категории, считая полученные. */
export function attributeCount(node: CatalogCategoryNode, index: CategoryIndex): number {
  return node.attributes.length + inheritedFor(node, index).length;
}

/** В скольких узлах задана каждая характеристика: «в 12 категориях». */
export function categoriesByAttribute(nodes: CatalogCategoryNode[]): Map<number, number> {
  const counts = new Map<number, number>();
  for (const node of nodes) {
    for (const attribute of node.attributes) {
      counts.set(attribute.attribute_id, (counts.get(attribute.attribute_id) ?? 0) + 1);
    }
  }
  return counts;
}

/**
 * Сколько товаров узла имеют значение характеристики.
 *
 * Из `filled` узла — там посчитано по товарам самого узла для любой
 * характеристики, в том числе полученной от группы. Сервер без этого поля
 * знает число только для своего набора; для унаследованной строки тогда
 * `null` — «неизвестно», а не ноль.
 */
export function filledIn(node: CatalogCategoryNode, attributeId: number): number | null {
  if (node.filled) return node.filled[String(attributeId)] ?? 0;
  const own = node.attributes.find((a) => a.attribute_id === attributeId);
  return own ? own.filled_count : null;
}

/** Набор категории с тем, что пришло от групп: то, что нейронка спросит у товара. */
export function effectiveAttributes(node: CatalogCategoryNode, index: CategoryIndex): CategoryAttributeNode[] {
  return [...inheritedFor(node, index).map((i) => i.attribute), ...node.attributes];
}

/**
 * Готовность категории для кольца в дереве: сколько характеристик набора есть
 * хоть у одного её товара. `null` — набор не задан, и кольцо пунктирное.
 */
export function readiness(
  node: CatalogCategoryNode,
  index: CategoryIndex,
): { total: number; filled: number } | null {
  const attributes = effectiveAttributes(node, index);
  if (attributes.length === 0) return null;
  const filled = attributes.filter((a) => (filledIn(node, a.attribute_id) ?? 0) > 0).length;
  return { total: attributes.length, filled };
}

export type CategorySummary = {
  total: number;
  /** Есть хоть у одного товара категории. */
  filled: number;
  /** Нет ни у одного товара. */
  empty: number;
  /** Списков и цветов без канона: нейронке не к чему приводить. */
  withoutCanon: number;
};

/** Плитки над списком характеристик. Число — не список, канон ему не нужен. */
export function categorySummary(node: CatalogCategoryNode, index: CategoryIndex): CategorySummary {
  const attributes = effectiveAttributes(node, index);
  const filled = attributes.filter((a) => (filledIn(node, a.attribute_id) ?? 0) > 0).length;
  return {
    total: attributes.length,
    filled,
    empty: attributes.length - filled,
    withoutCanon: attributes.filter((a) => a.kind !== "number" && a.values_canonical === 0).length,
  };
}

function normalize(text: string): string {
  return text.toLowerCase().replace(/ё/g, "е");
}

function words(text: string): string[] {
  return normalize(text)
    .split(/[^\p{L}\p{N}]+/u)
    .filter(Boolean);
}

/**
 * Подходит ли имя под запрос.
 *
 * По словам, а не подстрокой: «цвет товара» обязан найти «Цвет», хотя
 * подстрокой его не содержит. Иначе человек, пишущий имя по-своему, не увидит
 * того, что уже заведено, и заведёт третий цвет. Слова короче трёх букв —
 * предлоги и недописанное — не считаются; запрос из одних таких ищется
 * вхождением, чтобы «цв» уже что-то показывал.
 */
export function matchesQuery(name: string, query: string): boolean {
  const needle = normalize(query.trim());
  if (!needle) return false;
  const queryWords = words(query).filter((word) => word.length >= 3);
  if (queryWords.length === 0) return normalize(name).includes(needle);
  const nameWords = words(name);
  return queryWords.some((q) => nameWords.some((w) => w.startsWith(q)));
}

export type UsedSuggestion = { attribute: DictionaryAttribute; categories: number };

export type Suggestions = {
  /** Уже задано хоть в одной категории: главный заслон от разнобоя. */
  used: UsedSuggestion[];
  /** Остальной справочник: то, что завели поставщики. */
  seen: DictionaryAttribute[];
  /** Точного имени нет нигде: можно создать новую. */
  canCreate: boolean;
};

/** Сколько записей поставщиков показывать: дальше идёт хвост по одному товару. */
export const SEEN_LIMIT = 8;

export function suggest(
  query: string,
  dictionary: DictionaryAttribute[],
  usage: Map<number, number>,
  taken: Set<number>,
): Suggestions {
  const needle = normalize(query.trim());
  if (!needle) return { used: [], seen: [], canCreate: false };

  const isExact = (attribute: DictionaryAttribute) => normalize(attribute.name.trim()) === needle;
  const matching = dictionary.filter(
    (attribute) => !taken.has(attribute.id) && matchesQuery(attribute.name, query),
  );

  const used = matching
    .filter((attribute) => usage.has(attribute.id))
    .map((attribute) => ({ attribute, categories: usage.get(attribute.id) ?? 0 }))
    .sort(
      (a, b) =>
        Number(isExact(b.attribute)) - Number(isExact(a.attribute)) ||
        b.categories - a.categories ||
        a.attribute.name.localeCompare(b.attribute.name, "ru"),
    );

  const seen = matching
    .filter((attribute) => !usage.has(attribute.id))
    .sort(
      (a, b) =>
        Number(isExact(b)) - Number(isExact(a)) ||
        b.product_count - a.product_count ||
        a.name.localeCompare(b.name, "ru"),
    )
    .slice(0, SEEN_LIMIT);

  return { used, seen, canCreate: !dictionary.some(isExact) };
}

/** Строка значения цвета в правке: hex человек может ещё не дописать. */
export type ColorValueDraft = {
  /** Стабильный ключ строки: имя меняется прямо во время ввода. */
  key: string;
  name: string;
  hex: string;
  baseColorId: number | null;
};

const HEX = /^#?([0-9a-f]{6})$/i;

/** `#RRGGBB` в одном виде или `null`, если это ещё не цвет. */
export function normalizeHex(input: string): string | null {
  const match = HEX.exec(input.trim());
  return match ? `#${match[1].toUpperCase()}` : null;
}

/**
 * Строки, которые можно отправить на сервер.
 *
 * Недописанная строка до запроса не доезжает: сервер отвечает 400 на цветовое
 * значение без базового цвета и проверяет hex по `#RRGGBB`. Одно имя уходит
 * один раз: второе с тем же именем сервер отверг бы как дубль.
 */
export function readyColorValues(rows: ColorValueDraft[]): ColorValueInput[] {
  const taken = new Set<string>();
  const result: ColorValueInput[] = [];

  for (const row of rows) {
    const display = row.name.trim();
    const hex = normalizeHex(row.hex);
    if (!display || !hex || row.baseColorId === null) continue;

    const key = display.toLowerCase();
    if (taken.has(key)) continue;
    taken.add(key);
    result.push({ display_value: display, color_hex: hex, base_color_id: row.baseColorId });
  }
  return result;
}

export type TreeView = {
  /** Узлы, которые рисуются. `null` — все: видимость решает раскрытость. */
  visible: Set<number> | null;
  /** Узлы, чьи дети видны. */
  open: Set<number>;
};

/**
 * Что показать в дереве.
 *
 * Без поиска раскрыто то, что раскрыл человек. С поиском видны совпадения и
 * путь до каждого, и путь раскрыт: свёрнутая ветка спрятала бы найденное.
 * Поиск по дереву — вхождением: имя категории пишут целиком, а не по словам.
 */
export function treeView(
  nodes: CatalogCategoryNode[],
  index: CategoryIndex,
  query: string,
  expanded: Set<number>,
  onlyWithoutSet = false,
): TreeView {
  const needle = normalize(query.trim());
  if (!needle && !onlyWithoutSet) return { visible: null, open: expanded };

  const visible = new Set<number>();
  const open = new Set<number>();
  for (const node of nodes) {
    if (needle && !normalize(node.name).includes(needle)) continue;
    // «Без набора» — категории, чьи товары нейронке спросить не о чем.
    // Пустая без товаров в работу не просится, группа — не место для товаров.
    if (onlyWithoutSet && !(node.is_leaf && node.product_count > 0 && readiness(node, index) === null)) continue;
    visible.add(node.id);
    for (const ancestor of ancestorsOf(node, index)) {
      visible.add(ancestor.id);
      open.add(ancestor.id);
    }
  }
  return { visible, open };
}

// ── Словарь значений характеристики ────────────────────────────────────────

/**
 * Ключ сравнения значений — тот же, что `mydb.attr_value_key` в базе
 * (миграция 182): регистр, лишние пробелы и «ё/е» не различаются. Экран
 * повторяет правило, чтобы подсказка «то же, что „Хром“» совпадала с тем, что
 * сделает склейка, а не с догадкой экрана.
 */
export function valueKey(value: string): string {
  return value.replace(/\s+/g, " ").trim().toLowerCase().replaceAll("ё", "е");
}

/**
 * Части значения-набора. «;» режет всегда. «/» — только у цвета: там
 * «Светло-серый/серый» — два цвета, а у «Типа комнаты» «Столовая/кухня» — одно
 * значение, и резать его нельзя.
 */
export function valueParts(value: string, kind: AttributeKind): string[] {
  const separator = kind === "color" ? /[;/]/ : /;/;
  return value
    .split(separator)
    .map((part) => part.replace(/\s+/g, " ").trim())
    .filter(Boolean);
}

/** Во что сойдётся неразобранное значение, насколько это видно без нейронки. */
export type ValueHint =
  /** Другое написание канонического значения: «хром» при «Хром». */
  | { kind: "same"; canon: string; canonId: number }
  /** Набор: у каждой части — канон, если нашёлся, иначе `null`. */
  | { kind: "parts"; parts: { text: string; canon: string | null; canonId: number | null }[] }
  /**
   * В написании есть основа канонического значения: «Дуб графит» → Графитовый.
   * Догадка, а не правило: первой кнопкой, но решает человек.
   */
  | { kind: "similar"; canon: string; canonId: number }
  /** Правилом не решается: опечатка, синоним, не значение вовсе. */
  | { kind: "none" };

/** Написание, сведённое решением: «краасный» → Красный. */
export type ValueAlias = {
  raw_key: string;
  product_count: number;
  decided_by: ValueMapping["decided_by"];
  /** Куда ещё свёл тот же набор: «хром;белый» у Белого — «+ Хром». */
  also: string[];
};

export type CanonValue = AttributeValueUsage & { aliases: ValueAlias[] };

export type PendingValue = {
  value: AttributeValueUsage;
  hint: ValueHint;
  /** Нейронка не уверена (`skip`): решает человек. */
  skipped: boolean;
};

export type DictionaryView = {
  canon: CanonValue[];
  /** Неканонические значения, у которых есть товары, — очередь на разбор. */
  pending: PendingValue[];
  pendingProducts: number;
  /** Неканонических значений без единого товара: разбирать там нечего. */
  idle: number;
  /** Написания, признанные «не значением»: у товаров их больше нет. */
  notValues: ValueAlias[];
};

/**
 * Словарь характеристики для экрана: канон со сведёнными в него написаниями,
 * очередь с подсказкой, во что каждое значение сойдётся, и то, что признано
 * «не значением».
 *
 * Подсказка — правило, решение — соответствие (NEC-591). «Хром;белый» у цвета
 * запись уже разложит сама, а строка, записанная раньше, стоит в очереди, пока
 * по ней не решат. `query` фильтрует по ключу, поэтому «чер» найдёт и «Чёрный».
 */
export function dictionaryView(
  values: AttributeValueUsage[],
  kind: AttributeKind,
  query: string,
  mappings: ValueMapping[] = [],
): DictionaryView {
  const canonByKey = new Map<string, { id: number; display: string }>();
  for (const value of values) {
    if (value.is_canonical) canonByKey.set(valueKey(value.display_value), { id: value.id, display: value.display_value });
  }
  const nameById = new Map(values.filter((v) => v.is_canonical).map((v) => [v.id, v.display_value]));
  const alias = (m: ValueMapping, selfId: number | null = null): ValueAlias => ({
    raw_key: m.raw_key,
    product_count: m.product_count,
    decided_by: m.decided_by,
    // Цель из другой характеристики («Колеровка: Да») здесь не видна по имени:
    // её значения в этот словарь не входят, и строка просто её не упоминает.
    also: m.canonical_value_ids
      .filter((id) => id !== selfId)
      .map((id) => nameById.get(id))
      .filter((name): name is string => name !== undefined),
  });
  const skippedKeys = new Set(mappings.filter((m) => m.action === "skip").map((m) => m.raw_key));

  const needle = valueKey(query);
  const matches = (value: AttributeValueUsage) => !needle || valueKey(value.display_value).includes(needle);

  // Канон находится и по сведённому в него написанию: ищут «шампань» — видят Золотой.
  const canon: CanonValue[] = values
    .filter((value) => value.is_canonical)
    .map((value) => ({
      ...value,
      aliases: mappings
        .filter((m) => m.action === "map" && m.canonical_value_ids.includes(value.id))
        .sort((a, b) => b.product_count - a.product_count)
        .map((m) => alias(m, value.id)),
    }))
    .filter((value) => matches(value) || value.aliases.some((a) => valueKey(a.raw_key).includes(needle)));
  const pending: PendingValue[] = [];
  let idle = 0;
  for (const value of values) {
    if (value.is_canonical) continue;
    if (value.product_count === 0) {
      idle += 1;
      continue;
    }
    if (!matches(value)) continue;
    pending.push({
      value,
      hint: hintFor(value.display_value, kind, canonByKey),
      skipped: skippedKeys.has(valueKey(value.display_value)),
    });
  }

  return {
    canon,
    pending,
    pendingProducts: pending.reduce((sum, item) => sum + item.value.product_count, 0),
    idle,
    notValues: mappings.filter((m) => m.action === "not_value").map((m) => alias(m)),
  };
}

function hintFor(
  display: string,
  kind: AttributeKind,
  canonByKey: Map<string, { id: number; display: string }>,
): ValueHint {
  const parts = valueParts(display, kind);
  if (parts.length > 1) {
    return {
      kind: "parts",
      parts: parts.map((text) => {
        const found = canonByKey.get(valueKey(text));
        return { text, canon: found?.display ?? null, canonId: found?.id ?? null };
      }),
    };
  }
  const key = valueKey(display);
  const same = canonByKey.get(key);
  if (same) return { kind: "same", canon: same.display, canonId: same.id };
  const similar = similarCanon(key, canonByKey);
  return similar ? { kind: "similar", canon: similar.display, canonId: similar.id } : { kind: "none" };
}

/** Основа слова — первые пять букв: «графит» и «Графитовый», «серый» и «светло-серый». */
const STEM = 5;

/**
 * Каноническое значение, чья основа есть в написании. Из нескольких — с самым
 * длинным именем: «Светлое дерево» точнее «Светлого». Основа короче четырёх
 * букв («Хром» — целиком четыре) слишком много находила бы случайно.
 */
function similarCanon(
  key: string,
  canonByKey: Map<string, { id: number; display: string }>,
): { id: number; display: string } | null {
  let best: { id: number; display: string } | null = null;
  let bestLength = 0;
  for (const [canonKey, canon] of canonByKey) {
    const stem = canonKey.slice(0, STEM);
    if (stem.length < 4 || !key.includes(stem)) continue;
    if (canonKey.length > bestLength) {
      best = canon;
      bestLength = canonKey.length;
    }
  }
  return best;
}

/**
 * Текст подтверждения «не значение». Кнопка снимает значение у всех товаров
 * сразу, и новые такие импорт больше не запишет; отменить с экрана нельзя
 * (затронутые товары записаны в решение, но ручки отмены нет), поэтому число
 * товаров — в самом вопросе, а кнопка красная.
 */
export function notValueConfirm(display: string, productCount: number) {
  // Родительный падеж: «у 1 товара», «у 21 товара», «у 5 товаров», «у 11 товаров».
  const n = Math.abs(productCount);
  const products = n % 10 === 1 && n % 100 !== 11 ? "товара" : "товаров";
  return {
    title: `«${display}» — не значение?`,
    message:
      `Значение снимется у ${productCount} ${products} сразу, а новые такие импорт больше не запишет. ` +
      "Отменить это на экране нельзя.",
    confirmLabel: "Убрать у товаров",
    danger: true,
  };
}
