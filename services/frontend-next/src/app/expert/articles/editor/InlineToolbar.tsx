"use client";

import { useCallback, useEffect, useRef, useState } from "react";

/**
 * Панель форматирования над выделенным текстом.
 *
 * Одна на весь редактор, а не по штуке на поле: панелей столько же, сколько
 * выделений, то есть всегда одна. Появляется только на невырожденном выделении
 * внутри поля с форматированием — на телефоне это ровно тот жест, которым
 * текст и выделяют.
 *
 * Кнопки подписаны словами, а не значками. Изначально так вышло вынужденно:
 * значок рисовала лигатура шрифта, а имени `format_bold` в собранном сабсете
 * не было, и на экране вместо значка появилось бы само слово. Раздел с тех пор
 * переехал на инлайновый SVG (`components/icons`), где контур `format_bold`
 * есть, — но подписи остались словами намеренно: «Ж» и «К» читаются в русском
 * тексте без обучения, а `format_bold` и `format_italic` рисуют ту же латинскую
 * B и I.
 *
 * Команды идут через `document.execCommand`. Он объявлен устаревшим и не
 * заменён ничем: у `contentEditable` другого способа применить начертание к
 * выделению нет, и им же пользуется Editor.js, из-под которого этот редактор
 * вышел.
 */

type Props = {
  /** Абзац под выделением станет заголовком (или обратно). */
  onToggleHeading: (blockId: string) => void;
};

const MARK_TAG = "MARK";

export function InlineToolbar({ onToggleHeading }: Props) {
  const [rect, setRect] = useState<DOMRect | null>(null);
  const [blockId, setBlockId] = useState<string | null>(null);
  const [linkMode, setLinkMode] = useState(false);
  const [linkText, setLinkText] = useState("");
  const savedRange = useRef<Range | null>(null);

  const sync = useCallback(() => {
    const selection = window.getSelection();
    if (!selection || selection.rangeCount === 0 || selection.isCollapsed) {
      // Пока набирают адрес ссылки, выделение схлопнуто — панель обязана
      // остаться на экране, иначе набирать некуда.
      if (!linkMode) setRect(null);
      return;
    }
    const range = selection.getRangeAt(0);
    const host = (
      range.commonAncestorContainer.nodeType === 1
        ? (range.commonAncestorContainer as Element)
        : range.commonAncestorContainer.parentElement
    )?.closest("[data-rich]");
    if (!host) {
      setRect(null);
      return;
    }
    savedRange.current = range.cloneRange();
    setBlockId(host.closest("[data-block-id]")?.getAttribute("data-block-id") ?? null);
    setRect(range.getBoundingClientRect());
  }, [linkMode]);

  useEffect(() => {
    document.addEventListener("selectionchange", sync);
    return () => document.removeEventListener("selectionchange", sync);
  }, [sync]);

  // Панель висит в координатах окна, поэтому при прокрутке её нужно либо
  // двигать, либо убирать. Убираем: выделение, уехавшее за край экрана, уже не
  // то, к которому человек тянулся.
  useEffect(() => {
    if (!rect) return;
    const main = document.querySelector("main");
    const hide = () => {
      if (!linkMode) setRect(null);
    };
    main?.addEventListener("scroll", hide, { passive: true });
    return () => main?.removeEventListener("scroll", hide);
  }, [rect, linkMode]);

  function restore() {
    const range = savedRange.current;
    if (!range) return;
    const selection = window.getSelection();
    selection?.removeAllRanges();
    selection?.addRange(range);
  }

  function run(command: string, value?: string) {
    restore();
    document.execCommand(command, false, value);
    sync();
  }

  /**
   * Маркер. Отдельной команды у него нет: `hiliteColor` оставляет `<span>` со
   * стилем, а рендер статьи разрешает только `<mark>`. Поэтому выделение
   * заворачивается вручную, а повторное нажатие внутри уже размеченного куска
   * снимает разметку целиком.
   */
  function toggleMark() {
    restore();
    const selection = window.getSelection();
    if (!selection || selection.rangeCount === 0) return;
    const range = selection.getRangeAt(0);
    const node =
      range.commonAncestorContainer.nodeType === 1
        ? (range.commonAncestorContainer as Element)
        : range.commonAncestorContainer.parentElement;
    const existing = node?.closest("mark");

    if (existing && existing.tagName === MARK_TAG) {
      const parent = existing.parentNode;
      while (existing.firstChild) parent?.insertBefore(existing.firstChild, existing);
      parent?.removeChild(existing);
      // Правка узлов руками события `input` не создаёт — сообщаем сами, иначе
      // состояние React не узнает о снятом выделении.
      node?.closest("[data-rich]")?.dispatchEvent(new Event("input", { bubbles: true }));
      setRect(null);
      return;
    }

    const fragment = range.cloneContents();
    const wrapper = document.createElement("div");
    wrapper.appendChild(fragment);
    document.execCommand("insertHTML", false, `<mark>${wrapper.innerHTML}</mark>`);
    setRect(null);
  }

  function applyLink() {
    const url = linkText.trim();
    setLinkMode(false);
    setLinkText("");
    if (!url) return;
    // Без схемы браузер посчитал бы адрес относительным и увёл читателя
    // внутрь сайта. Точка в строке — признак домена, а не пути.
    const href = /^(https?:)?\/\/|^\/|^mailto:|^tel:/i.test(url) ? url : `https://${url}`;
    run("createLink", href);
    setRect(null);
  }

  if (!rect) return null;

  const button =
    "flex h-9 min-w-[40px] items-center justify-center rounded-md px-2.5 text-[15px] font-semibold text-white transition-colors active:bg-white/20";

  return (
    <div
      // Панель встаёт над выделением, а если места сверху нет — под ним.
      style={{
        top: rect.top > 64 ? rect.top - 52 : rect.bottom + 12,
        left: Math.max(8, Math.min(rect.left, window.innerWidth - 300)),
      }}
      // `mousedown` по панели забрал бы выделение у текста: браузер снимает его
      // при переносе фокуса, и команда применилась бы к пустоте.
      onMouseDown={(event) => event.preventDefault()}
      onTouchStart={(event) => event.preventDefault()}
      className="fixed z-50 flex items-center gap-0.5 rounded-[10px] bg-neutral-text p-1 shadow-[0_6px_18px_rgba(17,20,24,.25)]"
    >
      {linkMode ? (
        <>
          <input
            autoFocus
            value={linkText}
            onChange={(event) => setLinkText(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") applyLink();
              if (event.key === "Escape") setLinkMode(false);
            }}
            onMouseDown={(event) => event.stopPropagation()}
            placeholder="Адрес ссылки"
            className="h-9 w-52 rounded-md border-none bg-white/10 px-2.5 text-sm text-white placeholder:text-white/50 focus:ring-0"
          />
          <button type="button" onClick={applyLink} className={button}>
            Готово
          </button>
        </>
      ) : (
        <>
          <button type="button" onClick={() => run("bold")} aria-label="Жирный" className={`${button} font-bold`}>
            Ж
          </button>
          <button type="button" onClick={() => run("italic")} aria-label="Курсив" className={`${button} italic`}>
            К
          </button>
          <button type="button" onClick={toggleMark} className={button}>
            Выделить
          </button>
          <button
            type="button"
            onClick={() => {
              savedRange.current = window.getSelection()?.getRangeAt(0).cloneRange() ?? null;
              setLinkMode(true);
            }}
            className={button}
          >
            Ссылка
          </button>
          {blockId ? (
            <button
              type="button"
              onClick={() => {
                onToggleHeading(blockId);
                setRect(null);
              }}
              className={button}
            >
              Заголовок
            </button>
          ) : null}
        </>
      )}
    </div>
  );
}
