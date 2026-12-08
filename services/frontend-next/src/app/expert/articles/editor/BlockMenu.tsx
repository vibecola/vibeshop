"use client";

import { useEffect, useRef } from "react";

import { Icon, type IconName } from "@/components/icons";
import { BLOCK_META, type ArticleBlock } from "@/lib/articles";

import { TURN_TARGETS, isTextBlock } from "./blockCatalog";

/**
 * Меню блока — по нажатию на ручку слева (компьютер) и кнопкой «Вид» в
 * нижней панели (телефон, через `TurnIntoGrid`).
 *
 * Сюда переехали переключатели «Раздел/Подраздел» и «Маркированный/
 * Нумерованный»: они стояли под каждым заголовком и над каждым списком всегда,
 * выбран блок или нет, и читались как часть статьи.
 */

type Actions = {
  block: ArticleBlock;
  first: boolean;
  last: boolean;
  onTurn: (key: string) => void;
  onEdit: () => void;
  onDuplicate: () => void;
  onMove: (direction: -1 | 1) => void;
  onRemove: () => void;
};

export function BlockMenu({ onClose, ...actions }: Actions & { onClose: () => void }) {
  const { block, first, last } = actions;
  const box = useRef<HTMLDivElement>(null);
  const editable = BLOCK_META[block.type].edit !== "inline";

  useEffect(() => {
    function onDown(event: MouseEvent) {
      if (!box.current?.contains(event.target as Node)) onClose();
    }
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    // Нажатие, открывшее меню, само не должно его закрыть.
    const timer = setTimeout(() => document.addEventListener("mousedown", onDown), 0);
    document.addEventListener("keydown", onKey);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [onClose]);

  const run = (fn: () => void) => () => {
    onClose();
    fn();
  };

  return (
    <div
      ref={box}
      role="menu"
      aria-label="Действия с блоком"
      className="absolute -left-14 top-9 z-30 w-[280px] rounded-xl border border-gray-200 bg-white p-1.5 text-[15px] shadow-[0_12px_32px_rgba(17,20,24,.14)] dark:border-gray-700 dark:bg-[#1a2632]"
    >
      {isTextBlock(block) ? (
        <>
          <p className="px-2.5 pb-1 pt-1.5 text-[13px] text-neutral-text-secondary">Превратить в</p>
          <TurnIntoGrid block={block} onTurn={(key) => run(() => actions.onTurn(key))()} />
          <div className="my-1 h-px bg-gray-100 dark:bg-gray-700" />
        </>
      ) : null}
      {editable ? <Item icon="edit" label="Изменить" onClick={run(actions.onEdit)} /> : null}
      <Item icon="content_copy" label="Дублировать" onClick={run(actions.onDuplicate)} />
      <Item icon="arrow_upward" label="Выше" hint="Alt ↑" disabled={first} onClick={run(() => actions.onMove(-1))} />
      <Item icon="arrow_downward" label="Ниже" hint="Alt ↓" disabled={last} onClick={run(() => actions.onMove(1))} />
      <div className="my-1 h-px bg-gray-100 dark:bg-gray-700" />
      <Item icon="delete" label="Удалить блок" danger onClick={run(actions.onRemove)} />
    </div>
  );
}

function Item({
  icon,
  label,
  hint,
  onClick,
  disabled,
  danger,
}: {
  icon: IconName;
  label: string;
  hint?: string;
  onClick: () => void;
  disabled?: boolean;
  danger?: boolean;
}) {
  return (
    <button
      type="button"
      role="menuitem"
      onClick={onClick}
      disabled={disabled}
      className={`flex h-10 w-full items-center gap-2.5 rounded-lg px-2.5 text-left hover:bg-[#f0f2f4] disabled:opacity-40 dark:hover:bg-gray-700 ${
        danger ? "text-red-600" : "text-neutral-text dark:text-gray-100"
      }`}
    >
      <Icon name={icon} className="text-xl" />
      <span className="flex-1">{label}</span>
      {hint ? <span className="text-xs text-neutral-text-secondary">{hint}</span> : null}
    </button>
  );
}

/** Сетка «Превратить в»: та же в меню блока и в шторке телефона. */
export function TurnIntoGrid({
  block,
  onTurn,
  large,
}: {
  block: ArticleBlock;
  onTurn: (key: string) => void;
  large?: boolean;
}) {
  return (
    <div className={`grid gap-1.5 px-1 pb-1.5 ${large ? "grid-cols-4" : "grid-cols-4"}`}>
      {TURN_TARGETS.map((target) => {
        const on = target.matches(block);
        return (
          <button
            key={target.key}
            type="button"
            role="menuitemradio"
            aria-checked={on}
            onClick={() => (on ? undefined : onTurn(target.key))}
            className={`flex flex-col items-center justify-center gap-1 rounded-lg border text-[12px] leading-tight ${
              large ? "h-[68px]" : "h-14"
            } ${
              on
                ? "border-primary bg-primary/10 font-bold text-primary-dark dark:text-primary"
                : "border-gray-200 text-neutral-text hover:bg-[#f6f7f8] dark:border-gray-700 dark:text-gray-100"
            }`}
          >
            <Icon name={target.icon} className={target.key === "h3" ? "text-base" : "text-xl"} />
            {target.label}
          </button>
        );
      })}
    </div>
  );
}
