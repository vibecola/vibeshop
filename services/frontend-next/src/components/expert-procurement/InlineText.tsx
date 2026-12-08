"use client";

import { useEffect, useRef, useState } from "react";

import { useAutoGrow } from "@/components/cabinet/useAutoGrow";
import { Icon } from "@/components/icons";

import { INPUT } from "./ui";

/**
 * Текст, который правится там же, где написан: нажали — стал полем, Enter или уход
 * из поля сохраняет, Esc возвращает как было. Так же, как категория меняется
 * чипом, без отдельной кнопки «Изменить» и окна поверх страницы.
 *
 * Enter сохраняет, Shift+Enter — перенос строки: заявки пишут одной фразой, а
 * сохранить хочется привычной клавишей.
 */
export function InlineText({
  value,
  onSave,
  ariaLabel,
  maxLength,
  disabled = false,
  textClassName,
  placeholder,
}: {
  value: string;
  /** Вернуть `false`, если сервер не принял: поле останется открытым с набранным. */
  onSave: (next: string) => Promise<boolean>;
  ariaLabel: string;
  maxLength: number;
  disabled?: boolean;
  /** Вид текста в покое: размер и жирность задаёт место, где он стоит. */
  textClassName: string;
  placeholder?: string;
}) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(value);
  const [saving, setSaving] = useState(false);
  const ref = useAutoGrow(editing ? text : "");
  const cancelled = useRef(false);

  useEffect(() => {
    if (!editing) return;
    const node = ref.current;
    if (!node) return;
    node.focus();
    node.setSelectionRange(node.value.length, node.value.length);
  }, [editing, ref]);

  function open() {
    if (disabled) return;
    setText(value);
    cancelled.current = false;
    setEditing(true);
  }

  async function commit() {
    if (cancelled.current) return;
    const next = text.trim();
    if (!next || next === value) {
      setEditing(false);
      return;
    }
    setSaving(true);
    const ok = await onSave(next);
    setSaving(false);
    if (ok) setEditing(false);
  }

  if (editing) {
    return (
      <textarea
        ref={ref}
        rows={1}
        maxLength={maxLength}
        value={text}
        disabled={saving}
        aria-label={ariaLabel}
        placeholder={placeholder}
        onChange={(event) => setText(event.target.value)}
        onBlur={() => void commit()}
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            cancelled.current = true;
            setEditing(false);
          } else if (event.key === "Enter" && !event.shiftKey) {
            event.preventDefault();
            void commit();
          }
        }}
        className={`${INPUT} w-full resize-none overflow-hidden leading-normal`}
      />
    );
  }

  return (
    <button
      type="button"
      onClick={open}
      disabled={disabled}
      aria-label={`${ariaLabel}: ${value}. Изменить`}
      className="group -mx-2 inline-flex min-h-11 max-w-[calc(100%+1rem)] min-w-0 items-baseline gap-1.5 rounded-lg px-2 py-1 text-left transition-colors disabled:cursor-default md:hover:bg-gray-50 md:disabled:hover:bg-transparent"
    >
      <span
        className={`min-w-0 whitespace-pre-line break-words ${textClassName}`}
      >
        {value}
      </span>
      {disabled ? null : (
        <Icon
          name="edit"
          className="shrink-0 translate-y-[2px] text-base text-neutral-text-secondary opacity-60 transition-opacity md:group-hover:opacity-100"
        />
      )}
    </button>
  );
}
