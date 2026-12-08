"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import { useHoldDrag } from "@/components/cabinet/useHoldDrag";
import { Icon, isIconName } from "@/components/icons/Icon";
import {
  childrenOf,
  pathOf,
  subtreeCounter,
  type AdminCategory,
} from "@/lib/admin-categories";
import { num, plural } from "@/lib/format";

import type { CategoryHandlers } from "./actions";
import type { DropPosition } from "./CategoryTree";

/**
 * Категории на телефоне: один уровень за раз, как настройки телефона.
 *
 * Дерево с отступом в 24px на уровень и пятью значками в строке на узком
 * экране съедало название раньше кнопок. Здесь строка несёт только название,
 * счёт и стрелку; нажатие на раздел уводит внутрь, на лист открывает обзор, а
 * действия уехали в шторку из-под «ещё» (`CategoryActionsSheet`).
 *
 * Порядок меняется удержанием за ручку, только среди соседей: «выше» или
 * «ниже». Перенос в другой раздел на телефоне делается полем «Родитель» в
 * форме правки. Вложение пальцем в строку списка, который сам по себе один
 * уровень, было бы жестом без видимого результата: строка просто исчезает.
 *
 * При поиске уровни не нужны: список плоский, под названием путь.
 */

type Props = {
  categories: AdminCategory[];
  query: string;
  handlers: CategoryHandlers;
  onMore: (category: AdminCategory) => void;
  onMove: (dragged: AdminCategory, target: AdminCategory, position: DropPosition) => void;
};

export function CategoryList({ categories, query, handlers, onMore, onMove }: Props) {
  const [parentId, setParentId] = useState<number | null>(null);
  const needle = query.trim().toLowerCase();
  const searching = needle.length > 0;

  // Открытый раздел удалили или объединили: возвращаемся в корень, а не
  // показываем пустой уровень несуществующей категории.
  useEffect(() => {
    if (parentId !== null && !categories.some((c) => c.id === parentId)) setParentId(null);
  }, [categories, parentId]);

  const countProducts = useMemo(() => subtreeCounter(categories), [categories]);
  const parent = parentId === null ? null : categories.find((c) => c.id === parentId) ?? null;

  const rows = useMemo(
    () =>
      searching
        ? categories
            .filter((c) => c.name.toLowerCase().includes(needle))
            .sort((a, b) => a.name.localeCompare(b.name, "ru"))
        : childrenOf(categories, parentId),
    [categories, needle, parentId, searching],
  );

  const rowRefs = useRef<(HTMLDivElement | null)[]>([]);
  const [drop, setDrop] = useState<{ index: number; pos: "before" | "after" } | null>(null);

  const { dragIndex, begin } = useHoldDrag({
    onLift: () => setDrop(null),
    onMove: (index, _delta, point) => {
      const next = hitTest(rowRefs.current, index, point.y);
      setDrop((prev) => (prev?.index === next?.index && prev?.pos === next?.pos ? prev : next));
    },
    onDrop: (index) => {
      const target = drop;
      setDrop(null);
      const dragged = rows[index];
      const over = target ? rows[target.index] : undefined;
      if (dragged && over && target) onMove(dragged, over, target.pos);
    },
    onCancel: () => setDrop(null),
  });

  return (
    <div>
      {!searching && parent ? (
        <div className="flex items-center gap-1 border-b border-gray-100 px-2 py-2">
          <button
            type="button"
            onClick={() => setParentId(parent.parent_id)}
            aria-label="Назад"
            className="flex size-10 shrink-0 items-center justify-center rounded-lg text-neutral-text-secondary active:bg-gray-100"
          >
            <Icon name="arrow_back" className="text-[22px]" />
          </button>
          <div className="min-w-0 flex-1">
            <p className="truncate text-[15px] font-semibold text-neutral-text">{parent.name}</p>
            {parent.parent_id !== null ? (
              <p className="truncate text-xs text-neutral-text-secondary">
                {pathOf(categories, parent.parent_id)}
              </p>
            ) : null}
          </div>
          <button
            type="button"
            onClick={() => onMore(parent)}
            aria-label={`Действия с «${parent.name}»`}
            className="flex size-10 shrink-0 items-center justify-center rounded-lg text-neutral-text-secondary active:bg-gray-100"
          >
            <Icon name="more_vert" className="text-[22px]" />
          </button>
        </div>
      ) : null}

      {rows.length === 0 ? (
        <p className="px-4 py-10 text-center text-sm text-neutral-text-secondary">
          В этом разделе пока нет подкатегорий.
        </p>
      ) : null}

      {rows.map((category, index) => {
        const children = childrenOf(categories, category.id).length;
        const products = countProducts(category.id);
        const dropping = drop?.index === index ? drop.pos : null;
        const meta = [
          `${num(products)} тов.`,
          children > 0 ? plural(children, "подкатегория", "подкатегории", "подкатегорий") : "",
        ]
          .filter(Boolean)
          .join(" · ");

        return (
          <div
            key={category.id}
            ref={(el) => {
              rowRefs.current[index] = el;
            }}
            className={`flex items-center gap-1 border-b border-gray-50 pr-1 ${
              dragIndex === index ? "opacity-40" : ""
            } ${
              dropping === "before"
                ? "border-t-2 border-t-primary"
                : dropping === "after"
                  ? "border-b-2 border-b-primary"
                  : ""
            }`}
          >
            <button
              type="button"
              onClick={() =>
                children > 0 && !searching ? setParentId(category.id) : handlers.onOverview(category)
              }
              className="flex min-h-[60px] min-w-0 flex-1 items-center gap-3 py-2 pl-3 pr-1 text-left active:bg-gray-50"
            >
              <span className="flex size-9 shrink-0 items-center justify-center overflow-hidden rounded-lg bg-[#f0f2f4]">
                {category.image_url ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img src={category.image_url} alt="" className="size-full object-cover" />
                ) : (
                  <Icon
                    name={isIconName(category.icon) ? category.icon : "category"}
                    className="text-xl text-gray-400"
                  />
                )}
              </span>
              <span className="min-w-0 flex-1">
                {/* Две строки, а не обрезка: справа от названия стоят три
                    кнопки, и в одну строку «Отделочные материалы» читались как
                    «Отделочные матер…». */}
                <span className="line-clamp-2 break-words text-[15px] font-medium leading-snug text-neutral-text">
                  {category.name}
                </span>
                <span className="line-clamp-2 break-words text-xs text-neutral-text-secondary">
                  {searching && category.parent_id !== null
                    ? pathOf(categories, category.parent_id)
                    : meta}
                </span>
              </span>
              {category.is_verified === false ? (
                <span className="shrink-0 rounded-md bg-gray-400 px-1.5 py-0.5 text-[10px] font-bold text-white">
                  Черновик
                </span>
              ) : null}
              {children > 0 && !searching ? (
                <Icon name="chevron_right" className="shrink-0 text-xl text-gray-300" />
              ) : null}
            </button>

            <button
              type="button"
              onClick={() => onMore(category)}
              aria-label={`Действия с «${category.name}»`}
              className="flex size-10 shrink-0 items-center justify-center rounded-lg text-neutral-text-secondary active:bg-gray-100"
            >
              <Icon name="more_vert" className="text-[22px]" />
            </button>

            {searching ? null : (
              <span
                role="button"
                tabIndex={-1}
                aria-label="Перетащить"
                onPointerDown={(event) => begin(event, index, false)}
                // `touch-action` заранее: браузер решает судьбу касания в его начале.
                style={{ touchAction: "none" }}
                className="flex size-10 shrink-0 cursor-grab items-center justify-center text-gray-300"
              >
                <Icon name="drag_indicator" className="text-[22px]" />
              </span>
            )}
          </div>
        );
      })}
    </div>
  );
}

/** Строка под пальцем: верхняя половина это «выше», нижняя «ниже». Себя не считаем. */
function hitTest(
  refs: (HTMLDivElement | null)[],
  dragged: number,
  y: number,
): { index: number; pos: "before" | "after" } | null {
  for (let index = 0; index < refs.length; index += 1) {
    const element = refs[index];
    if (!element) continue;
    const rect = element.getBoundingClientRect();
    if (y < rect.top || y > rect.bottom) continue;
    if (index === dragged) return null;
    return { index, pos: y - rect.top < rect.height / 2 ? "before" : "after" };
  }
  return null;
}
