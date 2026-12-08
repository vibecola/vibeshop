"use client";

import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { usePhone } from "@/components/cabinet/usePhone";
import { Icon } from "@/components/icons";
import type { ActivityActionCount, ActivitySummary } from "@/lib/activity";
import { num } from "@/lib/format";

import {
  popoverMotion,
  POPOVER_SURFACE,
  useDismiss,
  usePopoverAlign,
} from "@/components/admin/popover";

/**
 * Отбор «Действие»: несколько значений, с поиском и числами за отбор.
 *
 * На широком экране — окно под кнопкой, как у соседних отборов: раскрываться
 * по-разному рядом стоящим кнопкам нельзя. На телефоне — шторка
 * (`BottomSheet`): список длинный, и под пальцем ему нужен весь низ экрана.
 * Содержимое у обеих одно (`ActionChooser`).
 *
 * Список и подписи приходят со сводки сервера: там же группы и числа за
 * текущий отбор. Своего словаря действий у экрана нет — он разъехался бы с
 * серверным на первом новом действии. Отмеченное пустое действие сервер
 * возвращает с нулём, поэтому снять его галочку можно всегда.
 */
export function ActionFilter({
  summary,
  selected,
  onApply,
}: {
  /** `null` — сводка ещё не пришла или не посчиталась. */
  summary: ActivitySummary | null;
  selected: string[];
  onApply: (actions: string[]) => void;
}) {
  const phone = usePhone();
  const [open, setOpen] = useState(false);
  const boxRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const dialogId = useId();

  const close = useCallback((returnFocus: boolean) => {
    setOpen(false);
    if (returnFocus) buttonRef.current?.focus();
  }, []);
  const onDismiss = useCallback(
    (reason: "outside" | "escape") => close(reason === "escape"),
    [close],
  );
  // Шторка закрывается сама; снаружи слушаем только окно на широком экране.
  useDismiss(open && !phone, boxRef, onDismiss);
  const panelRef = useRef<HTMLDivElement>(null);
  const align = usePopoverAlign(open && !phone, boxRef, panelRef);

  const actions = summary?.actions ?? null;
  const title =
    selected.length === 0
      ? "любое"
      : selected.length === 1
        ? (actions?.find((a) => a.action === selected[0])?.title ?? selected[0])
        : `${selected.length} выбрано`;

  const apply = (next: string[]) => {
    onApply(next);
    close(true);
  };

  const chooser = (
    <ActionChooser
      open={open}
      actions={actions}
      selected={selected}
      onApply={apply}
      compact={!phone}
    />
  );

  return (
    <div ref={boxRef} className="relative w-full sm:w-auto">
      <button
        ref={buttonRef}
        type="button"
        onClick={() => (open ? close(false) : setOpen(true))}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={phone ? undefined : dialogId}
        className={`flex h-10 w-full items-center gap-2 rounded-lg border bg-white px-3 text-sm shadow-sm transition-[border-color,box-shadow] duration-fast sm:w-auto ${
          open ? "border-primary ring-2 ring-primary/15" : "border-neutral-border hover:border-gray-300"
        }`}
      >
        <span className="text-neutral-text-secondary">Действие</span>
        <span className="min-w-0 flex-1 truncate text-left font-bold text-neutral-text sm:flex-none">
          {title}
        </span>
        <Icon
          name="keyboard_arrow_down"
          className={`text-lg text-neutral-text-secondary transition-transform duration-fast ${
            open ? "rotate-180" : ""
          }`}
        />
      </button>

      {phone ? (
        <BottomSheet
          open={open}
          onClose={() => close(true)}
          title="Действия"
          subtitle="Числа: за выбранный период и отбор"
        >
          {chooser}
        </BottomSheet>
      ) : (
        <div
          ref={panelRef}
          id={dialogId}
          role="dialog"
          aria-label="Действия"
          aria-hidden={!open}
          inert={!open}
          className={`absolute top-full z-30 mt-1.5 flex max-h-[min(34rem,72vh)] w-[22rem] max-w-[calc(100vw-2rem)] flex-col overflow-hidden ${
            align === "left" ? "left-0" : "right-0"
          } ${POPOVER_SURFACE} ${popoverMotion(open)}`}
        >
          {chooser}
        </div>
      )}
    </div>
  );
}

function ActionChooser({
  open,
  actions,
  selected,
  onApply,
  compact,
}: {
  open: boolean;
  actions: ActivityActionCount[] | null;
  selected: string[];
  onApply: (actions: string[]) => void;
  /** Окно под кнопкой: своя строка поиска и свой подвал, у шторки они другие. */
  compact: boolean;
}) {
  const [picked, setPicked] = useState<string[]>(selected);
  const [query, setQuery] = useState("");
  const searchRef = useRef<HTMLInputElement>(null);

  // Каждое открытие начинается с того, что стоит в адресе, а не с прошлой
  // недоделанной отметки.
  useEffect(() => {
    if (!open) return;
    setPicked(selected);
    setQuery("");
    if (compact) requestAnimationFrame(() => searchRef.current?.focus());
  }, [open, selected, compact]);

  const groups = useMemo(() => {
    const needle = query.trim().toLowerCase();
    const result: { group: string; items: ActivityActionCount[] }[] = [];
    for (const item of actions ?? []) {
      if (needle && !item.title.toLowerCase().includes(needle)) continue;
      const last = result[result.length - 1];
      if (last && last.group === item.group) last.items.push(item);
      else result.push({ group: item.group, items: [item] });
    }
    return result;
  }, [actions, query]);

  const toggle = (action: string) =>
    setPicked((prev) =>
      prev.includes(action) ? prev.filter((a) => a !== action) : [...prev, action],
    );

  return (
    <div className={`flex min-h-0 flex-1 flex-col ${compact ? "" : "gap-3"}`}>
      <div className={compact ? "p-2.5 pb-1.5" : ""}>
        <label className="relative block">
          <Icon
            name="search"
            className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-lg text-gray-400"
          />
          <input
            ref={searchRef}
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Найти действие"
            aria-label="Найти действие"
            className={`block w-full rounded-lg border-none bg-[#f0f2f4] pl-9 pr-3 text-sm text-gray-900 transition-[background-color,box-shadow] duration-fast placeholder:text-gray-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-primary ${
              compact ? "h-9" : "h-11"
            }`}
          />
        </label>
        {compact ? (
          <p className="px-1 pt-1.5 text-[12px] text-neutral-text-secondary">
            Числа за выбранный период и отбор
          </p>
        ) : null}
      </div>

      <div className={`min-h-0 flex-1 overflow-y-auto overscroll-contain ${compact ? "px-1.5 pb-1.5" : ""}`}>
        {actions === null ? (
          <p className="py-6 text-center text-sm text-neutral-text-secondary">Считаем…</p>
        ) : groups.length === 0 ? (
          <p className="py-6 text-center text-sm text-neutral-text-secondary">
            {query ? "Такого действия нет." : "В этом отборе действий нет."}
          </p>
        ) : (
          groups.map(({ group, items }) => (
            <div
              key={group}
              role="group"
              aria-label={group}
              className="flex flex-col border-t border-[#f0f2f4] pt-1 first:border-t-0 first:pt-0"
            >
              <p
                aria-hidden
                className="px-2.5 pb-1 pt-2 text-[11px] font-bold uppercase tracking-wide text-neutral-text-secondary"
              >
                {group}
              </p>
              {items.map((item) => {
                const checked = picked.includes(item.action);
                return (
                  <label
                    key={item.action}
                    className={`flex cursor-pointer items-center gap-3 rounded-xl px-2.5 text-sm text-neutral-text transition-colors duration-fast hover:bg-[#f0f2f4] ${
                      compact ? "min-h-10" : "min-h-12"
                    }`}
                  >
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => toggle(item.action)}
                      className="size-[18px] rounded border-neutral-border text-primary transition-colors duration-fast focus:ring-primary"
                    />
                    <span className={`min-w-0 flex-1 ${checked ? "font-bold" : ""}`}>
                      {item.title}
                    </span>
                    <span className="text-[13px] tabular-nums text-neutral-text-secondary">
                      {num(item.count)}
                    </span>
                  </label>
                );
              })}
            </div>
          ))
        )}
      </div>

      <div
        className={`flex items-center justify-end gap-2 ${
          compact ? "border-t border-[#f0f2f4] px-2.5 py-2.5" : "pt-1"
        }`}
      >
        <button
          type="button"
          onClick={() => setPicked([])}
          disabled={picked.length === 0}
          className={`inline-flex items-center whitespace-nowrap rounded-lg border border-neutral-border bg-white px-3 text-sm font-bold text-neutral-text shadow-sm transition-colors duration-fast hover:bg-gray-50 disabled:opacity-40 ${
            compact ? "h-9" : "h-11 px-4"
          }`}
        >
          Снять всё
        </button>
        <button
          type="button"
          onClick={() => onApply(picked)}
          // В шторке главная кнопка во всю ширину, как в подвале любой шторки
          // кабинета; в окне под кнопкой ей хватает своей ширины.
          className={`inline-flex items-center justify-center whitespace-nowrap rounded-lg bg-primary px-4 text-sm font-bold text-white shadow-sm transition-colors duration-fast hover:bg-primary-dark ${
            compact ? "h-9" : "h-11 flex-1"
          }`}
        >
          Готово
          {picked.length > 0 ? ` (${picked.length})` : ""}
        </button>
      </div>
    </div>
  );
}
