"use client";

import { useRef, useState } from "react";

import { useHoldDrag } from "@/components/cabinet/useHoldDrag";
import { num, pluralWord } from "@/lib/format";
import {
  childrenOf,
  descendantIds,
  subtreeCounter,
  type AdminCategory,
} from "@/lib/admin-categories";
import { hiddenProducts } from "@/lib/admin-categories-logic";
import { Icon } from "@/components/icons/Icon";

import { buildCategoryActions, type CategoryHandlers } from "./actions";

/**
 * Дерево категорий каталога: порядок, вложенность и действия над узлом.
 *
 * Строки лежат плоским списком, а не вложенными контейнерами. Уровень рисуется
 * отступом, свёрнутая ветка просто не попадает в список. Так строка находится
 * под пальцем одним проходом по массиву, и порядок строк на экране совпадает с
 * порядком в состоянии: во вложенных контейнерах перенос пришлось бы искать
 * рекурсией по DOM.
 *
 * **Перенос — `useHoldDrag`, а не HTML5 `draggable`.** На телефоне событий
 * переноса нет вовсе, и оригинал там просто не работал: строки не двигались, и
 * узнать об этом можно было, только попробовав. Берутся за отдельную ручку —
 * `touch-action: none` стоит на ней заранее, поэтому прокрутка списка остаётся
 * на всей остальной ширине строки.
 *
 * Куда встанет строка, решает треть высоты: верхняя треть это «выше», нижняя
 * «ниже», середина «внутрь». Те же три зоны были в оригинале, и менять их
 * незачем: они читаются по подсветке без подписи.
 *
 * Клавиатуре перенос доступен через Alt со стрелками. Жест это единственный
 * способ поменять порядок, и оставить клавиатуру без него значило бы закрыть
 * раздел для тех, кто мышью не пользуется.
 */

export type DropPosition = "before" | "after" | "inside";

export type TreeRow = {
  category: AdminCategory;
  level: number;
  childCount: number;
  subtreeProducts: number;
  /** Живые товары ветки сверх витрины: снятые с публикации. */
  subtreeHidden: number;
};

type Props = {
  categories: AdminCategory[];
  /**
   * Видимые строки. Считает их вызывающий (`buildTreeRows`), потому что пустой
   * результат — это его состояние экрана: под поиск ничего не подошло, и вместо
   * дерева рисуется «ничего не найдено» с кнопкой сброса.
   */
  rows: TreeRow[];
  /** Поиск: при непустом дерево раскрыто целиком, а перенос выключен. */
  query: string;
  expanded: Set<number>;
  onToggle: (id: number) => void;
  /** Действия строки: те же, что в шторке на телефоне (`buildCategoryActions`). */
  handlers: CategoryHandlers;
  onMove: (dragged: AdminCategory, target: AdminCategory, position: DropPosition) => void;
};

export function CategoryTree({
  categories,
  rows,
  query,
  expanded,
  onToggle,
  handlers,
  onMove,
}: Props) {
  const searching = query.trim().length > 0;

  const rowRefs = useRef<(HTMLDivElement | null)[]>([]);
  const forbidden = useRef<Set<number>>(new Set());
  const [drop, setDrop] = useState<{ index: number; pos: DropPosition } | null>(null);

  const { dragIndex, begin } = useHoldDrag({
    onLift: (index) => {
      const category = rows[index]?.category;
      forbidden.current = category
        ? new Set([category.id, ...descendantIds(categories, category.id)])
        : new Set();
      setDrop(null);
    },
    onMove: (_index, _delta, point) => {
      const next = hitTest(rows, rowRefs.current, forbidden.current, point.y);
      setDrop((prev) =>
        prev?.index === next?.index && prev?.pos === next?.pos ? prev : next,
      );
    },
    onDrop: (index) => {
      const target = drop;
      setDrop(null);
      const dragged = rows[index]?.category;
      const over = target ? rows[target.index]?.category : undefined;
      if (dragged && over && target) onMove(dragged, over, target.pos);
    },
    onCancel: () => setDrop(null),
  });

  function onRowKeyDown(event: React.KeyboardEvent, index: number) {
    if (!event.altKey) return;
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
    const category = rows[index]?.category;
    if (!category) return;
    const siblings = childrenOf(categories, category.parent_id);
    const at = siblings.findIndex((c) => c.id === category.id);
    const neighbour = siblings[at + (event.key === "ArrowUp" ? -1 : 1)];
    if (!neighbour) return;
    event.preventDefault();
    onMove(category, neighbour, event.key === "ArrowUp" ? "before" : "after");
  }

  if (rows.length === 0) return null;

  return (
    <div aria-label="Дерево категорий">
      {rows.map((row, index) => {
        const { category, level, childCount, subtreeProducts, subtreeHidden } = row;
        const isExpanded = searching || expanded.has(category.id);
        const dropping = drop?.index === index ? drop.pos : null;

        return (
          <div
            key={category.id}
            ref={(el) => {
              rowRefs.current[index] = el;
            }}
            // Строка не забирает себе табуляцию: узлов больше двухсот, и
            // каждый стал бы ещё одной остановкой перед своими же кнопками.
            // Alt со стрелками ловится всплытием, то есть работает, когда фокус
            // стоит на любой кнопке строки.
            onKeyDown={(event) => onRowKeyDown(event, index)}
            style={{ paddingLeft: `${12 + level * 24}px` }}
            // Ряд переносится: значки действий занимают место и невидимыми, и
            // в узкой колонке (окно ~768px рядом с боковым меню) имя сжималось
            // до нуля, а «Удалить» уезжала за край карточки.
            className={`group flex flex-wrap items-center gap-2 py-2.5 pr-3 transition-colors ${
              level === 0 && index > 0 ? "border-t border-gray-50" : ""
            } ${dragIndex === index ? "opacity-40" : ""} ${
              dropping === "inside"
                ? "bg-primary/5 ring-1 ring-inset ring-primary"
                : dropping === "before"
                  ? "border-t-2 border-t-primary"
                  : dropping === "after"
                    ? "border-b-2 border-b-primary"
                    : "hover:bg-gray-50"
            }`}
          >
            {childCount > 0 ? (
              <button
                type="button"
                onClick={() => onToggle(category.id)}
                aria-expanded={isExpanded}
                aria-label={`${isExpanded ? "Свернуть" : "Развернуть"} «${category.name}»`}
                className="flex size-6 shrink-0 items-center justify-center rounded text-gray-400 transition-colors hover:bg-gray-200"
              >
                <span
                  className="material-symbols-outlined text-lg transition-transform duration-base ease-settle"
                  style={{ transform: isExpanded ? "rotate(0deg)" : "rotate(-90deg)" }}
                >
                  expand_more
                </span>
              </button>
            ) : (
              <span className="flex size-6 shrink-0 items-center justify-center">
                <span className="size-1.5 rounded-full bg-gray-200" />
              </span>
            )}

            <span className="flex size-7 shrink-0 items-center justify-center overflow-hidden rounded-md bg-[#f0f2f4]">
              {category.image_url ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img src={category.image_url} alt="" className="size-full object-cover" />
              ) : (
                <span className="material-symbols-outlined text-xl text-gray-300">
                  {category.icon || "category"}
                </span>
              )}
            </span>

            {/* Нажатие на имя открывает обзор: это самый частый вопрос к
                строке, и искать его в ряду из пяти значков незачем. */}
            <button
              type="button"
              onClick={() => handlers.onOverview(category)}
              className="min-w-0 grow basis-40 truncate text-left text-sm font-medium text-neutral-text hover:text-primary"
            >
              {category.name}
            </button>

            {childCount > 0 ? (
              <span
                title="Подкатегорий"
                className="shrink-0 rounded-full bg-gray-100 px-2 py-0.5 text-xs tabular-nums text-neutral-text-secondary"
              >
                {childCount}
              </span>
            ) : null}

            <span title="Товаров в ветке" className="shrink-0 text-xs tabular-nums text-gray-400">
              {num(subtreeProducts)} тов.
            </span>

            {/* Снятые с публикации товары держат категорию при удалении, но на
                витрину не попадают. Без этого числа строка показывала «0 тов.»
                и сервер отказывал в удалении без видимой причины. */}
            {subtreeHidden > 0 ? (
              <span
                title="Живые товары вне витрины. Они держат категорию при удалении."
                className="shrink-0 text-xs tabular-nums text-amber-600"
              >
                ещё {num(subtreeHidden)} {pluralWord(subtreeHidden, "скрыт", "скрыты", "скрыто")}
              </span>
            ) : null}

            {category.is_verified === false ? (
              <span className="shrink-0 rounded-md bg-gray-400 px-2 py-0.5 text-[11px] font-bold text-white">
                Черновик
              </span>
            ) : null}

            <span className="ml-auto flex shrink-0 items-center gap-0.5 opacity-100 transition-opacity md:opacity-0 md:group-focus-within:opacity-100 md:group-hover:opacity-100">
              {buildCategoryActions(category, handlers).map((action) => (
                <button
                  key={action.key}
                  type="button"
                  onClick={action.run}
                  title={action.label}
                  aria-label={`${action.label}: «${category.name}»`}
                  className={`flex size-7 items-center justify-center rounded transition-colors ${
                    action.danger
                      ? "text-red-400 hover:bg-red-50"
                      : action.key === "add-child"
                        ? "text-primary hover:bg-primary/10"
                        : "text-gray-500 hover:bg-gray-100"
                  }`}
                >
                  <Icon name={action.icon} className="text-[15px]" />
                </button>
              ))}
              {searching ? null : (
                <span
                  role="button"
                  tabIndex={-1}
                  aria-label="Перетащить"
                  title="Перетащите: выше или ниже это порядок, на категорию это вложенность"
                  onPointerDown={(event) => begin(event, index, false)}
                  // `touch-action` стоит заранее: браузер решает судьбу касания
                  // в его начале и позже решения не пересматривает.
                  style={{ touchAction: "none" }}
                  className="flex size-7 cursor-grab items-center justify-center rounded text-gray-300 transition-colors hover:bg-gray-100 hover:text-gray-500"
                >
                  <span className="material-symbols-outlined text-[17px]">drag_indicator</span>
                </span>
              )}
            </span>
          </div>
        );
      })}
    </div>
  );
}

/**
 * Видимые строки в порядке показа.
 *
 * При поиске ветка остаётся, если совпало её собственное имя или имя любого
 * потомка: иначе найденный «Ламинат» пропадал бы вместе с «Напольными
 * покрытиями», внутри которых лежит.
 */
export function buildTreeRows(
  categories: AdminCategory[],
  query: string,
  expanded: Set<number>,
): TreeRow[] {
  const needle = query.trim().toLowerCase();
  const searching = needle.length > 0;
  const countProducts = subtreeCounter(categories);
  const countLive = subtreeCounter(categories, "live_product_count");
  const matched = new Map<number, boolean>();

  const hasMatch = (category: AdminCategory): boolean => {
    const cached = matched.get(category.id);
    if (cached !== undefined) return cached;
    // Заглушка от цикла в данных: без неё взаимные родители зациклили бы обход.
    matched.set(category.id, false);
    const own = category.name.toLowerCase().includes(needle);
    const result = own || childrenOf(categories, category.id).some(hasMatch);
    matched.set(category.id, result);
    return result;
  };

  const rows: TreeRow[] = [];
  const walk = (parentId: number | null, level: number) => {
    for (const category of childrenOf(categories, parentId)) {
      if (searching && !hasMatch(category)) continue;
      const children = childrenOf(categories, category.id).filter(
        (child) => !searching || hasMatch(child),
      );
      rows.push({
        category,
        level,
        childCount: children.length,
        subtreeProducts: countProducts(category.id),
        subtreeHidden: hiddenProducts(countProducts(category.id), countLive(category.id)),
      });
      if (children.length > 0 && (searching || expanded.has(category.id))) {
        walk(category.id, level + 1);
      }
    }
  };
  walk(null, 0);
  return rows;
}

/** Строка под пальцем и место в ней. `null` — палец не над допустимой строкой. */
function hitTest(
  rows: TreeRow[],
  refs: (HTMLDivElement | null)[],
  forbidden: Set<number>,
  y: number,
): { index: number; pos: DropPosition } | null {
  for (let index = 0; index < rows.length; index += 1) {
    const element = refs[index];
    if (!element) continue;
    const rect = element.getBoundingClientRect();
    if (y < rect.top || y > rect.bottom) continue;
    if (forbidden.has(rows[index].category.id)) return null;
    const offset = y - rect.top;
    const pos: DropPosition =
      offset < rect.height / 3
        ? "before"
        : offset > (rect.height * 2) / 3
          ? "after"
          : "inside";
    return { index, pos };
  }
  return null;
}
