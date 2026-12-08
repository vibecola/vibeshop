"use client";

import { useRef } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { Icon } from "@/components/icons/Icon";
import { pathOf, type AdminCategory } from "@/lib/admin-categories";

import { buildCategoryActions, type CategoryHandlers } from "./actions";

/**
 * Действия над категорией на телефоне — то же, что ряд значков в строке дерева.
 *
 * Набор берётся из `buildCategoryActions`, а не собирается здесь заново. Шапка
 * называет категорию и её место: шторка закрывает собой строку, из-под которой
 * её вызвали, и без напоминания «Удалить» становится ставкой.
 */

type Props = {
  category: AdminCategory | null;
  categories: AdminCategory[];
  handlers: CategoryHandlers;
  onClose: () => void;
};

export function CategoryActionsSheet({ category, categories, handlers, onClose }: Props) {
  // Пока шторка уезжает, в пропе уже `null`: держим последнюю категорию.
  const shown = useRef<AdminCategory | null>(null);
  if (category) shown.current = category;
  const current = category ?? shown.current;

  const actions = current ? buildCategoryActions(current, handlers) : [];
  const where =
    current && current.parent_id !== null ? pathOf(categories, current.parent_id) : "Корень каталога";

  return (
    <BottomSheet open={category !== null} onClose={onClose} title={current?.name ?? ""} subtitle={where}>
      <ul className="-mx-1 flex flex-col">
        {actions.map((action) => (
          <li key={action.key}>
            <button
              type="button"
              onClick={() => {
                onClose();
                action.run();
              }}
              className={`flex min-h-[52px] w-full items-center gap-3 rounded-xl px-3 py-2 text-left text-[15px] font-semibold transition-colors active:bg-gray-100 ${
                action.danger ? "text-red-600" : "text-neutral-text"
              }`}
            >
              <Icon
                name={action.icon}
                className={`text-[22px] ${action.danger ? "text-red-500" : "text-neutral-text-secondary"}`}
              />
              {action.label}
            </button>
          </li>
        ))}
      </ul>
    </BottomSheet>
  );
}
