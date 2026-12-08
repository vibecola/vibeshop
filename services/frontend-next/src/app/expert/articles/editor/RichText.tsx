"use client";

import { createContext, useContext, useEffect, useRef } from "react";

import type { ArticleBlock } from "@/lib/articles";
import { escapeLines } from "@/lib/article-html";

import { blocksFromHtml, blocksFromText } from "./pasteBlocks";

/**
 * Номер отмены. Поле неуправляемое и не перезаписывает себя, пока в нём
 * каретка; отмена — единственный случай, когда перезаписать нужно и такое.
 * Редактор увеличивает номер на каждый Ctrl+Z / Ctrl+Shift+Z.
 */
export const RichRevision = createContext(0);

/** Каретка в узле на `offset` знаков от начала текста. */
export function focusAt(node: HTMLElement, offset: number) {
  node.focus();
  const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
  let left = offset;
  let text = walker.nextNode() as Text | null;
  while (text) {
    const length = text.textContent?.length ?? 0;
    if (left <= length) {
      const range = document.createRange();
      range.setStart(text, left);
      range.collapse(true);
      const selection = window.getSelection();
      selection?.removeAllRanges();
      selection?.addRange(range);
      return;
    }
    left -= length;
    text = walker.nextNode() as Text | null;
  }
  focusEnd(node);
}

/** Каретка стоит в самом начале поля и ничего не выделено. */
function caretAtStart(node: HTMLElement): boolean {
  const selection = window.getSelection();
  if (!selection || selection.rangeCount === 0 || !selection.isCollapsed) return false;
  const range = selection.getRangeAt(0);
  if (!node.contains(range.startContainer)) return false;
  const before = document.createRange();
  before.setStart(node, 0);
  before.setEnd(range.startContainer, range.startOffset);
  return before.toString() === "";
}

/** Текст блока одной строкой — для вставки туда, где блоков быть не может. */
function blockPlain(block: ArticleBlock): string {
  switch (block.type) {
    case "paragraph":
    case "header":
    case "quote":
      return block.data.text;
    case "list":
      return block.data.items.join(" ");
    default:
      return "";
  }
}

/**
 * Поле с форматированием: абзац, заголовок, пункт списка, ячейка таблицы.
 *
 * Это `contentEditable`, потому что хранится размеченный текст: `<b>`, `<i>`,
 * ссылка, выделение маркером. Обычный `<textarea>` такого не умеет, а свой
 * разбор разметки в поле ввода — это редактор внутри редактора.
 *
 * Поле НЕуправляемое после монтирования, и это не небрежность. Присваивать
 * `innerHTML` на каждый набранный символ значит на каждый символ разрушать
 * дерево под курсором: каретка прыгает в начало, а родная история отмены
 * (Cmd+Z прямо в поле) обнуляется. Поэтому разметка из пропа кладётся в узел
 * только тогда, когда её поменяли снаружи — переключением заголовка,
 * перестановкой блоков, загрузкой статьи.
 *
 * Enter не переносит строку, а зовёт `onEnter`: в документе Editor.js абзац —
 * это блок, и вторая строка внутри блока сделала бы документ, который потом
 * нечем разделить. `Backspace` в пустом поле убирает блок — тем же движением,
 * каким его убирают в любом редакторе.
 */

type Props = {
  value: string;
  onChange: (html: string) => void;
  placeholder?: string;
  className?: string;
  /**
   * Новый блок или пункт ниже. Поле режется по каретке: `html` — что
   * осталось до неё, `tail` — что было после и уезжает в новый блок. Набранное
   * передаётся явно: состояние React к этому моменту ещё не обновилось, и
   * обработчик, собравший новый список из старого значения, затёр бы
   * последнее слово.
   */
  onEnter?: (html: string, tail: string) => void;
  /** Пустое поле и `Backspace` — блок или пункт убирают. */
  onRemoveEmpty?: () => void;
  /**
   * Вставили несколько абзацев. `html` — что было до каретки, `tail` — после;
   * блоки встают между ними. Нет обработчика — вставка ляжет в поле одной
   * строкой, без чужой разметки.
   */
  onPasteBlocks?: (html: string, blocks: ArticleBlock[], tail: string) => void;
  /**
   * Backspace в самом начале непустого поля: склеить с блоком выше или, если
   * выше не текст, выделить его. Получает набранное — оно уезжает в блок выше.
   */
  onBackspaceStart?: (html: string) => void;
  /** Одна строка: Enter ничего не делает (подпись к фото). */
  singleLine?: boolean;
  /** Поставить каретку сюда сразу после появления: в конец или в начало. */
  autoFocus?: boolean | "start" | "end";
  ariaLabel?: string;
};

/** Каретка в конец узла: так ведёт себя переход в только что созданный блок. */
export function focusEnd(node: HTMLElement) {
  placeCaret(node, false);
}

/** Каретка в начало — в абзац, отрезанный Enter-ом посреди текста. */
export function focusStart(node: HTMLElement) {
  placeCaret(node, true);
}

function placeCaret(node: HTMLElement, start: boolean) {
  node.focus();
  const range = document.createRange();
  range.selectNodeContents(node);
  range.collapse(start);
  const selection = window.getSelection();
  selection?.removeAllRanges();
  selection?.addRange(range);
}

/**
 * Разметка после каретки, вырезанная из поля. Поле после вызова держит только
 * то, что было до каретки. Выделение сначала удаляется — Enter поверх
 * выделенного слова заменяет его, как в любом редакторе.
 */
function cutTail(node: HTMLElement): string {
  const selection = window.getSelection();
  if (!selection || selection.rangeCount === 0) return "";
  const range = selection.getRangeAt(0);
  if (!node.contains(range.startContainer)) return "";
  range.deleteContents();
  const after = document.createRange();
  after.setStart(range.startContainer, range.startOffset);
  after.setEnd(node, node.childNodes.length);
  const fragment = after.extractContents();
  const holder = document.createElement("div");
  holder.appendChild(fragment);
  // Пустые теги, оставшиеся от разреза жирного слова, — не содержание.
  return holder.textContent?.trim() || holder.querySelector("img") ? holder.innerHTML : "";
}

export function RichText({
  value,
  onChange,
  placeholder,
  className = "",
  onEnter,
  onRemoveEmpty,
  onPasteBlocks,
  onBackspaceStart,
  singleLine,
  autoFocus,
  ariaLabel,
}: Props) {
  const ref = useRef<HTMLDivElement>(null);
  // Что мы сами в последний раз отдали наружу: по этому значению отличается
  // «проп изменился снаружи» от «проп догнал наш же ввод».
  const emitted = useRef(value);
  const revision = useContext(RichRevision);
  const seenRevision = useRef(revision);

  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    // Отмена (Ctrl+Z редактора) возвращает текст и в поле с кареткой: иначе
    // отменённое осталось бы на экране, а в документе — нет.
    if (revision !== seenRevision.current) {
      seenRevision.current = revision;
      if (node.innerHTML !== value) {
        node.innerHTML = value;
        emitted.current = value;
        if (document.activeElement === node) focusEnd(node);
      }
      return;
    }
    if (value === emitted.current) return;
    if (document.activeElement === node) return;
    node.innerHTML = value;
    emitted.current = value;
  }, [value, revision]);

  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    node.innerHTML = value;
    if (autoFocus === "start") focusStart(node);
    else if (autoFocus) focusEnd(node);
    // Первичная укладка разметки делается один раз, на монтировании: дальше
    // полем распоряжается браузер.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function emit() {
    const node = ref.current;
    if (!node) return;
    // Опустевшее поле браузер оставляет с `<br>` внутри, и оно перестаёт быть
    // `:empty` — подсказка-заполнитель пропадала бы навсегда после первой же
    // очистки.
    if (!node.textContent?.trim() && !node.querySelector("img")) node.innerHTML = "";
    emitted.current = node.innerHTML;
    onChange(node.innerHTML);
  }

  return (
    <div
      ref={ref}
      contentEditable
      suppressContentEditableWarning
      role="textbox"
      aria-label={ariaLabel ?? placeholder}
      data-rich="1"
      data-placeholder={placeholder ?? ""}
      onInput={emit}
      onBlur={emit}
      onPaste={(event) => {
        const node = ref.current;
        if (!node) return;
        const html = event.clipboardData.getData("text/html");
        const text = event.clipboardData.getData("text/plain");
        if (!html && !text) return;
        event.preventDefault();
        const blocks = html ? blocksFromHtml(html) : blocksFromText(text);
        const single = blocks.length === 1 && blocks[0]!.type === "paragraph";
        if (!blocks.length || single || !onPasteBlocks) {
          // Одна строка — прямо в поле, но без чужих шрифтов и классов.
          const inline = single
            ? (blocks[0]!.data as { text: string }).text
            : blocks.length
              ? blocks.map((b) => blockPlain(b)).join(" ")
              : escapeLines(text).replace(/<br>/g, " ");
          document.execCommand("insertHTML", false, inline);
          emit();
          return;
        }
        const tail = cutTail(node);
        emit();
        onPasteBlocks(node.innerHTML, blocks, tail);
      }}
      onKeyDown={(event) => {
        if (event.key === "Enter" && singleLine) {
          event.preventDefault();
          return;
        }
        if (event.key === "Enter" && !event.shiftKey && onEnter) {
          event.preventDefault();
          const node = ref.current;
          const tail = node ? cutTail(node) : "";
          emit();
          onEnter(node?.innerHTML ?? "", tail);
          return;
        }
        if (
          event.key === "Backspace" &&
          onRemoveEmpty &&
          !ref.current?.textContent?.trim()
        ) {
          event.preventDefault();
          onRemoveEmpty();
          return;
        }
        if (event.key === "Backspace" && onBackspaceStart && ref.current && caretAtStart(ref.current)) {
          event.preventDefault();
          emit();
          onBackspaceStart(ref.current.innerHTML);
        }
      }}
      className={`outline-none empty:before:text-gray-400 empty:before:content-[attr(data-placeholder)] ${className}`}
    />
  );
}
