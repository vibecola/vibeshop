"use client";

import { useEffect, useMemo, useRef, useState } from "react";

/**
 * Просмотр и правка JSON — порт static/js/json-view.js.
 *
 * Без внешних зависимостей: сканер токенов плюс приём «прозрачная textarea
 * поверх подсвеченного <pre>». Редактор кода целой библиотекой (CodeMirror,
 * Monaco) здесь стоил бы сотни килобайт ради полей настроек Typesense в
 * админке.
 *
 * Стили — в globals.css (`.jv-*`, `.json-editor*`).
 */

// Выше этого объёма подсветка перестаёт окупаться: тормозит вставку больших
// ответов multi_search, поэтому отдаём текст без токенов.
const MAX_HIGHLIGHT_CHARS = 200000;

const NUMBER_RE = /-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/y;

function escapeHtml(value: unknown): string {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

/**
 * JSON → HTML с классами подсветки.
 *
 * Сканер, а не JSON.parse с обратной сериализацией: подсвечивать нужно и
 * невалидный текст — тот, который человек прямо сейчас правит.
 */
export function highlightJson(raw: unknown): string {
  const text = String(raw ?? "");
  if (text.length > MAX_HIGHLIGHT_CHARS) return escapeHtml(text);

  let out = "";
  let i = 0;
  const n = text.length;

  while (i < n) {
    const ch = text[i];

    if (ch === '"') {
      let j = i + 1;
      while (j < n) {
        if (text[j] === "\\") {
          j += 2;
          continue;
        }
        if (text[j] === '"') {
          j += 1;
          break;
        }
        j += 1;
      }
      // Строка перед двоеточием — это ключ, и цвет у него другой. Пробелы
      // между ними пропускаем: форматирование бывает любым.
      let k = j;
      while (k < n && (text[k] === " " || text[k] === "\t")) k += 1;
      const cls = text[k] === ":" ? "jv-key" : "jv-str";
      out += `<span class="${cls}">${escapeHtml(text.slice(i, j))}</span>`;
      i = j;
      continue;
    }

    if (ch === "-" || (ch >= "0" && ch <= "9")) {
      NUMBER_RE.lastIndex = i;
      const match = NUMBER_RE.exec(text);
      if (match) {
        out += `<span class="jv-num">${match[0]}</span>`;
        i += match[0].length;
        continue;
      }
    }

    if (text.startsWith("true", i) || text.startsWith("false", i)) {
      const token = text.startsWith("true", i) ? "true" : "false";
      out += `<span class="jv-bool">${token}</span>`;
      i += token.length;
      continue;
    }

    if (text.startsWith("null", i)) {
      out += '<span class="jv-null">null</span>';
      i += 4;
      continue;
    }

    if (ch === "{" || ch === "}" || ch === "[" || ch === "]") {
      out += `<span class="jv-brace">${ch}</span>`;
      i += 1;
      continue;
    }

    if (ch === "," || ch === ":") {
      out += `<span class="jv-punc">${ch}</span>`;
      i += 1;
      continue;
    }

    out += escapeHtml(ch);
    i += 1;
  }
  return out;
}

export function formatJson(raw: unknown, indent = 2): string {
  if (typeof raw === "string") return JSON.stringify(JSON.parse(raw), null, indent);
  return JSON.stringify(raw, null, indent);
}

/**
 * Значение только на просмотр.
 *
 * dangerouslySetInnerHTML здесь безопасен по построению: в разметку попадают
 * только теги, которые поставил `highlightJson`, а всё пришедшее извне прошло
 * через `escapeHtml`.
 */
export function JsonView({ value, plain = false }: { value: unknown; plain?: boolean }) {
  const text = typeof value === "string" ? value : JSON.stringify(value, null, 2);
  return (
    <pre
      className={plain ? "jv-code jv-plain" : "jv-code"}
      dangerouslySetInnerHTML={{ __html: highlightJson(text) }}
    />
  );
}

export type JsonValidation =
  | { ok: true; value: unknown }
  | { ok: false; message: string; line: number | null };

/**
 * Строка, на которой споткнулся разбор.
 *
 * Текст сообщения у движков разный, общий знаменатель — «position N».
 * Не нашли — вернём null: подсветить не ту строку хуже, чем ни одной.
 */
function errorLine(text: string, error: Error): number | null {
  const match = /position\s+(\d+)/.exec(error.message || "");
  if (!match) return null;
  return text.slice(0, Number(match[1])).split("\n").length;
}

export function validateJson(text: string): JsonValidation {
  const trimmed = text.trim();
  if (!trimmed) return { ok: false, message: "JSON пустой", line: null };
  try {
    return { ok: true, value: JSON.parse(trimmed) };
  } catch (error) {
    return {
      ok: false,
      message: (error as Error).message,
      line: errorLine(text, error as Error),
    };
  }
}

type EditorProps = {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  minHeight?: number | string;
  /** Строка с ошибкой разбора — её номер в колонке слева краснеет. */
  errorLine?: number | null;
  invalid?: boolean;
};

/**
 * Редактор с нумерацией строк.
 *
 * Подсвеченный <pre> лежит под прозрачной textarea, и обе обязаны совпадать по
 * метрике до пикселя — иначе подсветка уезжает из-под каретки. Метрику задаёт
 * общий блок в globals.css, разводить её по компонентам нельзя.
 */
export function JsonEditor({
  value,
  onChange,
  placeholder = "",
  minHeight = 260,
  errorLine: errorAt = null,
  invalid = false,
}: EditorProps) {
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const preRef = useRef<HTMLPreElement>(null);
  const gutterRef = useRef<HTMLDivElement>(null);
  const [scrollTick, setScrollTick] = useState(0);

  const lines = useMemo(() => value.split("\n").length, [value]);

  // Три слоя прокручиваются вместе: скроллит человек только textarea, а
  // подсветка и номера строк повторяют её позицию.
  const syncScroll = () => {
    const ta = textareaRef.current;
    if (!ta) return;
    if (preRef.current) {
      preRef.current.scrollTop = ta.scrollTop;
      preRef.current.scrollLeft = ta.scrollLeft;
    }
    if (gutterRef.current) gutterRef.current.scrollTop = ta.scrollTop;
  };

  useEffect(syncScroll, [value, scrollTick]);

  // Tab внутри редактора — отступ, а не уход фокуса: другого способа набрать
  // вложенность здесь нет.
  const onKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key !== "Tab") return;
    e.preventDefault();
    const ta = e.currentTarget;
    const { selectionStart, selectionEnd } = ta;
    const next = value.slice(0, selectionStart) + "  " + value.slice(selectionEnd);
    onChange(next);
    requestAnimationFrame(() => {
      ta.selectionStart = ta.selectionEnd = selectionStart + 2;
    });
  };

  return (
    <div
      className={invalid ? "json-editor is-invalid" : "json-editor"}
      style={{ minHeight: typeof minHeight === "number" ? `${minHeight}px` : minHeight }}
    >
      <div className="json-editor-gutter" aria-hidden="true" ref={gutterRef}>
        {Array.from({ length: lines }, (_, i) => (
          <span
            key={i}
            className={
              i + 1 === errorAt ? "json-editor-lineno is-error" : "json-editor-lineno"
            }
          >
            {i + 1}
          </span>
        ))}
      </div>
      <div className="json-editor-body">
        <pre className="json-editor-pre" aria-hidden="true" ref={preRef}>
          {/* Перевод строки в конце — иначе последняя строка подсветки
              обрезается на пустом вводе. */}
          <code dangerouslySetInnerHTML={{ __html: `${highlightJson(value)}\n` }} />
        </pre>
        <textarea
          ref={textareaRef}
          className="json-editor-textarea"
          spellCheck={false}
          autoComplete="off"
          autoCapitalize="off"
          autoCorrect="off"
          wrap="off"
          placeholder={placeholder}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onScroll={() => setScrollTick((t) => t + 1)}
          onKeyDown={onKeyDown}
        />
      </div>
    </div>
  );
}
