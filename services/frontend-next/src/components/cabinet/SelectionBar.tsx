"use client";

import { useCallback, useState } from "react";

import { Icon } from "@/components/icons";
import { plural } from "@/lib/format";

/**
 * Массовый выбор: галочки на плитках и липкая полоса с действиями внизу.
 *
 * Одна рамка на товары компании, модерацию, обращения из приложения и
 * инвайт-коды. До неё каждое из этих действий делалось по одному: сто товаров
 * снять с витрины значило сто раз открыть карточку, а очередь модерации из
 * двадцати роликов одного автора разбиралась двадцатью нажатиями.
 *
 * Полоса `sticky bottom-0`, как `SaveBar`: `fixed` встал бы под нижнюю
 * панель телефона, а `<main>` уже укорочен ровно на её место. Кнопки действий
 * приходят детьми: набор у каждого экрана свой, а счётчик и «Снять выделение»
 * общие.
 */

export function useSelection<T extends string | number>() {
  const [selected, setSelected] = useState<Set<T>>(() => new Set());
  const toggle = useCallback((id: T) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);
  const clear = useCallback(() => setSelected(new Set()), []);
  const selectAll = useCallback((ids: T[]) => setSelected(new Set(ids)), []);
  return { selected, toggle, clear, selectAll, has: (id: T) => selected.has(id) };
}

/**
 * Галочка на плитке. 44px зоны нажатия при значке в 24: на телефоне плитка
 * мелкая, а промах мимо галочки открывает карточку.
 */
export function SelectCheck({
  checked,
  label,
  onChange,
  className = "",
}: {
  checked: boolean;
  label: string;
  onChange: () => void;
  className?: string;
}) {
  return (
    <button
      type="button"
      role="checkbox"
      aria-checked={checked}
      aria-label={label}
      onClick={(event) => {
        event.preventDefault();
        event.stopPropagation();
        onChange();
      }}
      className={`flex size-11 items-center justify-center ${className}`}
    >
      <span
        className={`flex size-6 items-center justify-center rounded-md border-2 transition-colors ${
          checked ? "border-primary bg-primary text-white" : "border-gray-400 bg-white/95"
        }`}
      >
        {checked ? <Icon name="check" className="text-[18px]" /> : null}
      </span>
    </button>
  );
}

export function SelectionBar({
  count,
  words,
  busy = false,
  onClear,
  onSelectAll,
  children,
}: {
  count: number;
  /** Формы слова: «товар», «товара», «товаров». */
  words: [string, string, string];
  /** Идёт действие: кнопки гаснут, полоса остаётся. */
  busy?: boolean;
  onClear: () => void;
  /** Выбрать всё, что на экране. Не задано — кнопки нет. */
  onSelectAll?: () => void;
  children: React.ReactNode;
}) {
  const shown = count > 0;
  return (
    <div className="pointer-events-none sticky bottom-0 z-30 -mx-4 overflow-hidden md:mx-0 md:overflow-visible md:pb-4 md:pt-2">
      <div
        inert={!shown}
        role="region"
        aria-label="Выбранные элементы"
        aria-busy={busy}
        className={`flex flex-wrap items-center gap-2 border-t border-gray-200 bg-white/92 px-4 py-2.5 backdrop-blur-lg backdrop-saturate-150 transition-[translate,opacity] duration-base ease-settle md:rounded-xl md:border md:bg-white md:px-4 md:py-3 md:shadow-lg md:backdrop-blur-none ${
          shown
            ? "pointer-events-auto translate-y-0 opacity-100"
            : "pointer-events-none translate-y-full opacity-0"
        }`}
      >
        <button
          type="button"
          onClick={onClear}
          disabled={busy}
          aria-label="Снять выделение"
          className="flex size-11 shrink-0 items-center justify-center rounded-xl border border-gray-200 bg-white text-neutral-text-secondary transition-colors hover:bg-gray-50 disabled:opacity-40 md:h-10 md:w-10"
        >
          <Icon name="close" className="text-xl" />
        </button>
        {/* `basis-44`, а не `flex-1` с нулевой основой: с нулём кнопки справа
            не переносились и сжимали счётчик до пары пикселей. */}
        <p className="min-w-0 grow basis-44 truncate text-sm font-bold text-neutral-text">
          {plural(count, words[0], words[1], words[2])}
          {onSelectAll ? (
            <button
              type="button"
              onClick={onSelectAll}
              disabled={busy}
              className="ml-2 text-[13px] font-semibold text-primary hover:underline disabled:opacity-40"
            >
              все на экране
            </button>
          ) : null}
        </p>
        <div className="flex w-full flex-wrap items-center gap-2 md:w-auto">{children}</div>
      </div>
    </div>
  );
}

/** Кнопка действия в полосе выбора. `danger` — красная, для удаления. */
export function SelectionAction({
  icon,
  label,
  onClick,
  disabled = false,
  danger = false,
  primary = false,
}: {
  icon: React.ComponentProps<typeof Icon>["name"];
  label: string;
  onClick: () => void;
  disabled?: boolean;
  danger?: boolean;
  primary?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className={`flex h-11 flex-1 items-center justify-center gap-1.5 whitespace-nowrap rounded-xl px-3 text-sm font-bold transition-colors disabled:cursor-not-allowed disabled:opacity-50 md:h-10 md:flex-none md:rounded-lg md:px-4 ${
        primary
          ? "bg-primary text-white hover:bg-primary-dark"
          : danger
            ? "border border-red-200 bg-white text-red-600 hover:bg-red-50"
            : "border border-gray-200 bg-white text-neutral-text hover:bg-gray-50"
      }`}
    >
      <Icon name={icon} className="text-lg" />
      {label}
    </button>
  );
}

/**
 * Итог массового действия одной строкой: «Опубликовано 12 из 14. 2 не
 * удалось». Нули не пишутся: «0 не удалось» — шум.
 */
export function bulkSummary(done: number, total: number, verb: string): string {
  const failed = total - done;
  if (failed === 0) return `${verb}: ${total}`;
  return `${verb}: ${done} из ${total}. Не удалось: ${failed}`;
}
