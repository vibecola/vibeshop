import type { IconName } from "@/components/icons/Icon";
import type { AdminCategory } from "@/lib/admin-categories";

/**
 * Что можно сделать с категорией — один список на два способа его показать.
 *
 * На широком экране это ряд кнопок в строке дерева, на телефоне — шторка из-под
 * «ещё». Разметка разная по необходимости, а набор и порядок обязаны быть
 * одни: иначе на телефоне однажды не окажется действия, которое есть на
 * компьютере. Так же устроены действия ролика (`components/videos/actions.ts`).
 */

export type CategoryHandlers = {
  onOverview: (category: AdminCategory) => void;
  onShowProducts: (category: AdminCategory) => void;
  onAddChild: (category: AdminCategory) => void;
  onEdit: (category: AdminCategory) => void;
  onDelete: (category: AdminCategory) => void;
};

export type CategoryAction = {
  key: "overview" | "products" | "add-child" | "edit" | "delete";
  label: string;
  icon: IconName;
  /** Необратимое: красным и в ряду, и в шторке. */
  danger?: boolean;
  run: () => void;
};

export function buildCategoryActions(
  category: AdminCategory,
  handlers: CategoryHandlers,
): CategoryAction[] {
  return [
    { key: "overview", label: "Обзор", icon: "donut_small", run: () => handlers.onOverview(category) },
    { key: "products", label: "Товары", icon: "inventory_2", run: () => handlers.onShowProducts(category) },
    { key: "add-child", label: "Добавить подкатегорию", icon: "add", run: () => handlers.onAddChild(category) },
    { key: "edit", label: "Изменить", icon: "edit", run: () => handlers.onEdit(category) },
    { key: "delete", label: "Удалить", icon: "delete", danger: true, run: () => handlers.onDelete(category) },
  ];
}
