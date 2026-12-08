"use client";

import { useEffect, useMemo, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import type { FlatCategory } from "@/lib/admin-room-categories";
import type { Room } from "@/lib/admin-rooms";
import { plural } from "@/lib/format";

/**
 * Выбор категорий для комнаты.
 *
 * **Отмечают сразу несколько и добавляют одним запросом.** В оригинале каждая
 * категория была отдельным нажатием и отдельным `POST`: набрать комнату из
 * двадцати полок значило двадцать запросов и двадцать мест, где всё могло
 * остановиться на половине. Пакетная ручка существует и проверяет весь набор
 * разом.
 *
 * **Дочерняя категория при уже добавленном родителе гаснет тут же.** Сервер
 * такое отклоняет (`find_blocked_by_ancestor`), потому что товары дочерней и
 * так попадают в комнату по цепочке `category_ids`. Оригинал узнавал об этом
 * отказом 400 после нажатия; здесь причина написана рядом с категорией до него.
 * То же правило действует внутри самого выбора: отметив «Мебель», нельзя
 * отметить «Мебель → Кухни».
 *
 * Поверхность — общая шторка кабинета: поиск стоит в её `toolbar`, то есть вне
 * прокрутки. Дерево категорий длиннее экрана всегда, и уехавший наверх поиск
 * пропадал бы ровно тогда, когда им пользуются.
 */

type Props = {
  open: boolean;
  onClose: () => void;
  room: Room | null;
  flat: FlatCategory[];
  onSubmit: (categoryIds: number[]) => Promise<void>;
  onViewProducts: (categoryId: number, categoryName: string) => void;
};

export function AddCategoriesSheet({
  open,
  onClose,
  room,
  flat,
  onSubmit,
  onViewProducts,
}: Props) {
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [expanded, setExpanded] = useState<Set<number>>(new Set());
  const [saving, setSaving] = useState(false);

  const linked = useMemo(
    () => new Set((room?.categories ?? []).map((category) => category.id)),
    [room],
  );

  const byId = useMemo(() => new Map(flat.map((item) => [item.node.id, item])), [flat]);

  const children = useMemo(() => {
    const map = new Map<number | null, FlatCategory[]>();
    for (const item of flat) {
      const key = item.node.parent_id;
      const list = map.get(key);
      if (list) list.push(item);
      else map.set(key, [item]);
    }
    return map;
  }, [flat]);

  // Открытие начинает выбор заново и раскрывает корни: прошлый набор отметок
  // относился к прошлой комнате.
  useEffect(() => {
    if (!open) return;
    setQuery("");
    setSelected(new Set());
    setExpanded(new Set((children.get(null) ?? []).map((item) => item.node.id)));
  }, [open, room?.id, children]);

  /** Ближайший предок, который уже в комнате или отмечен сейчас. */
  const blockedBy = (item: FlatCategory): string | null => {
    for (let i = item.ancestorIds.length - 1; i >= 0; i -= 1) {
      const id = item.ancestorIds[i];
      if (linked.has(id)) return byId.get(id)?.node.name ?? "родительская категория";
      if (selected.has(id)) return byId.get(id)?.node.name ?? "родительская категория";
    }
    return null;
  };

  const needle = query.trim().toLowerCase();

  /** Узел виден, если совпал сам или совпал кто-то из его детей. */
  const matches = useMemo(() => {
    if (!needle) return null;
    const hit = new Set<number>();
    for (const item of flat) {
      if (
        item.node.name.toLowerCase().includes(needle) ||
        item.path.toLowerCase().includes(needle)
      ) {
        hit.add(item.node.id);
        for (const ancestor of item.ancestorIds) hit.add(ancestor);
      }
    }
    return hit;
  }, [flat, needle]);

  const visibleChildren = (parentId: number | null): FlatCategory[] => {
    const list = children.get(parentId) ?? [];
    if (!matches) return list;
    return list.filter((item) => matches.has(item.node.id));
  };

  const toggle = (id: number) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const submit = async () => {
    if (!selected.size) return;
    setSaving(true);
    try {
      await onSubmit([...selected]);
    } finally {
      setSaving(false);
    }
  };

  const available = flat.filter((item) => !linked.has(item.node.id)).length;
  const roots = visibleChildren(null);

  const renderNode = (item: FlatCategory) => {
    const node = item.node;
    const kids = visibleChildren(node.id);
    const isOpen = needle ? true : expanded.has(node.id);
    const isLinked = linked.has(node.id);
    const blocked = isLinked ? null : blockedBy(item);
    const isSelected = selected.has(node.id);

    return (
      <div key={node.id}>
        <div
          className={`flex items-center gap-2 rounded-lg py-2 pr-2 ${
            isSelected ? "bg-primary/5" : ""
          }`}
          style={{ paddingLeft: `${8 + item.depth * 20}px` }}
        >
          {kids.length ? (
            <button
              type="button"
              onClick={() =>
                setExpanded((prev) => {
                  const next = new Set(prev);
                  if (next.has(node.id)) next.delete(node.id);
                  else next.add(node.id);
                  return next;
                })
              }
              aria-label={isOpen ? "Свернуть" : "Развернуть"}
              className="flex size-6 shrink-0 items-center justify-center rounded text-neutral-text-secondary transition-colors hover:bg-gray-100"
            >
              <span
                className="material-symbols-outlined text-[19px] transition-transform duration-fast ease-settle"
                style={{ transform: isOpen ? "none" : "rotate(-90deg)" }}
              >
                expand_more
              </span>
            </button>
          ) : (
            <span className="size-6 shrink-0" />
          )}

          <span className="flex size-8 shrink-0 items-center justify-center overflow-hidden rounded-md bg-[#f0f2f4]">
            {node.thumbnail_url || node.image_url ? (
              <img
                src={node.thumbnail_url ?? node.image_url ?? ""}
                alt=""
                className="size-full object-cover"
                loading="lazy"
              />
            ) : (
              <span className="material-symbols-outlined text-[17px] text-neutral-text-secondary">
                {node.icon || "category"}
              </span>
            )}
          </span>

          <span className="min-w-0 flex-1">
            <span
              className={`block truncate text-sm font-medium ${
                isLinked || blocked ? "text-neutral-text-secondary" : "text-neutral-text"
              }`}
            >
              {node.name}
            </span>
            <span className="block truncate text-xs text-neutral-text-secondary">
              {blocked
                ? `В комнате уже есть «${blocked}»`
                : node.product_count
                  ? plural(node.product_count, "товар", "товара", "товаров")
                  : "Товаров нет"}
            </span>
          </span>

          <button
            type="button"
            onClick={() => onViewProducts(node.id, node.name)}
            aria-label={`Товары категории ${node.name}`}
            title="Показать товары"
            className="flex size-8 shrink-0 items-center justify-center rounded-lg text-neutral-text-secondary transition-colors hover:bg-primary/10 hover:text-primary"
          >
            <span className="material-symbols-outlined text-[19px]">inventory_2</span>
          </button>

          {isLinked ? (
            <span className="flex shrink-0 items-center gap-1 px-2 text-xs font-medium text-neutral-text-secondary">
              <span className="material-symbols-outlined text-[16px]">check</span>
              Добавлена
            </span>
          ) : (
            <label
              className={`flex shrink-0 items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs font-bold transition-colors ${
                blocked
                  ? "cursor-not-allowed text-neutral-text-secondary opacity-50"
                  : "cursor-pointer bg-primary/10 text-primary hover:bg-primary/20"
              }`}
            >
              <input
                type="checkbox"
                className="size-3.5 accent-primary"
                checked={isSelected}
                disabled={!!blocked || saving}
                onChange={() => toggle(node.id)}
              />
              {isSelected ? "Отмечена" : "Отметить"}
            </label>
          )}
        </div>

        {isOpen && kids.length ? <div>{kids.map(renderNode)}</div> : null}
      </div>
    );
  };

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      dismissible={!saving}
      wide
      title={room ? `Категории в «${room.name}»` : "Категории"}
      subtitle={`Свободных категорий: ${available}`}
      toolbar={
        <div className="flex items-center gap-2">
          <label className="relative min-w-0 flex-1">
            <span className="sr-only">Поиск по категориям</span>
            <span className="material-symbols-outlined pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[19px] text-neutral-text-secondary">
              search
            </span>
            <input
              type="search"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Поиск по категориям"
              className="block h-10 w-full rounded-lg bg-[#f0f2f4] pl-10 pr-3 text-sm text-neutral-text placeholder-neutral-text-secondary focus:bg-white focus:outline-none focus:ring-2 focus:ring-primary"
            />
          </label>
          <button
            type="button"
            onClick={() => setExpanded(new Set(flat.map((item) => item.node.id)))}
            title="Развернуть все"
            aria-label="Развернуть все"
            className="flex size-10 shrink-0 items-center justify-center rounded-lg border border-neutral-border text-neutral-text-secondary transition-colors hover:bg-gray-50"
          >
            <span className="material-symbols-outlined text-[19px]">unfold_more</span>
          </button>
          <button
            type="button"
            onClick={() => setExpanded(new Set())}
            title="Свернуть все"
            aria-label="Свернуть все"
            className="flex size-10 shrink-0 items-center justify-center rounded-lg border border-neutral-border text-neutral-text-secondary transition-colors hover:bg-gray-50"
          >
            <span className="material-symbols-outlined text-[19px]">unfold_less</span>
          </button>
        </div>
      }
      footer={
        <div className="flex items-center gap-2.5">
          <p className="mr-auto text-xs text-neutral-text-secondary">
            {selected.size
              ? plural(selected.size, "категория отмечена", "категории отмечены", "категорий отмечено")
              : "Ничего не отмечено"}
          </p>
          <button
            type="button"
            onClick={onClose}
            disabled={saving}
            className="h-12 rounded-lg border border-[#d1d5db] bg-white px-4 text-[15px] font-bold text-gray-700 transition-colors hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Отмена
          </button>
          <button
            type="button"
            onClick={() => void submit()}
            disabled={saving || !selected.size}
            className="h-12 rounded-lg bg-primary px-5 text-[15px] font-bold text-white transition-colors hover:bg-primary-dark disabled:cursor-not-allowed disabled:opacity-40"
          >
            {saving ? "Добавляем…" : "Добавить в комнату"}
          </button>
        </div>
      }
    >
      {roots.length ? (
        <div className="flex flex-col">{roots.map(renderNode)}</div>
      ) : (
        <p className="px-2 py-10 text-center text-sm text-neutral-text-secondary">
          {needle ? "Ничего не нашлось." : "Категорий в каталоге нет."}
        </p>
      )}
    </BottomSheet>
  );
}
