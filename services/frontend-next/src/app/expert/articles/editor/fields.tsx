/* eslint-disable @next/next/no-img-element */
"use client";

import { useId, useRef, useState } from "react";

import { Icon } from "@/components/icons";
import { IMAGE_TYPES } from "@/lib/articles";

/**
 * Поля форм в шторках правки блока.
 *
 * Вынесены отдельно, потому что форм девять и все они устроены одинаково:
 * подпись сверху, поле высотой 44px, строки списка карточками с крестиком.
 * Разъехавшись, они дали бы девять разных представлений об одном и том же
 * действии «добавить строку».
 */

const FIELD =
  "flex h-11 w-full items-center rounded-lg border-none bg-[#f0f2f4] px-3 text-[15px] text-neutral-text placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary dark:bg-gray-800 dark:text-white";

export function Label({ children }: { children: React.ReactNode }) {
  return (
    <span className="mb-1 block text-[11px] font-bold uppercase tracking-[0.04em] text-gray-400">
      {children}
    </span>
  );
}

export function TextField({
  value,
  onChange,
  placeholder,
  label,
  numeric,
  className = "",
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  label?: string;
  /** Клавиатура с цифрами: количество, цена, срок. Тип остаётся текстовым —
   *  автор пишет «5-7» и «до 10», а `type=number` такое стирает. */
  numeric?: boolean;
  className?: string;
}) {
  const id = useId();
  return (
    <div className={className}>
      {label ? (
        <label htmlFor={id}>
          <Label>{label}</Label>
        </label>
      ) : null}
      <input
        id={id}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        placeholder={placeholder}
        inputMode={numeric ? "decimal" : undefined}
        className={FIELD}
      />
    </div>
  );
}

export function AreaField({
  value,
  onChange,
  placeholder,
  label,
  rows = 3,
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  label?: string;
  rows?: number;
}) {
  const id = useId();
  return (
    <div>
      {label ? (
        <label htmlFor={id}>
          <Label>{label}</Label>
        </label>
      ) : null}
      <textarea
        id={id}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        placeholder={placeholder}
        rows={rows}
        className="w-full resize-y rounded-lg border-none bg-[#f0f2f4] px-3 py-2.5 text-[15px] leading-relaxed text-neutral-text placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary dark:bg-gray-800 dark:text-white"
      />
    </div>
  );
}

/** Строка списка внутри формы: содержимое и крестик справа. */
export function RowCard({
  onRemove,
  children,
  removeLabel = "Убрать строку",
}: {
  onRemove?: () => void;
  children: React.ReactNode;
  removeLabel?: string;
}) {
  return (
    <div className="relative flex flex-col gap-2 rounded-xl border border-gray-200 bg-white p-3 dark:border-gray-700 dark:bg-[#1a2632]">
      {children}
      {onRemove ? (
        <button
          type="button"
          onClick={onRemove}
          aria-label={removeLabel}
          className="absolute -right-1 -top-1 flex size-9 items-center justify-center rounded-full text-gray-400 transition-colors active:text-red-500"
        >
          <Icon name="close" className="text-[20px]" />
        </button>
      ) : null}
    </div>
  );
}

export function AddButton({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="flex h-12 items-center justify-center gap-2 rounded-xl border border-dashed border-gray-300 text-sm font-bold text-primary transition-colors active:bg-primary/5 dark:border-gray-600"
    >
      <Icon name="add" className="text-lg" />
      {label}
    </button>
  );
}

/** Ряд взаимоисключающих значений: вид врезки, нумерация списка. */
export function ChipRow<T extends string>({
  options,
  value,
  onChange,
}: {
  options: { key: T; label: string }[];
  value: T;
  onChange: (value: T) => void;
}) {
  return (
    <div className="flex flex-wrap gap-1.5">
      {options.map((option) => {
        const active = option.key === value;
        return (
          <button
            key={option.key}
            type="button"
            onClick={() => onChange(option.key)}
            className={`inline-flex h-9 items-center rounded-full border px-3 text-[13px] transition-colors ${
              active
                ? "border-primary bg-primary font-bold text-white"
                : "border-gray-200 bg-white font-semibold text-neutral-text-secondary dark:border-gray-600 dark:bg-transparent"
            }`}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}

/**
 * Место под снимок: пустое — приглашение выбрать файл, заполненное — картинка
 * с крестиком. Заливка идёт сразу, потому что фотографии статьи уходят в
 * хранилище и регистрируются за ней, а в документе лежит только адрес.
 */
export function PhotoSlot({
  url,
  onPick,
  onClear,
  label,
  className = "aspect-[4/3]",
}: {
  url: string;
  onPick: (file: File) => Promise<void> | void;
  onClear: () => void;
  label: string;
  className?: string;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);

  async function choose(file: File | undefined) {
    if (!file) return;
    setBusy(true);
    try {
      await onPick(file);
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  }

  return (
    <div className={`relative w-full overflow-hidden rounded-xl ${className}`}>
      <input
        ref={input}
        type="file"
        accept={IMAGE_TYPES}
        className="hidden"
        onChange={(event) => choose(event.target.files?.[0])}
      />
      {url ? (
        <>
          <img src={url} alt="" className="size-full bg-[#f0f2f4] object-cover" />
          <button
            type="button"
            onClick={onClear}
            aria-label={`Убрать: ${label}`}
            className="absolute right-1.5 top-1.5 flex size-9 items-center justify-center rounded-full bg-[rgba(17,20,24,.6)] text-white"
          >
            <Icon name="close" className="text-[18px]" />
          </button>
        </>
      ) : (
        <button
          type="button"
          disabled={busy}
          onClick={() => input.current?.click()}
          className="flex size-full flex-col items-center justify-center gap-1.5 rounded-xl border border-dashed border-gray-300 bg-[#f6f7f8] text-neutral-text-secondary disabled:opacity-60 dark:border-gray-600 dark:bg-gray-800"
        >
          <Icon
            name={busy ? "hourglass_empty" : "add_photo_alternate"}
            className="text-[26px] text-gray-400"
          />
          <span className="px-2 text-center text-xs font-bold">
            {busy ? "Загружаем" : label}
          </span>
        </button>
      )}
    </div>
  );
}

/** Кнопка «Готово» внизу шторки — одна на все формы. */
export function DoneButton({ label = "Готово", onClick }: { label?: string; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="flex h-12 w-full items-center justify-center rounded-lg bg-primary text-[15px] font-bold text-white transition-colors hover:bg-primary-dark"
    >
      {label}
    </button>
  );
}
