import type { IconName } from "@/components/icons";
import {
  BLOCK_GROUPS,
  BLOCK_META,
  blockId,
  blocksOfGroup,
  type ArticleBlock,
  type BlockGroup,
  type BlockType,
} from "@/lib/articles";
import { escapeLines, plainText } from "@/lib/article-html";

/**
 * Каталог блоков для вставки и «Превратить в» — только для экрана редактора.
 *
 * Документ здесь не меняется ни на поле: каждый блок собирается через
 * `BLOCK_META[type].blank()` или теми же полями, что в `BlockData`, и уезжает
 * через тот же `toContent`. Приложение читает ровно то, что читало.
 *
 * Абзаца в меню вставки нет: его не выбирают, его просто пишут. Пустая строка
 * в статье — уже абзац.
 */

type Hint = { description: string; keywords: string };

/**
 * Пояснение под названием и слова, по которым блок находится поиском.
 *
 * Слова — то, как блок называют люди, а не мы: «цена» находит «Расчёт
 * стоимости», «до и после» — «Было и стало». Искать только по названию значит
 * требовать, чтобы автор заранее знал наш словарь.
 */
const HINTS: Record<BlockType, Hint> = {
  paragraph: { description: "Обычный текст", keywords: "текст абзац" },
  header: { description: "Раздел или подраздел статьи", keywords: "заголовок раздел подраздел h2 h3" },
  list: { description: "Пункты с точками или номерами", keywords: "список пункты маркированный нумерованный" },
  checklist: { description: "Пункты с галочками", keywords: "чеклист чек-лист галочки задачи" },
  highlight: { description: "Отдельная мысль в рамке", keywords: "врезка рамка мысль выделить" },
  quote: { description: "Слова эксперта или клиента", keywords: "цитата слова отзыв" },
  table: { description: "Строки и столбцы", keywords: "таблица столбцы сравнение" },
  delimiter: { description: "Пауза между частями текста", keywords: "разделитель линия пауза" },
  image: { description: "Одно фото с подписью", keywords: "фото картинка изображение снимок" },
  gallery: { description: "Несколько фото, листаются", keywords: "галерея фото альбом несколько фото" },
  beforeAfter: { description: "Два фото со шторкой", keywords: "было стало до после фото сравнение" },
  steps: { description: "Инструкция по шагам, с фото у шага", keywords: "шаги инструкция порядок как сделать" },
  timeline: { description: "Этапы работ и сколько дней на каждый", keywords: "этапы сроки дни график план" },
  callout: { description: "Совет, норма или частая ошибка", keywords: "важное совет норма ошибка внимание" },
  estimate: {
    description: "Позиции с количеством и ценой, итог считается сам",
    keywords: "расчёт расчет стоимость цена смета деньги итог",
  },
  faq: { description: "Частые вопросы с ответами", keywords: "вопросы ответы faq чаво" },
  product: { description: "Карточка товара из каталога", keywords: "товар каталог купить" },
  productSet: { description: "Несколько товаров одной полкой", keywords: "подборка товары что использовано" },
  profileRef: {
    description: "Карточка с контактами",
    keywords: "специалист компания мастер подрядчик контакты",
  },
  projectRef: { description: "Работа из портфолио", keywords: "проект портфолио работа" },
  related: { description: "Ссылки на другие статьи", keywords: "читайте также статьи ссылки" },
};

export function blockHint(type: BlockType): Hint {
  return HINTS[type];
}

/** Что предлагает меню вставки: всё, кроме абзаца, в порядке групп шторки. */
export function insertGroups(): { group: BlockGroup; types: BlockType[] }[] {
  return BLOCK_GROUPS.map((group) => ({
    group,
    types: blocksOfGroup(group).filter((type) => type !== "paragraph"),
  }));
}

const norm = (value: string) => value.toLowerCase().replace(/ё/g, "е").trim();

/**
 * Поиск блока по началу любого слова названия или подсказки.
 *
 * По началу слова, а не по вхождению: «то» иначе нашло бы и «Товар», и
 * «стоимость», и «Фото», и меню перестало бы сужаться с первых букв.
 */
export function searchBlocks(query: string): BlockType[] {
  const q = norm(query);
  const all = insertGroups().flatMap((g) => g.types);
  if (!q) return all;
  const parts = q.split(/\s+/);
  const scored = all
    .map((type) => {
      const label = norm(BLOCK_META[type].label);
      const words = `${label} ${norm(HINTS[type].keywords)}`.split(/[\s-]+/);
      const hit = parts.every((part) => words.some((word) => word.startsWith(part)));
      if (!hit) return null;
      // Совпадение с началом названия выше совпадения по синониму.
      return { type, score: label.startsWith(q) ? 0 : 1 };
    })
    .filter((x): x is { type: BlockType; score: number } => x !== null);
  return scored.sort((a, b) => a.score - b.score).map((x) => x.type);
}

// ── «Превратить в» ──────────────────────────────────────────────────────────

/** Блоки, которые набирают текстом и которые можно превращать друг в друга. */
const TEXT_TYPES = new Set<BlockType>(["paragraph", "header", "list", "checklist", "quote", "highlight"]);

export function isTextBlock(block: ArticleBlock): boolean {
  return TEXT_TYPES.has(block.type);
}

export type TurnTarget = {
  key: string;
  label: string;
  icon: IconName;
  /** Блок уже такой — пункт отмечается, а не предлагается. */
  matches: (block: ArticleBlock) => boolean;
};

export const TURN_TARGETS: TurnTarget[] = [
  { key: "paragraph", label: "Абзац", icon: "subject", matches: (b) => b.type === "paragraph" },
  { key: "h2", label: "Раздел", icon: "title", matches: (b) => b.type === "header" && b.data.level === 2 },
  { key: "h3", label: "Подраздел", icon: "title", matches: (b) => b.type === "header" && b.data.level === 3 },
  { key: "ul", label: "Список", icon: BLOCK_META.list.icon, matches: (b) => b.type === "list" && b.data.style === "unordered" },
  { key: "ol", label: "Нумерация", icon: BLOCK_META.list.icon, matches: (b) => b.type === "list" && b.data.style === "ordered" },
  { key: "checklist", label: "Чек-лист", icon: BLOCK_META.checklist.icon, matches: (b) => b.type === "checklist" },
  { key: "quote", label: "Цитата", icon: BLOCK_META.quote.icon, matches: (b) => b.type === "quote" },
  { key: "highlight", label: "Врезка", icon: BLOCK_META.highlight.icon, matches: (b) => b.type === "highlight" },
];

/** Строки текста блока, размеченные (кроме врезки, у неё текст простой). */
function textsOf(block: ArticleBlock): string[] {
  switch (block.type) {
    case "paragraph":
    case "header":
      return [block.data.text];
    case "quote":
      return [block.data.text];
    case "list":
      return block.data.items;
    case "checklist":
      return block.data.items.map((item) => item.text);
    case "highlight":
      return block.data.text.split(/\n/).map((line) => escapeLines(line));
    default:
      return [];
  }
}

/**
 * Блок другого вида с тем же текстом. Возвращает список: список из трёх
 * пунктов, ставший абзацами, — это три абзаца, а не один слипшийся.
 *
 * Первый новый блок наследует `id`, чтобы выделение и каретка остались на месте.
 */
export function turnInto(block: ArticleBlock, key: string): ArticleBlock[] {
  const texts = textsOf(block).filter((text, i, all) => all.length === 1 || plainText(text) !== "");
  const lines = texts.length ? texts : [""];
  const joined = lines.join(" ");
  const id = block.id;
  switch (key) {
    case "paragraph":
      return lines.map((text, i) => ({ id: i === 0 ? id : blockId(), type: "paragraph", data: { text } }));
    case "h2":
    case "h3":
      return [{ id, type: "header", data: { text: plainText(joined) === "" ? "" : joined, level: key === "h3" ? 3 : 2 } }];
    case "ul":
    case "ol":
      return [{ id, type: "list", data: { style: key === "ol" ? "ordered" : "unordered", items: lines } }];
    case "checklist":
      return [{ id, type: "checklist", data: { items: lines.map((text) => ({ text, checked: false })) } }];
    case "quote":
      return [
        {
          id,
          type: "quote",
          data: { text: lines.join("<br>"), caption: block.type === "quote" ? block.data.caption : "" },
        },
      ];
    case "highlight":
      return [
        {
          id,
          type: "highlight",
          data: {
            title: block.type === "highlight" ? block.data.title : "",
            // Врезка хранит простой текст с переносами: `<br>` внутри строки —
            // тоже перенос, а `plainText` склеил бы его в пробел.
            text: lines
              .flatMap((line) => line.split(/<br\s*\/?>/i))
              .map((line) => plainText(line))
              .join("\n"),
          },
        },
      ];
    default:
      return [block];
  }
}

/** Копия блока под новым ключом. Данные копируются целиком, глубоко. */
export function duplicate(block: ArticleBlock): ArticleBlock {
  return { ...block, id: blockId(), data: structuredClone(block.data) } as ArticleBlock;
}

/** Пустой ли абзац — строка, в которую ещё ничего не написали. */
export function isEmptyParagraph(block: ArticleBlock | undefined): boolean {
  return block?.type === "paragraph" && plainText(block.data.text) === "";
}

/**
 * Пустые абзацы в конце не уезжают на сервер.
 *
 * Строка для набора стоит в конце статьи всегда — так в статью просто пишут,
 * а не выбирают «Абзац». Но в документе она была бы пустым блоком, которого
 * автор не ставил, и приложение рисовало бы под статьёй лишний отступ. Пустые
 * абзацы посреди текста не трогаются: их мог оставить прежний редактор, и
 * сохранение не должно менять вид старой статьи.
 */
export function storedBlocks(blocks: ArticleBlock[]): ArticleBlock[] {
  let end = blocks.length;
  while (end > 0 && isEmptyParagraph(blocks[end - 1])) end -= 1;
  return end === blocks.length ? blocks : blocks.slice(0, end);
}

export function blankParagraph(text = ""): ArticleBlock {
  return { id: blockId(), type: "paragraph", data: { text } };
}
