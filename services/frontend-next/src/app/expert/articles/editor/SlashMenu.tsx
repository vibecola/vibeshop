"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import { Icon } from "@/components/icons";
import { BLOCK_META, type BlockType } from "@/lib/articles";

import { blockHint, insertGroups, searchBlocks } from "./blockCatalog";

/**
 * Меню «/» — вставка блока не отрываясь от клавиатуры.
 *
 * Набрали «/» в начале пустой строки — меню под строкой; дальше буквы сужают
 * его («/фо» → Фото, Галерея, Было и стало), стрелки выбирают, Enter ставит
 * блок на место этой строки, Esc оставляет набранное обычным текстом.
 *
 * Пустой запрос показывает все двадцать блоков сразу, тремя колонками по
 * группам шторки: двадцать строк видно целиком, листать нечего. Внизу —
 * пояснение к выбранному: «Врезку» и «Расчёт стоимости» по названию не
 * угадать, а подписывать каждую строку значило бы удвоить меню.
 *
 * Клавиши ловятся на документе в фазе захвата: фокус остаётся в абзаце, и
 * без этого Enter ушёл бы в `RichText` и разрезал строку вместо вставки.
 */

type Props = {
  query: string;
  onPick: (type: BlockType) => void;
  /** Esc: меню закрывается, набранное остаётся текстом. */
  onDismiss: () => void;
  /** Щелчок мимо меню и мимо его строки. */
  onOutside: () => void;
};

/** Колонки пустого меню: Медиа и Экспертное вместе — так столбцы ровнее. */
const COLUMNS: string[][] = [["Текст"], ["Медиа", "Экспертное"], ["Ссылки"]];

export function SlashMenu({ query, onPick, onDismiss, onOutside }: Props) {
  const matches = useMemo(() => searchBlocks(query), [query]);
  const grouped = query.trim() === "";
  const [active, setActive] = useState(0);
  const list = useRef<HTMLDivElement>(null);
  const root = useRef<HTMLDivElement>(null);

  useEffect(() => setActive(0), [query]);

  const latest = useRef({ matches, active, onPick, onDismiss, onOutside });
  latest.current = { matches, active, onPick, onDismiss, onOutside };

  // Щелчок мимо закрывает меню. «Мимо» — это мимо меню и мимо строки, в
  // которой набрана косая черта: в неё щёлкают, чтобы дописать запрос.
  useEffect(() => {
    function onDown(event: PointerEvent) {
      const target = event.target as Node;
      const line = root.current?.closest("[data-block-id]");
      if (root.current?.contains(target)) return;
      if (line?.querySelector("[data-rich]")?.contains(target)) return;
      latest.current.onOutside();
    }
    document.addEventListener("pointerdown", onDown);
    return () => document.removeEventListener("pointerdown", onDown);
  }, []);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      const { matches, active, onPick, onDismiss } = latest.current;
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        if (!matches.length) return;
        event.preventDefault();
        event.stopPropagation();
        const step = event.key === "ArrowDown" ? 1 : -1;
        setActive((active + step + matches.length) % matches.length);
      } else if (event.key === "Enter" || event.key === "Tab") {
        if (!matches.length) return;
        event.preventDefault();
        event.stopPropagation();
        onPick(matches[active]!);
      } else if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        onDismiss();
      }
    }
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, []);

  useEffect(() => {
    list.current
      ?.querySelector<HTMLElement>(`[data-index="${active}"]`)
      ?.scrollIntoView({ block: "nearest" });
  }, [active]);

  const current = matches[active];

  const row = (type: BlockType) => {
    const index = matches.indexOf(type);
    const on = index === active;
    return (
      <button
        key={type}
        type="button"
        role="option"
        aria-selected={on}
        data-index={index}
        // Фокус остаётся в абзаце: иначе после вставки каретке некуда вернуться.
        onMouseDown={(event) => event.preventDefault()}
        onMouseEnter={() => setActive(index)}
        onClick={() => onPick(type)}
        className={`flex min-h-9 w-full items-center gap-2.5 rounded-lg px-2.5 text-left text-[15px] ${
          on ? "bg-primary/10 font-bold text-primary-dark dark:text-primary" : "text-neutral-text dark:text-gray-100"
        }`}
      >
        <Icon
          name={BLOCK_META[type].icon}
          className={`text-xl ${on ? "text-primary-dark dark:text-primary" : "text-neutral-text-secondary"}`}
        />
        <span className="min-w-0 flex-1">{BLOCK_META[type].label}</span>
        {!grouped ? (
          <span className="hidden truncate text-xs font-normal text-neutral-text-secondary sm:block">
            {blockHint(type).description}
          </span>
        ) : null}
      </button>
    );
  };

  const groups = insertGroups();

  return (
    <div
      ref={root}
      role="listbox"
      aria-label="Вставить блок"
      onMouseDown={(event) => event.preventDefault()}
      className={`absolute left-0 top-full z-30 mt-1 rounded-xl border border-gray-200 bg-white shadow-[0_12px_32px_rgba(17,20,24,.14)] dark:border-gray-700 dark:bg-[#1a2632] ${
        grouped ? "w-full md:w-[700px]" : "w-full sm:w-[460px]"
      }`}
    >
      <div ref={list} className="max-h-[45svh] overflow-y-auto p-2 md:max-h-none">
        {matches.length === 0 ? (
          <p className="px-2.5 py-3 text-sm text-neutral-text-secondary">
            Такого блока нет. Esc — оставить набранное текстом.
          </p>
        ) : grouped ? (
          <div className="grid grid-cols-1 gap-x-1 md:grid-cols-3">
            {COLUMNS.map((column) => (
              <div key={column.join()}>
                {column.map((name) => {
                  const group = groups.find((g) => g.group === name);
                  if (!group) return null;
                  return (
                    <div key={name} className="mb-2">
                      <p className="px-2.5 pb-1 pt-1.5 text-[13px] font-bold text-neutral-text-secondary">
                        {name}
                      </p>
                      {group.types.map(row)}
                    </div>
                  );
                })}
              </div>
            ))}
          </div>
        ) : (
          <>
            <p className="px-2.5 pb-1 pt-1 text-[13px] text-neutral-text-secondary">
              Нашлось по «{query.trim()}»
            </p>
            {matches.map(row)}
          </>
        )}
      </div>

      {current ? (
        <div className="hidden items-center gap-4 rounded-b-xl border-t border-gray-100 bg-[#f6f7f8] px-4 py-2.5 text-sm text-neutral-text-secondary md:flex dark:border-gray-700 dark:bg-[#101922]">
          <span className="min-w-0 flex-1">
            <b className="text-neutral-text dark:text-white">{BLOCK_META[current].label}</b>
            {" — "}
            {blockHint(current).description}
          </span>
          <span className="shrink-0 text-xs">↑ ↓ выбрать · Enter вставить · Esc — оставить текстом</span>
        </div>
      ) : null}
    </div>
  );
}
