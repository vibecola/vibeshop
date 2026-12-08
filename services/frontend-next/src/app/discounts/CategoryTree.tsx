"use client";

import { useMemo, useState } from "react";

import {
  categoryTree,
  coveringCategory,
  toggleCategory,
  type CategoryNode,
  type CategoryOption,
} from "@/lib/company-discount-logic";
import { num } from "@/lib/format";

import { PANE, PANE_HEAD, PANE_HINT, PANE_LIST, PANE_TITLE } from "./ui";

/**
 * Панель «Разделы целиком»: дерево из `category_options`, только ветки, где у
 * компании есть товары, и флажок «Пропускать товары со своей акцией» внизу.
 *
 * Отмеченный раздел берёт подразделы с собой, поэтому они под ним стоят
 * отмеченными, бледными и недоступными: снять один из них нельзя, сервер
 * такого не умеет, и галочка, которую можно снять, обещала бы обратное. Число
 * у строки — живые товары компании во всём поддереве, как его считает сервер.
 *
 * Раскрыты с самого начала ветки, где что-то отмечено: иначе действующий набор
 * пришлось бы искать по дереву руками.
 *
 * Отмеченный раздел, которого в дереве больше нет (его товары разошлись или
 * удалены), стоит над деревом с крестиком: снять его больше негде, а сервер на
 * такой набор отвечает 422.
 */
export function CategoryTree({
  options,
  orphans,
  forCompany,
  selected,
  onChange,
  excludeOnSale,
  onExcludeOnSale,
}: {
  options: CategoryOption[];
  /** Отмеченные разделы, которых нет в `options` (`orphanCategories`). */
  orphans: { id: number; name: string }[];
  /** Кабинет компании, а не админка: от этого зависят слова. */
  forCompany: boolean;
  selected: number[];
  onChange: (next: number[]) => void;
  excludeOnSale: boolean;
  onExcludeOnSale: (next: boolean) => void;
}) {
  const roots = useMemo(() => categoryTree(options), [options]);
  const [open, setOpen] = useState<Set<number>>(() => {
    const parents = new Map(options.map((option) => [option.id, option.parent_id]));
    const result = new Set<number>();
    for (const id of selected) {
      let current = parents.get(id) ?? null;
      while (current !== null && !result.has(current)) {
        result.add(current);
        current = parents.get(current) ?? null;
      }
    }
    return result;
  });

  const toggleOpen = (id: number) =>
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const renderNode = (node: CategoryNode, depth: number) => {
    const cover = coveringCategory(node.id, selected, options);
    const checked = cover !== null || selected.includes(node.id);
    const expanded = open.has(node.id);
    const hasKids = node.children.length > 0;
    return (
      <li key={node.id}>
        <div className="flex items-center pr-4" style={{ paddingLeft: `${depth * 28}px` }}>
          {hasKids ? (
            <button
              type="button"
              onClick={() => toggleOpen(node.id)}
              aria-expanded={expanded}
              aria-label={`${expanded ? "Свернуть" : "Развернуть"} раздел ${node.name}`}
              className="grid h-11 w-10 shrink-0 place-items-center rounded-md text-neutral-text-secondary transition-[scale,background-color,color] duration-fast ease-settle active:scale-90 pointer-hover:bg-[#f0f2f4] pointer-hover:text-neutral-text"
            >
              <svg
                width="16"
                height="16"
                viewBox="0 0 16 16"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.8"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
                className={`transition-transform duration-fast ease-settle ${expanded ? "rotate-90" : ""}`}
              >
                <path d="M6 3.5 10.5 8 6 12.5" />
              </svg>
            </button>
          ) : (
            <span className="w-10 shrink-0" />
          )}
          <label
            className={`flex min-h-11 min-w-0 flex-1 items-center gap-2.5 ${
              cover !== null ? "cursor-default" : "cursor-pointer"
            }`}
          >
            <input
              type="checkbox"
              className="promo-check"
              checked={checked}
              disabled={cover !== null}
              onChange={() => onChange(toggleCategory(selected, node.id, options))}
            />
            <span className={`min-w-0 flex-1 ${hasKids ? "font-bold" : ""}`}>{node.name}</span>
            <span className="text-sm tabular-nums text-neutral-text-secondary">
              {num(node.products_count)}
            </span>
          </label>
        </div>
        {hasKids && expanded ? (
          <ul>{node.children.map((child) => renderNode(child, depth + 1))}</ul>
        ) : null}
      </li>
    );
  };

  return (
    <div className={PANE}>
      <div className={PANE_HEAD}>
        <h3 className={PANE_TITLE}>Разделы целиком</h3>
        <p className={PANE_HINT}>
          Отмеченный раздел попадает со всеми подразделами и новыми товарами
        </p>
      </div>
      {orphans.length > 0 ? (
        <ul
          className="m-0 list-none border-b border-neutral-border px-4 py-2"
          aria-label="Разделы, которых нет в каталоге"
        >
          {orphans.map((orphan) => (
            <li key={orphan.id} className="flex min-h-11 items-center gap-2.5">
              <span className="min-w-0 flex-1">
                <span className="block">{orphan.name}</span>
                <span className="block text-[13px] text-neutral-text-secondary">
                  {forCompany ? "Ваших товаров" : "Товаров компании"} в разделе больше нет
                </span>
              </span>
              <button
                type="button"
                onClick={() => onChange(selected.filter((id) => id !== orphan.id))}
                aria-label={`Убрать раздел «${orphan.name}»`}
                className="grid size-11 shrink-0 place-items-center rounded-md text-neutral-text-secondary transition-[scale,background-color,color] duration-fast ease-settle active:scale-90 pointer-hover:bg-[#f0f2f4] pointer-hover:text-neutral-text"
              >
                <svg
                  width="16"
                  height="16"
                  viewBox="0 0 16 16"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                  aria-hidden="true"
                >
                  <path d="M4 4l8 8M12 4l-8 8" />
                </svg>
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      {roots.length === 0 ? (
        <p className="m-0 p-4 text-neutral-text-secondary">
          {forCompany
            ? "У ваших товаров пока нет разделов. Отметьте товары по одному."
            : "У товаров компании пока нет разделов. Отметьте товары по одному."}
        </p>
      ) : (
        <ul className={PANE_LIST} aria-label="Разделы каталога">
          {roots.map((node) => renderNode(node, 0))}
        </ul>
      )}
      <div className="rounded-b-lg border-t border-neutral-border bg-[#fafbfc] px-4 pb-2.5 pt-1.5">
        <label className="flex min-h-11 cursor-pointer items-start gap-2.5 py-2">
          <input
            type="checkbox"
            className="promo-check mt-px"
            checked={excludeOnSale}
            onChange={(event) => onExcludeOnSale(event.target.checked)}
          />
          <span>
            <span className="font-bold">Пропускать товары со своей акцией</span>
            <span className="block text-sm text-neutral-text-secondary">
              Только в отмеченных разделах. Товары, выбранные поштучно справа, получат скидку всё
              равно.
            </span>
          </span>
        </label>
      </div>
    </div>
  );
}
