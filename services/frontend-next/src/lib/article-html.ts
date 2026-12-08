/**
 * Разметка внутри строки статьи: что из неё можно показывать.
 *
 * Текст абзацев, заголовков, пунктов списка и ячеек таблицы автор набирает в
 * поле с форматированием, и хранится он размеченным: `<b>`, `<i>`, ссылка,
 * выделение маркером. Показать такую строку можно только через
 * `dangerouslySetInnerHTML` — экранировав, читатель увидел бы теги словами.
 *
 * Отсюда правило: строка проходит через белый список тегов, а не вставляется
 * как есть. Старый рендер (`services/frontend/static/js/article-render.js`)
 * вставлял её сырой, и это работало ровно до первой статьи с чем-нибудь
 * посторонним внутри: документ лежит в базе годами, а редакторов, писавших в
 * него, уже три. Здесь же лежит и ответ на «а вдруг предпросмотр разойдётся с
 * публикацией»: список разрешает всё, что умеет ставить редактор, и вырезает
 * только то, чего он поставить не может.
 *
 * Содержимое вырезанного тега остаётся текстом, а не пропадает: `<script>`
 * превращается в видимую строку, и автор замечает, что вставил не то.
 */

/** Всё, что умеет ставить панель форматирования, и ничего сверх того. */
const ALLOWED_TAGS = new Set(["b", "strong", "i", "em", "u", "s", "mark", "code", "br", "a"]);

/**
 * Куда разрешено вести ссылке. `javascript:` и `data:` сюда не попадают, а
 * относительный адрес нужен: блоки-ссылки ведут внутрь площадки (`/product/12`,
 * `/e/34`).
 */
const SAFE_HREF = /^(https?:\/\/|\/|mailto:|tel:)/i;

const TAG = /<\/?([a-zA-Z][a-zA-Z0-9]*)((?:[^>"']|"[^"]*"|'[^']*')*)>/g;
const HREF = /href\s*=\s*("([^"]*)"|'([^']*)'|([^\s>]+))/i;

function escapeAttr(value: string): string {
  return value.replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;");
}

/**
 * Блочные теги описания товара.
 *
 * Описание приходит из фида поставщика готовым HTML (`<p><strong>…</p>`), и
 * показать его текстом значит показать теги словами. Список шире строчного на
 * абзацы, списки и подзаголовки, но правило то же: чего нет в списке, того нет
 * на странице, а текст вырезанного тега остаётся. Атрибуты не переносятся ни у
 * одного тега, кроме адреса ссылки.
 */
const BLOCK_TAGS = new Set([...ALLOWED_TAGS, "p", "ul", "ol", "li", "h3", "h4"]);

/** Строка автора, пригодная для вставки в разметку. */
export function inlineHtml(raw: string | null | undefined): string {
  return sanitize(raw, ALLOWED_TAGS);
}

/**
 * Описание товара, пригодное для вставки в разметку.
 *
 * Описание без единого тега — обычный текст с переносами строк: так его пишут
 * компании руками, и переносы в нём значимы.
 */
export function blockHtml(raw: string | null | undefined): string {
  const value = String(raw ?? "");
  if (!/<[a-zA-Z]/.test(value)) return escapeLines(value);
  return sanitize(value, BLOCK_TAGS);
}

function sanitize(raw: string | null | undefined, allowed: ReadonlySet<string>): string {
  return String(raw ?? "").replace(TAG, (full, name: string, attrs: string) => {
    const tag = name.toLowerCase();
    if (!allowed.has(tag)) return "";
    if (full.startsWith("</")) return `</${tag}>`;
    if (tag === "br") return "<br>";
    if (tag !== "a") return `<${tag}>`;

    const match = HREF.exec(attrs);
    const url = (match?.[2] ?? match?.[3] ?? match?.[4] ?? "").trim();
    // Ссылка с негодным адресом остаётся ссылкой без адреса: текст автора не
    // должен исчезать из-за того, что он вставил не тот протокол.
    if (!SAFE_HREF.test(url)) return "<a>";
    return `<a href="${escapeAttr(url)}" rel="noopener noreferrer">`;
  });
}

/** Та же строка без всякой разметки — для подсчётов и пустых проверок. */
export function plainText(raw: string | null | undefined): string {
  return String(raw ?? "")
    .replace(/<[^>]*>/g, " ")
    .replace(/&nbsp;/gi, " ")
    .replace(/\s+/g, " ")
    .trim();
}

/** Многострочный текст автора: переносы значимы, разметки в нём нет. */
export function escapeLines(raw: string | null | undefined): string {
  return String(raw ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/\r?\n/g, "<br>");
}
