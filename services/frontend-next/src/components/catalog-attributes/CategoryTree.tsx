"use client";

import { useEffect, useMemo, useState } from "react";

import { Icon } from "@/components/icons";
import { num } from "@/lib/format";
import type { CatalogCategoryNode, CategoryIndex } from "@/lib/catalog-attributes";
import { ancestorsOf, readiness, treeView } from "@/lib/catalog-attributes-logic";

/**
 * Дерево категорий слева.
 *
 * Двести с лишним узлов целиком не читаются: нужную категорию ищут поиском, а
 * ветки свёрнуты. Путь до выбранной раскрывается сам — при первой загрузке, по
 * ссылке «из „Мебели“» в карточке, по клику в пути над заголовком.
 *
 * Группа и категория различаются значком. Группа характеристику только задаёт,
 * а спрашивают её с категорий внутри: товары должны лежать там.
 *
 * У категории вместо числа характеристик — кольцо готовности: сколько из её
 * набора (с полученным от групп) уже есть у товаров. Пунктир — набор не задан;
 * фильтр «Без набора» оставляет только такие категории с товарами, то есть
 * ровно то, что осталось сделать.
 */

type Props = {
  nodes: CatalogCategoryNode[];
  index: CategoryIndex;
  selectedId: number | null;
  /** Категории с несохранёнными правками: помечаются точкой. */
  dirtyIds: Set<number>;
  onSelect: (id: number) => void;
};

export function CategoryTree({ nodes, index, selectedId, dirtyIds, onSelect }: Props) {
  const [query, setQuery] = useState("");
  const [expanded, setExpanded] = useState<Set<number>>(() => new Set());
  const [onlyWithoutSet, setOnlyWithoutSet] = useState(false);

  useEffect(() => {
    const selected = selectedId === null ? undefined : index.get(selectedId);
    if (!selected) return;
    const path = ancestorsOf(selected, index);
    setExpanded((prev) => {
      if (path.every((ancestor) => prev.has(ancestor.id))) return prev;
      const next = new Set(prev);
      for (const ancestor of path) next.add(ancestor.id);
      return next;
    });
  }, [selectedId, index]);

  const children = useMemo(() => {
    const map = new Map<number | null, CatalogCategoryNode[]>();
    for (const node of nodes) {
      const list = map.get(node.parent_id) ?? [];
      list.push(node);
      map.set(node.parent_id, list);
    }
    return map;
  }, [nodes]);

  const view = useMemo(
    () => treeView(nodes, index, query, expanded, onlyWithoutSet),
    [nodes, index, query, expanded, onlyWithoutSet],
  );
  const searching = view.visible !== null;

  const toggle = (id: number) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const render = (node: CatalogCategoryNode): React.ReactNode => {
    if (view.visible && !view.visible.has(node.id)) return null;
    const kids = children.get(node.id) ?? [];
    const open = view.open.has(node.id);
    const selected = node.id === selectedId;
    const ready = node.is_leaf ? readiness(node, index) : null;

    return (
      <li key={node.id}>
        <div
          className="flex items-center"
          style={{ paddingLeft: `${(node.depth - 1) * 14}px` }}
        >
          {kids.length > 0 ? (
            <button
              type="button"
              onClick={() => toggle(node.id)}
              disabled={searching}
              aria-expanded={open}
              aria-label={open ? `Свернуть «${node.name}»` : `Раскрыть «${node.name}»`}
              className="flex size-7 shrink-0 items-center justify-center rounded-md text-neutral-400 transition-colors hover:bg-neutral-100 disabled:opacity-40"
            >
              <Icon name={open ? "keyboard_arrow_down" : "chevron_right"} style={{ fontSize: 18 }} />
            </button>
          ) : (
            <span className="size-7 shrink-0" aria-hidden="true" />
          )}

          <button
            type="button"
            onClick={() => onSelect(node.id)}
            aria-current={selected ? "true" : undefined}
            className={`flex min-w-0 flex-1 items-center gap-2 rounded-lg px-2 py-1.5 text-left text-sm transition-colors ${
              selected ? "bg-primary/10 text-primary" : "text-neutral-text hover:bg-neutral-100"
            }`}
          >
            {node.is_leaf ? (
              <ReadyRing ready={ready} />
            ) : (
              <Icon name="category" className="text-neutral-400" style={{ fontSize: 16 }} />
            )}
            <span className={`min-w-0 flex-1 truncate ${node.is_verified ? "" : "italic"}`}>
              {node.name}
            </span>
            {dirtyIds.has(node.id) ? (
              <span
                className="size-1.5 shrink-0 rounded-full bg-amber-500"
                title="Есть несохранённые правки"
              />
            ) : null}
            {node.product_count > 0 ? (
              <span
                className="shrink-0 text-xs tabular-nums text-neutral-text-secondary"
                title={`Товаров в категории: ${num(node.product_count)}`}
              >
                {num(node.product_count)}
              </span>
            ) : null}
          </button>
        </div>

        {kids.length > 0 && open ? <ul>{kids.map(render)}</ul> : null}
      </li>
    );
  };

  const roots = children.get(null) ?? [];

  return (
    <nav aria-label="Категории каталога" className="flex flex-col gap-2">
      <label className="flex items-center gap-2 rounded-lg bg-neutral-100 px-2.5 py-2">
        <Icon name="search" className="text-neutral-400" style={{ fontSize: 18 }} />
        <input
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Найти категорию"
          aria-label="Найти категорию"
          className="min-w-0 flex-1 bg-transparent text-sm outline-none"
        />
      </label>

      <div role="group" aria-label="Какие категории показать" className="flex rounded-lg bg-neutral-100 p-0.5 text-xs font-medium">
        {(
          [
            [false, "Все"],
            [true, "Без набора"],
          ] as const
        ).map(([value, label]) => (
          <button
            key={label}
            type="button"
            aria-pressed={onlyWithoutSet === value}
            onClick={() => setOnlyWithoutSet(value)}
            className={`flex-1 rounded-md px-2 py-1 transition-colors ${
              onlyWithoutSet === value
                ? "bg-white text-neutral-text shadow-sm"
                : "text-neutral-text-secondary hover:text-neutral-text"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {searching && view.visible?.size === 0 ? (
        <p className="px-2 py-3 text-sm text-neutral-text-secondary">
          {onlyWithoutSet && !query ? "У всех категорий с товарами набор задан." : "Ничего не нашлось."}
        </p>
      ) : null}

      <ul className="flex flex-col gap-0.5">{roots.map(render)}</ul>

      <div className="mt-2 flex flex-col gap-1.5 border-t border-neutral-200 pt-3 text-xs leading-relaxed text-neutral-text-secondary">
        <span className="flex items-center gap-2">
          <ReadyRing ready={{ total: 8, filled: 5 }} decorative />
          Сколько характеристик набора уже есть у товаров
        </span>
        <span className="flex items-center gap-2">
          <ReadyRing ready={null} decorative />
          Набор не задан
        </span>
        <span>Число — товаров в категории. Характеристики группы получают все категории внутри неё. Курсивом — категории от импорта, которые никто не подтвердил.</span>
      </div>
    </nav>
  );
}

/** Кольцо готовности категории: доля набора, которая уже есть у товаров. */
function ReadyRing({
  ready,
  decorative = false,
}: {
  ready: { total: number; filled: number } | null;
  decorative?: boolean;
}) {
  const radius = 6.5;
  const length = 2 * Math.PI * radius;
  const title = decorative
    ? undefined
    : ready === null
      ? "Набор характеристик не задан"
      : `У товаров есть ${ready.filled} из ${ready.total} характеристик набора`;
  return (
    <svg viewBox="0 0 18 18" className="size-[18px] shrink-0" aria-hidden={decorative || undefined} role={decorative ? undefined : "img"}>
      {title ? <title>{title}</title> : null}
      {ready === null ? (
        <circle cx="9" cy="9" r={radius} fill="none" stroke="#d1d5db" strokeWidth="1.8" strokeDasharray="2.6 2.6" />
      ) : (
        <>
          <circle cx="9" cy="9" r={radius} fill="none" stroke="#e5e7eb" strokeWidth="2.6" />
          <circle
            cx="9"
            cy="9"
            r={radius}
            fill="none"
            stroke="currentColor"
            className="text-primary"
            strokeWidth="2.6"
            strokeDasharray={`${(length * ready.filled) / ready.total} ${length}`}
            transform="rotate(-90 9 9)"
          />
        </>
      )}
    </svg>
  );
}
