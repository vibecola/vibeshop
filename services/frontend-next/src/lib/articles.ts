/**
 * Статьи: документ, список и ручки api-server.
 *
 * Файл один на два экрана — статьи специалиста и статьи редакции в админке.
 * Чьи ручки звать и чей ключ поиска брать, здесь не решается: это приезжает
 * областью `ArticlesScope` (`lib/articles-scope.ts`), а различия между
 * половинами перечислены там.
 *
 * Формат документа — тот же, что писал редактор на Editor.js
 * (`services/frontend/static/js/article-editor.js`): `{ blocks: [{ type, data }] }`.
 * Он здесь не переизобретён и переизобретён быть не может: этим же документом
 * статья лежит в базе, из него считает время чтения и глубину дочитывания
 * api-server (`app/utils/article_text.py`), и по нему рисуется статья читателю.
 * Меняется только редактор, а не то, что он сохраняет.
 *
 * Типы блоков ниже — это ровно те двадцать, что понимает рендер статьи. Новый
 * блок добавляется в трёх местах разом: сюда, в `BLOCK_META` и в рендер
 * (`components/articles/ArticleBlocks.tsx`); без последнего он молча исчезнет
 * со страницы, без предпоследнего его нельзя будет добавить.
 *
 * Списка статей у api-server нет — как у товаров, проектов и роликов. Список
 * идёт в Typesense по временному ключу, в подпись которого у специалиста зашит
 * `specialist_id`: чужие статьи через него не видны в принципе. У админского
 * ключа такой подписи нет: админка видит все статьи площадки, а до статей
 * Благоустрой их сужает вкладка (`authorTabs` области).
 */

import type { IconName } from "@/components/icons";

import { ALL_AUTHORS, type ArticlesScope } from "./articles-scope";
import { apiFetch } from "./auth-client";
import { typesenseMultiSearch, type SearchParams, type SearchResult } from "./typesense";

/** Столько статей в порции списка — как в старом экране. */
export const PAGE_SIZE = 12;

/**
 * Слов в минуту при чтении. Число продублировано с `_WORDS_PER_MINUTE` в
 * `api-server/app/services/articles.py`: там оно считается на сохранении и
 * уезжает в базу, здесь — на каждый набранный символ, чтобы подпись под
 * заголовком не ждала сохранения. Разойдясь, они дали бы «4 мин» в редакторе и
 * «6 мин» в списке у одной и той же статьи.
 */
const WORDS_PER_MINUTE = 160;

// ── Документ ────────────────────────────────────────────────────────────────

/** Вид врезки. `mistake` устроен иначе остальных: не список, а две колонки. */
export type CalloutKind = "insight" | "important" | "norm" | "mistake";

/** Кого упоминает блок-ссылка на карточку платформы. */
export type RefKind = "specialist" | "company";

/** Снимок карточки товара. Хранится целиком, а не одним `id`: статья должна
 *  рисоваться без похода в каталог, даже если товар потом изменится. */
export type ProductSnapshot = {
  id: string;
  name: string;
  company_name: string;
  price: number | null;
  photo: string;
};

/** Снимок карточки проекта или соседней статьи — по той же причине. */
export type CardSnapshot = {
  id: string;
  cover: string;
  name: string;
  meta: string;
};

export type PersonRef = {
  kind: RefKind;
  /** `null` — человек, которого на площадке нет: имя показываем, ссылку нет. */
  id: string | null;
  name: string;
  note: string;
};

export type BlockData = {
  paragraph: { text: string };
  header: { text: string; level: 2 | 3 };
  list: { style: "ordered" | "unordered"; items: string[] };
  checklist: { items: { text: string; checked: boolean }[] };
  quote: { text: string; caption: string };
  highlight: { title: string; text: string };
  delimiter: Record<string, never>;
  table: { withHeadings: boolean; content: string[][] };
  image: {
    file: { url: string };
    caption: string;
    /** Кто снимал. Отдельно от подписи: это служебная сноска, не текст статьи. */
    credit: string;
    ad: boolean;
    /** Состав рекламной маркировки автор пишет сам: закон не задаёт формы. */
    adNote: string;
    ref: PersonRef | null;
  };
  gallery: { images: string[]; caption: string };
  beforeAfter: { before: string; after: string; caption: string };
  callout: {
    kind: CalloutKind;
    title: string;
    items: string[];
    wrong: string;
    right: string;
  };
  steps: { title: string; items: { text: string; note: string; image: string }[] };
  timeline: {
    title: string;
    /** `days` — строка, а не число: автор пишет «3», «5-7» и «до 10». */
    rows: { name: string; note: string; days: string }[];
    note: string;
  };
  estimate: {
    title: string;
    rows: { name: string; qty: string; price: string }[];
    note: string;
  };
  faq: { title: string; items: { q: string; a: string }[] };
  product: ProductSnapshot;
  productSet: { title: string; items: ProductSnapshot[] };
  projectRef: CardSnapshot;
  profileRef: {
    kind: RefKind;
    id: string | null;
    name: string;
    note: string;
    photo: string;
    /** Адрес, телефоны и сайт: несколько строк, переносы значимы. */
    contacts: string;
    credit: string;
    ad: boolean;
    adNote: string;
    /**
     * Своё фото и своя подпись вместо профильных. Без флага сервер при каждом
     * чтении подставляет аватар и специализации из профиля по `id`; с флагом —
     * оставляет то, что написал автор статьи (портрет со съёмки, «главный
     * архитектор бюро» из журнала).
     */
    photoCustom?: boolean;
    noteCustom?: boolean;
  };
  related: { title: string; items: CardSnapshot[] };
};

export type BlockType = keyof BlockData;

/**
 * Блок документа. Размеченное объединение, а не `{ type: string; data: unknown }`:
 * так `switch (block.type)` сужает тип данных сам, и рендер не может прочитать
 * у сметы поле галереи.
 *
 * `id` наш, локальный, и в документ не уезжает: он нужен React как ключ и
 * редактору как адрес выделенного блока. Editor.js писал сюда свои id, но
 * опираться на них нельзя — у статей, созданных до него, их нет вовсе.
 */
export type ArticleBlock = {
  [K in BlockType]: { id: string; type: K; data: BlockData[K] };
}[BlockType];

// ── Разбор того, что пришло с сервера ───────────────────────────────────────

const str = (v: unknown): string => (typeof v === "string" ? v : "");
const bool = (v: unknown): boolean => v === true;
const list = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const obj = (v: unknown): Record<string, unknown> =>
  v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {};

/** Цена товара приходит числом, но у старых снимков попадается строка. */
const numOrNull = (v: unknown): number | null => {
  if (typeof v === "number" && Number.isFinite(v)) return v;
  if (typeof v === "string" && v.trim() !== "") {
    const parsed = Number(v.replace(",", "."));
    if (Number.isFinite(parsed)) return parsed;
  }
  return null;
};

let idCounter = 0;
/** Ключ блока на время жизни вкладки. Не `crypto.randomUUID`: он требует
 *  защищённого контекста, а редактор открывают и по http на 127.0.0.1. */
export function blockId(): string {
  idCounter += 1;
  return `b${idCounter}`;
}

const refKind = (v: unknown): RefKind => (v === "company" ? "company" : "specialist");

const refId = (v: unknown): string | null => {
  if (typeof v === "number") return String(v);
  const s = str(v).trim();
  return s === "" ? null : s;
};

function personRef(v: unknown): PersonRef | null {
  const d = obj(v);
  const id = refId(d.id);
  const name = str(d.name).trim();
  // Привязка без имени и без id — пустая: старый редактор оставлял такой
  // объект после того, как человека сняли с фото.
  if (!id && !name) return null;
  return { kind: refKind(d.kind), id, name, note: str(d.note) };
}

function productSnapshot(v: unknown): ProductSnapshot {
  const d = obj(v);
  return {
    id: refId(d.id) ?? "",
    name: str(d.name),
    company_name: str(d.company_name),
    price: numOrNull(d.price),
    photo: str(d.photo),
  };
}

function cardSnapshot(v: unknown): CardSnapshot {
  const d = obj(v);
  return {
    id: refId(d.id) ?? "",
    cover: str(d.cover),
    name: str(d.name),
    meta: str(d.meta),
  };
}

/**
 * Один блок из сырого JSON. Всё, чего нет, добирается значениями по умолчанию:
 * документы в базе писали три разные версии редактора, и половина полей в
 * старых статьях просто отсутствует. Неизвестный тип возвращает `null` и блок
 * выбрасывается — ровно как его выбрасывал рендер, рисуя пустую строку.
 */
export function parseBlock(raw: unknown): ArticleBlock | null {
  const b = obj(raw);
  const type = str(b.type) as BlockType;
  const d = obj(b.data);
  const id = blockId();

  switch (type) {
    case "paragraph":
      return { id, type, data: { text: str(d.text) } };
    case "header":
      return { id, type, data: { text: str(d.text), level: d.level === 3 ? 3 : 2 } };
    case "list":
      return {
        id,
        type,
        data: {
          style: d.style === "ordered" ? "ordered" : "unordered",
          items: list(d.items).map(str),
        },
      };
    case "checklist":
      return {
        id,
        type,
        data: {
          items: list(d.items).map((i) => ({
            text: str(obj(i).text),
            checked: bool(obj(i).checked),
          })),
        },
      };
    case "quote":
      return { id, type, data: { text: str(d.text), caption: str(d.caption) } };
    case "highlight":
      return { id, type, data: { title: str(d.title), text: str(d.text) } };
    case "delimiter":
      return { id, type, data: {} };
    case "table":
      return {
        id,
        type,
        data: {
          withHeadings: bool(d.withHeadings),
          content: list(d.content).map((row) => list(row).map(str)),
        },
      };
    case "image":
      return {
        id,
        type,
        data: {
          file: { url: str(obj(d.file).url) },
          caption: str(d.caption),
          credit: str(d.credit),
          ad: bool(d.ad),
          adNote: str(d.adNote),
          ref: personRef(d.ref),
        },
      };
    case "gallery":
      return {
        id,
        type,
        data: { images: list(d.images).map(str).filter(Boolean), caption: str(d.caption) },
      };
    case "beforeAfter":
      return {
        id,
        type,
        data: { before: str(d.before), after: str(d.after), caption: str(d.caption) },
      };
    case "callout":
      return {
        id,
        type,
        data: {
          kind: (["insight", "important", "norm", "mistake"] as const).includes(
            d.kind as CalloutKind,
          )
            ? (d.kind as CalloutKind)
            : "insight",
          title: str(d.title),
          items: list(d.items).map(str),
          wrong: str(d.wrong),
          right: str(d.right),
        },
      };
    case "steps":
      return {
        id,
        type,
        data: {
          title: str(d.title),
          items: list(d.items).map((i) => ({
            text: str(obj(i).text),
            note: str(obj(i).note),
            image: str(obj(i).image),
          })),
        },
      };
    case "timeline":
      return {
        id,
        type,
        data: {
          title: str(d.title),
          rows: list(d.rows).map((r) => ({
            name: str(obj(r).name),
            note: str(obj(r).note),
            days: String(obj(r).days ?? ""),
          })),
          note: str(d.note),
        },
      };
    case "estimate":
      return {
        id,
        type,
        data: {
          title: str(d.title),
          rows: list(d.rows).map((r) => ({
            name: str(obj(r).name),
            qty: String(obj(r).qty ?? ""),
            price: String(obj(r).price ?? ""),
          })),
          note: str(d.note),
        },
      };
    case "faq":
      return {
        id,
        type,
        data: {
          title: str(d.title),
          items: list(d.items).map((i) => ({ q: str(obj(i).q), a: str(obj(i).a) })),
        },
      };
    case "product":
      return { id, type, data: productSnapshot(d) };
    case "productSet":
      return {
        id,
        type,
        data: { title: str(d.title), items: list(d.items).map(productSnapshot) },
      };
    case "projectRef":
      return { id, type, data: cardSnapshot(d) };
    case "profileRef":
      return {
        id,
        type,
        data: {
          kind: refKind(d.kind),
          id: refId(d.id),
          name: str(d.name),
          note: str(d.note),
          photo: str(d.photo),
          contacts: str(d.contacts),
          credit: str(d.credit),
          ad: bool(d.ad),
          adNote: str(d.adNote),
          // Флаги переживают открытие и сохранение статьи: без них сервер
          // перебил бы портрет и подпись профильными.
          ...(bool(d.photoCustom) ? { photoCustom: true } : {}),
          ...(bool(d.noteCustom) ? { noteCustom: true } : {}),
        },
      };
    case "related":
      return {
        id,
        type,
        data: { title: str(d.title), items: list(d.items).map(cardSnapshot) },
      };
    default:
      return null;
  }
}

export function parseBlocks(content: unknown): ArticleBlock[] {
  const blocks = list(obj(content).blocks);
  return blocks.map(parseBlock).filter((b): b is ArticleBlock => b !== null);
}

/** Обратно в документ: локальный `id` наружу не уезжает. */
export function toContent(blocks: ArticleBlock[]): { blocks: unknown[] } {
  return { blocks: blocks.map(({ type, data }) => ({ type, data })) };
}

/** Состояние редактора, из которого собирается то, что уезжает на сервер. */
export type ArticleState = {
  title: string;
  excerpt: string;
  coverImageId: number | null;
  author: string;
  blocks: ArticleBlock[];
};

/**
 * Отпечаток статьи: всё, что хранится на сервере, одной строкой.
 *
 * По нему редактор решает, есть ли несохранённая правка: сравнением с
 * отпечатком последнего сохранения, а не флагом «что-то нажимали». Флаг врал
 * ровно там, где это заметнее всего — на выходе со страницы. `RichText`
 * сообщает о правке и на `blur`, то есть заход в абзац и уход из него уже
 * поднимали флаг; правка, отменённая обратно, его не опускала; упёршийся в
 * край `moveBlock` поднимал его, не переставив ничего. Браузер после любого из
 * этого спрашивал, сохранять ли изменения, которых нет.
 *
 * Сравниваются значения, а не порядок ключей: формы в шторках пересобирают
 * `data` блока, и совпавшее по значению, но иначе разложенное содержимое
 * считалось бы правкой (`stableJson`).
 */
export function articleFingerprint(state: ArticleState): string {
  return stableJson({
    title: state.title,
    excerpt: state.excerpt,
    cover: state.coverImageId,
    author: state.author.trim(),
    content: toContent(state.blocks),
  });
}

/**
 * JSON с порядком ключей по алфавиту, а не по порядку присваивания.
 *
 * `JSON.stringify` сохраняет порядок ключей, то есть `{ id, name }` и
 * `{ name, id }` дают разные строки при одном и том же содержимом. Блоки
 * статьи собираются в двух десятках форм, и полагаться на то, что все они
 * перечисляют поля одинаково, нельзя.
 */
function stableJson(value: unknown): string {
  return JSON.stringify(value, (_key, inner) => {
    if (!inner || typeof inner !== "object" || Array.isArray(inner)) return inner;
    return Object.fromEntries(
      Object.entries(inner as Record<string, unknown>).sort(([a], [b]) =>
        a < b ? -1 : a > b ? 1 : 0,
      ),
    );
  });
}

// ── Свойства типов блоков ───────────────────────────────────────────────────

/**
 * Как блок правится на телефоне. Три способа, и это не оформление, а разные
 * взаимодействия:
 *
 * - `inline` — прямо в тексте статьи, как её увидит читатель;
 * - `sheet` — формой в шторке: у сметы, этапов и таблицы полей больше, чем
 *   строк, и вписывать их «по месту» на экране в 390px некуда;
 * - `picker` — поиском по площадке: содержимое блока не набирают, а выбирают.
 */
export type BlockEdit = "inline" | "sheet" | "picker";

export type BlockGroup = "Текст" | "Медиа" | "Экспертное" | "Ссылки";

export type BlockMeta = {
  label: string;
  icon: IconName;
  group: BlockGroup;
  edit: BlockEdit;
  /** Пустой блок этого типа. */
  blank: () => ArticleBlock;
};

const meta = <K extends BlockType>(
  about: { label: string; icon: IconName; group: BlockGroup; edit: BlockEdit },
  type: K,
  data: () => BlockData[K],
): BlockMeta => ({
  ...about,
  blank: () => ({ id: blockId(), type, data: data() }) as ArticleBlock,
});

/**
 * Порядок здесь — порядок в шторке «Добавить блок», а группы повторяют
 * тулбокс старого редактора: набор блоков не менялся, менялся способ до них
 * добраться.
 *
 * Значки рисует инлайновый SVG (`components/icons/Icon`), поэтому `icon` здесь
 * типизирован `IconName`: имени, которого нет в карте контуров, компилятор не
 * пропустит. Новый блок — новое имя, значит `npm run icons:generate` после
 * правки, иначе не соберётся `npm run typecheck`.
 */
export const BLOCK_META: Record<BlockType, BlockMeta> = {
  paragraph: meta(
    { label: "Абзац", icon: "subject", group: "Текст", edit: "inline" },
    "paragraph",
    () => ({ text: "" }),
  ),
  header: meta(
    { label: "Заголовок", icon: "title", group: "Текст", edit: "inline" },
    "header",
    () => ({
      text: "",
      level: 2,
    }),
  ),
  list: meta(
    { label: "Список", icon: "list", group: "Текст", edit: "inline" },
    "list",
    () => ({
      style: "unordered",
      items: [""],
    }),
  ),
  checklist: meta(
    { label: "Чек-лист", icon: "checklist", group: "Текст", edit: "inline" },
    "checklist",
    () => ({
      items: [{ text: "", checked: false }],
    }),
  ),
  highlight: meta(
    { label: "Врезка", icon: "segment", group: "Текст", edit: "inline" },
    "highlight",
    () => ({
      title: "",
      text: "",
    }),
  ),
  quote: meta(
    { label: "Цитата", icon: "chat", group: "Текст", edit: "inline" },
    "quote",
    () => ({
      text: "",
      caption: "",
    }),
  ),
  table: meta(
    { label: "Таблица", icon: "table_rows", group: "Текст", edit: "sheet" },
    "table",
    () => ({
      withHeadings: true,
      content: [
        ["", ""],
        ["", ""],
      ],
    }),
  ),
  delimiter: meta(
    { label: "Разделитель", icon: "remove", group: "Текст", edit: "inline" },
    "delimiter",
    () => ({}),
  ),

  image: meta(
    { label: "Фото", icon: "image", group: "Медиа", edit: "sheet" },
    "image",
    () => ({
      file: { url: "" },
      caption: "",
      credit: "",
      ad: false,
      adNote: "",
      ref: null,
    }),
  ),
  gallery: meta(
    { label: "Галерея", icon: "photo_library", group: "Медиа", edit: "sheet" },
    "gallery",
    () => ({
      images: [],
      caption: "",
    }),
  ),
  beforeAfter: meta(
    { label: "Было и стало", icon: "swap_horiz", group: "Медиа", edit: "sheet" },
    "beforeAfter",
    () => ({
      before: "",
      after: "",
      caption: "",
    }),
  ),

  steps: meta(
    { label: "Шаги", icon: "list_alt", group: "Экспертное", edit: "sheet" },
    "steps",
    () => ({
      title: "Пошаговая инструкция",
      items: [{ text: "", note: "", image: "" }],
    }),
  ),
  timeline: meta(
    { label: "Этапы и сроки", icon: "schedule", group: "Экспертное", edit: "sheet" },
    "timeline",
    () => ({
      title: "Этапы и сроки",
      rows: [{ name: "", note: "", days: "" }],
      note: "",
    }),
  ),
  callout: meta(
    { label: "Важное", icon: "lightbulb", group: "Экспертное", edit: "sheet" },
    "callout",
    () => ({
      kind: "insight",
      title: "",
      items: [""],
      wrong: "",
      right: "",
    }),
  ),
  estimate: meta(
    { label: "Расчёт стоимости", icon: "request_quote", group: "Экспертное", edit: "sheet" },
    "estimate",
    () => ({
      title: "Расчёт стоимости",
      rows: [{ name: "", qty: "", price: "" }],
      note: "",
    }),
  ),
  faq: meta(
    { label: "Вопросы и ответы", icon: "help", group: "Экспертное", edit: "sheet" },
    "faq",
    () => ({
      title: "Частые вопросы",
      items: [{ q: "", a: "" }],
    }),
  ),

  product: meta(
    { label: "Товар", icon: "sell", group: "Ссылки", edit: "picker" },
    "product",
    () => ({
      id: "",
      name: "",
      company_name: "",
      price: null,
      photo: "",
    }),
  ),
  productSet: meta(
    { label: "Подборка товаров", icon: "grid_view", group: "Ссылки", edit: "picker" },
    "productSet",
    () => ({
      title: "Что использовано",
      items: [],
    }),
  ),
  // Форма, а не чистый выбор: кроме самой карточки автор пишет роль,
  // контакты и рекламную маркировку — поиск здесь только одно из полей.
  profileRef: meta(
    { label: "Специалист или компания", icon: "badge", group: "Ссылки", edit: "sheet" },
    "profileRef",
    () => ({
      kind: "specialist",
      id: null,
      name: "",
      note: "",
      photo: "",
      contacts: "",
      credit: "",
      ad: false,
      adNote: "",
    }),
  ),
  projectRef: meta(
    { label: "Проект из портфолио", icon: "home_work", group: "Ссылки", edit: "picker" },
    "projectRef",
    () => ({
      id: "",
      cover: "",
      name: "",
      meta: "",
    }),
  ),
  related: meta(
    { label: "Читайте также", icon: "article", group: "Ссылки", edit: "picker" },
    "related",
    () => ({
      title: "Читайте также",
      items: [],
    }),
  ),
};

/** Группы в том порядке, в каком они стоят в шторке. */
export const BLOCK_GROUPS: BlockGroup[] = ["Текст", "Медиа", "Экспертное", "Ссылки"];

export function blocksOfGroup(group: BlockGroup): BlockType[] {
  return (Object.keys(BLOCK_META) as BlockType[]).filter(
    (type) => BLOCK_META[type].group === group,
  );
}

// ── Текст статьи ────────────────────────────────────────────────────────────

/**
 * Весь текст блока одной строкой — порт `block_text` из
 * `api-server/app/utils/article_text.py`. Список полей продублирован оттуда
 * намеренно и обязан совпадать: там по нему считается время чтения, уезжающее
 * в базу, здесь — то же число под заголовком в редакторе.
 */
function blockText(block: ArticleBlock): string {
  const d = block.data as Record<string, unknown>;
  const parts: string[] = [];

  for (const key of ["text", "caption", "title", "note", "wrong", "right"]) {
    if (typeof d[key] === "string") parts.push(d[key] as string);
  }
  for (const key of ["items", "rows"]) {
    for (const entry of list(d[key])) {
      if (typeof entry === "string") parts.push(entry);
      else if (entry && typeof entry === "object") {
        for (const field of ["text", "q", "a", "name", "note"]) {
          const value = (entry as Record<string, unknown>)[field];
          if (typeof value === "string") parts.push(value);
        }
      }
    }
  }
  for (const row of list(d.content)) {
    for (const cell of list(row)) if (typeof cell === "string") parts.push(cell);
  }

  return parts.join(" ").replace(/<[^>]*>/g, " ");
}

/** Минуты чтения. Ноль означает «текста нет вовсе» — так же считает сервер. */
export function readingMinutes(title: string, blocks: ArticleBlock[]): number {
  const words = `${title} ${blocks.map(blockText).join(" ")}`
    .split(/\s+/)
    .filter(Boolean).length;
  if (!words) return 0;
  return Math.max(1, Math.round(words / WORDS_PER_MINUTE));
}

/**
 * Есть ли в статье содержание с точки зрения сервера
 * (`_check_publishable` в `app/services/articles.py`): любой блок, кроме
 * пустого абзаца, считается содержанием.
 *
 * Правило продублировано, чтобы список готовности в шторке публикации отвечал
 * до запроса, а не показывал галочку там, где сервер ответит отказом.
 */
export function hasContent(blocks: ArticleBlock[]): boolean {
  return blocks.some(
    (b) => b.type !== "paragraph" || b.data.text.replace(/<[^>]*>/g, "").trim() !== "",
  );
}

// ── Ручки api-server ────────────────────────────────────────────────────────

/** Статья целиком — ответ `{apiBase}/{id}`. */
export type ArticleDetail = {
  id: number;
  title: string;
  excerpt: string;
  content: unknown;
  cover_image_id: number | null;
  cover_url: string | null;
  is_published: boolean;
  published_at: string | null;
  views_count: number;
  reading_minutes: number;
  share_url: string | null;
  created_at: string;
  updated_at: string;
  /**
   * Имя автора у статьи редакции. У статьи специалиста его нет: автор берётся
   * из профиля, и сервер отдаёт здесь `null`.
   */
  author_name?: string | null;
  created_by_admin?: boolean;
};

export type ArticlePatch = {
  title?: string;
  excerpt?: string;
  content?: { blocks: unknown[] };
  cover_image_id?: number | null;
  is_published?: boolean;
  /**
   * Имя автора статьи редакции. Уезжает только там, где область завела поле
   * автора: у кабинетной ручки такого поля нет вовсе.
   *
   * `specialist_id` здесь нет намеренно, и в оригинале его тоже не было:
   * админ его не передаёт, потому что на PATCH переданный `null` отвязал бы от
   * автора чужую статью, открытую по прямой ссылке. Владельца меняет
   * `transferArticle`, а не правка поля.
   */
  author_name?: string;
};

const NO_CONNECTION = "Нет связи с сервером. Проверьте соединение.";

/**
 * Сообщение сервера, а не «что-то пошло не так»: за 400 у статьи стоит
 * осмысленный текст («заполните: обложку»), и заменять его своим значит
 * скрыть от автора единственную подсказку, которая у него была.
 */
async function errorText(res: Response, fallback: string): Promise<string> {
  try {
    const data = (await res.json()) as { detail?: unknown };
    if (typeof data.detail === "string" && data.detail.trim()) return data.detail;
  } catch {
    /* тело не JSON — остаётся запасной текст */
  }
  return fallback;
}

export async function fetchArticle(
  scope: ArticlesScope,
  id: number,
): Promise<ArticleDetail> {
  const res = await apiFetch(`${scope.apiBase}/${id}`);
  if (!res) throw new Error(NO_CONNECTION);
  if (res.status === 404) throw new Error("Статья не найдена");
  if (!res.ok) throw new Error(await errorText(res, "Не удалось загрузить статью"));
  return (await res.json()) as ArticleDetail;
}

/**
 * Пустой черновик на сервере.
 *
 * Создаётся ДО первой загрузки фотографии, а не при сохранении: снимки уходят
 * в S3 ручкой `/{id}/images` и регистрируются за статьёй, то есть без `id`
 * загружать некуда. Так же вёл себя и старый редактор (`ensureArticle`).
 *
 * `seed` — то, без чего ручка не примет создание вовсе. У кабинета это пусто,
 * у редакции сюда уезжает имя автора: `ArticleAdminCreate` требует его
 * непустым, и пустое тело вернуло бы 422 ещё до всякой валидации статьи.
 */
export async function createArticle(
  scope: ArticlesScope,
  seed: ArticlePatch = {},
): Promise<ArticleDetail> {
  const res = await apiFetch(scope.apiBase, { method: "POST", body: seed });
  if (!res) throw new Error(NO_CONNECTION);
  if (!res.ok) throw new Error(await errorText(res, "Не удалось создать черновик"));
  return (await res.json()) as ArticleDetail;
}

export async function saveArticle(
  scope: ArticlesScope,
  id: number,
  patch: ArticlePatch,
): Promise<ArticleDetail> {
  const res = await apiFetch(`${scope.apiBase}/${id}`, { method: "PATCH", body: patch });
  if (!res) throw new Error(NO_CONNECTION);
  if (!res.ok) throw new Error(await errorText(res, "Не удалось сохранить статью"));
  return (await res.json()) as ArticleDetail;
}

export async function deleteArticle(scope: ArticlesScope, id: number): Promise<void> {
  const res = await apiFetch(`${scope.apiBase}/${id}`, { method: "DELETE" });
  if (!res) throw new Error(NO_CONNECTION);
  if (!res.ok) throw new Error(await errorText(res, "Не удалось удалить статью"));
}

/**
 * Передать статью специалисту — целиком, вместе с владением.
 *
 * Ручка есть только у админского адреса, и зовут её только там, где область
 * это разрешила (`canTransfer`). Статья перестаёт быть админской: она уходит
 * из списка редакции в кабинет специалиста, который дальше правит её сам.
 * Отдельный метод, а не `specialist_id` в PATCH: тот лишь проставил бы
 * привязку, оставив статью админской (`transfer_admin_article` в
 * `api-server/app/services/articles.py`).
 */
export async function transferArticle(
  scope: ArticlesScope,
  id: number,
  specialistId: number,
): Promise<void> {
  const res = await apiFetch(`${scope.apiBase}/${id}/transfer`, {
    method: "POST",
    body: { specialist_id: specialistId },
  });
  if (!res) throw new Error(NO_CONNECTION);
  if (!res.ok) throw new Error(await errorText(res, "Не удалось передать статью"));
}

/** Ограничение сервера на размер снимка — проверяем до отправки. */
export const MAX_IMAGE_BYTES = 10 * 1024 * 1024;
export const IMAGE_TYPES = "image/jpeg,image/png,image/webp";

export type UploadedImage = { id: number; image_url: string; thumbnail_url: string | null };

export async function uploadArticleImage(
  scope: ArticlesScope,
  articleId: number,
  file: File,
): Promise<UploadedImage> {
  if (file.size > MAX_IMAGE_BYTES) throw new Error("Файл больше 10 МБ");
  const form = new FormData();
  form.append("file", file);
  const res = await apiFetch(`${scope.apiBase}/${articleId}/images`, {
    method: "POST",
    formData: form,
  });
  if (!res) throw new Error(NO_CONNECTION);
  if (!res.ok) throw new Error(await errorText(res, "Не удалось загрузить фото"));
  return (await res.json()) as UploadedImage;
}

// ── Список ──────────────────────────────────────────────────────────────────

/** Статья в выдаче Typesense — только те поля, что рисует строка списка. */
export type ArticleDoc = {
  id: number | string;
  title?: string;
  excerpt?: string;
  cover_url?: string;
  is_published?: boolean;
  views_count?: number;
  reading_minutes?: number;
  created_at?: number;
  /**
   * Подпись автора в индексе. Одно поле на оба случая: у статьи специалиста
   * туда попадает его имя, у статьи редакции — `author_name`
   * (`article_to_doc` в `api-server/app/typesense/indexer.py`). В списке оно
   * нужно только там, где авторы разные.
   */
  specialist_name?: string;
  /** Статья Благоустрой: только её можно передать эксперту. */
  created_by_admin?: boolean;
};

export type StatusFilter = "all" | "published" | "draft";

export type ArticlesQuery = {
  page: number;
  search: string;
  status: StatusFilter;
  /** Ключ вкладки из `ArticlesScope.authorTabs`. */
  author: string;
};

export const EMPTY_QUERY: ArticlesQuery = {
  page: 1,
  search: "",
  status: "all",
  author: ALL_AUTHORS,
};

export function hasActiveFilters(query: ArticlesQuery): boolean {
  return query.status !== "all" || query.search !== "" || query.author !== ALL_AUTHORS;
}

export type ArticlesPage = {
  articles: ArticleDoc[];
  found: number;
  totalPages: number;
  /** Сводка по всем статьям, без фильтров: она стоит над фильтрами. */
  stats: { published: number; drafts: number; views: number };
};

/**
 * Список и сводка одним походом.
 *
 * Сводка считается ОТДЕЛЬНЫМ поиском без фильтра и без запроса: посчитай её
 * фасетами того же запроса — и на вкладке «Опубликованные» число черновиков
 * стало бы нулём. Два поиска уезжают пакетом, поэтому это по-прежнему один
 * запрос по сети.
 */
export async function searchArticles(
  scope: ArticlesScope,
  query: ArticlesQuery,
): Promise<ArticlesPage> {
  const statusFilter =
    query.status === "published"
      ? "is_published:true"
      : query.status === "draft"
        ? "is_published:false"
        : null;

  // Постоянный фильтр области, вкладка автора и вкладка состояния
  // складываются, а не заменяют друг друга: сузив статьи Благоустрой до
  // черновиков, `created_by_admin:true` терять нельзя — иначе во вкладке
  // окажутся чужие черновики.
  const authorFilter =
    scope.authorTabs.find((tab) => tab.key === query.author)?.filter ?? null;
  const scopeFilters = [scope.listFilter, authorFilter].filter(Boolean);
  const filters = [...scopeFilters, statusFilter].filter(Boolean);

  const listSearch: SearchParams = {
    collection: "articles",
    q: query.search || "*",
    query_by: scope.listQueryBy,
    query_by_weights: scope.listQueryByWeights,
    sort_by: "created_at:desc",
    per_page: PAGE_SIZE,
    page: query.page,
    filter_by: filters.length ? filters.join(" && ") : undefined,
  };

  const statsSearch: SearchParams = {
    collection: "articles",
    q: "*",
    query_by: "title",
    per_page: 1,
    facet_by: "is_published,views_count",
    // Без вкладки состояния, но с вкладкой автора: сводка описывает то, что
    // выбрано над списком, а не всю площадку.
    filter_by: scopeFilters.length ? scopeFilters.join(" && ") : undefined,
  };

  const [listResult, statsResult] = await typesenseMultiSearch<ArticleDoc>(
    [listSearch, statsSearch],
    scope.searchKey,
  );

  if (listResult?.error) throw new Error(listResult.error);

  const found = listResult?.found ?? 0;
  return {
    articles: (listResult?.hits ?? []).map((hit) => hit.document),
    found,
    totalPages: Math.max(1, Math.ceil(found / PAGE_SIZE)),
    stats: readStats(statsResult),
  };
}

function readStats(result: SearchResult<ArticleDoc> | undefined): ArticlesPage["stats"] {
  const facets = result?.facet_counts ?? [];
  const published = facets.find((f) => f.field_name === "is_published");
  const counts = published?.counts ?? [];
  const byValue = (value: string) =>
    counts.find((c) => c.value === value)?.count ?? 0;
  return {
    published: byValue("true"),
    drafts: byValue("false"),
    // `stats.sum` фасета — сумма просмотров по всем статьям автора. Отдельного
    // счётчика для неё нет, и второй поход за ним был бы походом за тем же.
    views: facets.find((f) => f.field_name === "views_count")?.stats?.sum ?? 0,
  };
}

// ── Форматирование ──────────────────────────────────────────────────────────

const MONTHS = [
  "января",
  "февраля",
  "марта",
  "апреля",
  "мая",
  "июня",
  "июля",
  "августа",
  "сентября",
  "октября",
  "ноября",
  "декабря",
];

/** «12 авг» — как в списке старого экрана. Год добавляется, если он не этот. */
export function shortDate(seconds: number | undefined): string {
  if (!seconds) return "";
  const date = new Date(seconds * 1000);
  const month = MONTHS[date.getMonth()]?.slice(0, 3) ?? "";
  const year = date.getFullYear();
  const suffix = year === new Date().getFullYear() ? "" : ` ${year}`;
  return `${date.getDate()} ${month}${suffix}`;
}

/** «12 августа 2026» — в шапке шторки, где места больше. */
export function longDate(value: string | null | undefined): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return `${date.getDate()} ${MONTHS[date.getMonth()]} ${date.getFullYear()}`;
}

export function plural(n: number, one: string, few: string, many: string): string {
  const mod100 = n % 100;
  const mod10 = n % 10;
  if (mod100 > 10 && mod100 < 20) return many;
  if (mod10 === 1) return one;
  if (mod10 >= 2 && mod10 <= 4) return few;
  return many;
}

export function viewsLabel(views: number): string {
  return `${views.toLocaleString("ru-RU")} ${plural(views, "просмотр", "просмотра", "просмотров")}`;
}

/**
 * Рубли, а не копейки.
 *
 * `lib/format.ts` считает деньги в копейках — так их отдаёт аналитика. Цены в
 * статье набирает автор руками, и там это рубли; общая функция округлила бы
 * тысячу рублей до десяти.
 */
export function rub(value: number | null | undefined): string {
  return `${Number(value ?? 0).toLocaleString("ru-RU", { maximumFractionDigits: 0 })} ₽`;
}

/** «1 450», «3,5» и «до 10» из поля, куда автор пишет что угодно. */
export function toNumber(value: string | number | null | undefined): number {
  const parsed = parseFloat(
    String(value ?? "")
      .replace(/[^\d.,]/g, "")
      .replace(/\s/g, "")
      .replace(",", "."),
  );
  return Number.isNaN(parsed) ? 0 : parsed;
}

export function daysLabel(days: number): string {
  const value = Math.round(days) || 0;
  return value ? `${value} ${plural(value, "день", "дня", "дней")}` : "—";
}

/** Итог сметы: цена умножается на количество, пустое количество — это единица. */
export function estimateTotal(rows: BlockData["estimate"]["rows"]): number {
  return rows.reduce((sum, row) => sum + toNumber(row.price) * (toNumber(row.qty) || 1), 0);
}

export function timelineTotal(rows: BlockData["timeline"]["rows"]): number {
  return rows.reduce((sum, row) => sum + toNumber(row.days), 0);
}
