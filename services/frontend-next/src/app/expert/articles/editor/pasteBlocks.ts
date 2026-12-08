import { blockId, type ArticleBlock } from "@/lib/articles";
import { escapeLines, plainText } from "@/lib/article-html";

/**
 * Вставка из буфера: текст из Word, Google Docs или с сайта — в блоки статьи.
 *
 * Без этого вставка клала в абзац чужую разметку как есть (шрифты, классы,
 * `<span style>`), а три абзаца становились одним блоком: разделить их можно
 * было только Enter-ом, по одному.
 *
 * На выходе только то, что умеет ставить сама панель форматирования: `<b>`,
 * `<i>`, `<u>`, `<s>`, `<mark>`, `<code>`, `<br>`, ссылка. Те же теги
 * пропускает рендер (`lib/article-html`), так что вставленное выглядит у
 * читателя ровно так же, как набранное руками.
 */

const SAFE_HREF = /^(https?:\/\/|\/|mailto:|tel:)/i;

function escapeText(value: string): string {
  return value.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

/** Начертание из `style`: Google Docs ставит жирный так, а не тегом. */
function styleWraps(el: HTMLElement): [string, string] {
  const style = el.getAttribute("style") ?? "";
  let open = "";
  let close = "";
  const weight = /font-weight\s*:\s*(\d+|bold)/i.exec(style)?.[1];
  if (weight && (weight === "bold" || Number(weight) >= 600)) {
    open += "<b>";
    close = "</b>" + close;
  }
  if (/font-style\s*:\s*italic/i.test(style)) {
    open += "<i>";
    close = "</i>" + close;
  }
  return [open, close];
}

/** Строчная разметка узла, очищенная до разрешённых тегов. */
export function cleanInline(node: Node): string {
  if (node.nodeType === Node.TEXT_NODE) {
    return escapeText((node.textContent ?? "").replace(/\s+/g, " "));
  }
  if (node.nodeType !== Node.ELEMENT_NODE) return "";
  const el = node as HTMLElement;
  const tag = el.tagName.toLowerCase();
  const inner = () => Array.from(el.childNodes).map(cleanInline).join("");
  switch (tag) {
    case "br":
      return "<br>";
    case "b":
    case "strong":
      // Google Docs заворачивает в <b style="font-weight:normal"> весь документ.
      return /font-weight\s*:\s*(normal|400)/i.test(el.getAttribute("style") ?? "")
        ? inner()
        : `<b>${inner()}</b>`;
    case "i":
    case "em":
      return `<i>${inner()}</i>`;
    case "u":
      return `<u>${inner()}</u>`;
    case "s":
    case "strike":
    case "del":
      return `<s>${inner()}</s>`;
    case "mark":
      return `<mark>${inner()}</mark>`;
    case "code":
      return `<code>${inner()}</code>`;
    case "a": {
      const href = (el.getAttribute("href") ?? "").trim();
      return SAFE_HREF.test(href)
        ? `<a href="${href.replace(/&/g, "&amp;").replace(/"/g, "&quot;")}">${inner()}</a>`
        : inner();
    }
    case "script":
    case "style":
    case "head":
    case "meta":
    case "title":
      return "";
    default: {
      const [open, close] = styleWraps(el);
      return `${open}${inner()}${close}`;
    }
  }
}

/** Пробелы по краям строки и пустые теги — мусор от разметки. */
function tidy(html: string): string {
  return html
    .replace(/^(\s|&nbsp;|<br>)+|(\s|&nbsp;|<br>)+$/g, "")
    .replace(/<(b|i|u|s|mark|code)>(\s*)<\/\1>/g, "$2");
}

const BLOCK_TAGS = new Set([
  "p", "div", "section", "article", "h1", "h2", "h3", "h4", "h5", "h6",
  "ul", "ol", "blockquote", "table", "li", "pre", "hr",
]);

function hasBlockChild(el: Element): boolean {
  return Array.from(el.children).some((child) => BLOCK_TAGS.has(child.tagName.toLowerCase()));
}

/** Разметка из буфера — в блоки. Пусто — значит блоков в ней не нашлось. */
export function blocksFromHtml(html: string): ArticleBlock[] {
  const doc = new DOMParser().parseFromString(html, "text/html");
  const out: ArticleBlock[] = [];
  let loose: Node[] = [];

  const flushLoose = () => {
    const text = tidy(loose.map(cleanInline).join(""));
    loose = [];
    if (plainText(text)) out.push({ id: blockId(), type: "paragraph", data: { text } });
  };

  const walk = (parent: Element) => {
    for (const child of Array.from(parent.childNodes)) {
      if (child.nodeType !== Node.ELEMENT_NODE) {
        loose.push(child);
        continue;
      }
      const el = child as Element;
      const tag = el.tagName.toLowerCase();
      if (!BLOCK_TAGS.has(tag)) {
        loose.push(el);
        continue;
      }
      flushLoose();
      if (tag === "ul" || tag === "ol") {
        const items = Array.from(el.querySelectorAll(":scope > li"))
          .map((li) => tidy(cleanInline(li)))
          .filter((item) => plainText(item));
        if (items.length) {
          out.push({ id: blockId(), type: "list", data: { style: tag === "ol" ? "ordered" : "unordered", items } });
        }
      } else if (/^h[1-6]$/.test(tag)) {
        const text = tidy(cleanInline(el));
        if (plainText(text)) {
          out.push({ id: blockId(), type: "header", data: { text, level: tag <= "h2" ? 2 : 3 } });
        }
      } else if (tag === "blockquote" && !hasBlockChild(el)) {
        const text = tidy(cleanInline(el));
        if (plainText(text)) out.push({ id: blockId(), type: "quote", data: { text, caption: "" } });
      } else if (tag === "hr") {
        out.push({ id: blockId(), type: "delimiter", data: {} });
      } else if (hasBlockChild(el)) {
        walk(el);
      } else {
        // Абзац, ячейка, пункт вне списка: строки внутри — переносы, не блоки.
        loose.push(el);
        flushLoose();
      }
    }
  };

  walk(doc.body);
  flushLoose();
  return out;
}

/**
 * Простой текст — в блоки. Абзацы разделяет пустая строка, а если пустых
 * строк нет вовсе — каждая строка. Строки с «- », «• » подряд — список,
 * «## » — раздел: так пишут в заметках и мессенджерах.
 */
export function blocksFromText(text: string): ArticleBlock[] {
  const normalized = text.replace(/\r\n?/g, "\n").trim();
  if (!normalized) return [];
  const chunks = /\n\s*\n/.test(normalized) ? normalized.split(/\n\s*\n/) : normalized.split("\n");
  const out: ArticleBlock[] = [];
  for (const chunk of chunks) {
    const lines = chunk.split("\n").map((line) => line.trim()).filter(Boolean);
    if (!lines.length) continue;
    const bullet = /^[-•*–]\s+/;
    const number = /^\d+[.)]\s+/;
    if (lines.every((line) => bullet.test(line)) || lines.every((line) => number.test(line))) {
      const ordered = number.test(lines[0]!);
      out.push({
        id: blockId(),
        type: "list",
        data: {
          style: ordered ? "ordered" : "unordered",
          items: lines.map((line) => escapeText(line.replace(ordered ? number : bullet, ""))),
        },
      });
      continue;
    }
    const heading = /^(#{1,3})\s+(.*)$/.exec(lines[0]!);
    if (heading && lines.length === 1) {
      out.push({
        id: blockId(),
        type: "header",
        data: { text: escapeText(heading[2]!), level: heading[1]!.length === 3 ? 3 : 2 },
      });
      continue;
    }
    out.push({ id: blockId(), type: "paragraph", data: { text: escapeLines(lines.join("\n")) } });
  }
  return out;
}
