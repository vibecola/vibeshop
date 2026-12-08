"use client";

import { useEffect, useMemo, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { Icon } from "@/components/icons/Icon";
import type { CatalogCategory, CategoryNode } from "@/lib/category-mappings";
import {
  sectionConfirmMessage,
  sectionIds,
  sectionLabel,
  shelfCounts,
} from "@/lib/category-placement-logic";
import type { ProductDoc } from "@/lib/products";

/**
 * Выбор нашей категории для одного пути поставщика.
 *
 * Рядом живёт `components/product/CategoryPicker` — и это НЕ вторая копия
 * одного и того же. Тот отвечает на вопрос «какая категория у этого товара»:
 * он поле формы, умеет предложить новую категорию и ходит в общий каталог. Тут
 * вопрос другой: «куда класть всё, что приезжает по этому пути», цели берутся
 * из своей ручки импорта и только проверенные, а предложить новую нельзя.
 * Общая у них рамка — `BottomSheet`, и она общая по-настоящему.
 *
 * Дерево разворачивается списком, а не панелями вбок, как в карточке товара:
 * там ровно три уровня и выбор обязателен, здесь глубина заранее не известна,
 * а человек разбирает очередь и сравнивает соседние ветки глазами.
 *
 * Раздел (категория с подкатегориями) подписан «Раздел, N полок» и выбирается
 * через шаг подтверждения: товары в разделе не лежат ни на одной полке, и
 * человек должен узнать это до сохранения, а не из пустой полки у покупателя.
 */

export type SectionPreview = { waiting: number; suggested: number };

type Props = {
  open: boolean;
  onClose: () => void;
  /** Путь поставщика по частям: для чего выбираем. */
  sourceParts: string[];
  /**
   * До пяти товаров под этим путём, с фото. Без них «Прочее > Разное» не
   * опознать. Грузятся в `MappingQueue` при открытии шторки; пока ответа нет
   * — пустой ряд, шторка не ждёт.
   */
  previews: ProductDoc[];
  tree: CategoryNode[];
  flat: CatalogCategory[];
  /** Что выбрано сейчас. `null` — путь ещё в очереди. */
  currentId: number | null;
  saving: boolean;
  onPick: (categoryId: number) => void;
  /** Вернуть путь в очередь. Не показываем, пока выбора нет. */
  onUnmap: () => void;
  /**
   * Что будет, если положить папку в раздел: сколько товаров ждут раскладки и
   * для скольких есть подсказка. Задан — раздел выбирается через шаг
   * подтверждения. Не задан — раздел выбрать нельзя вовсе: так шторка кладёт
   * один товар, а товару в общем разделе делать нечего.
   */
  sectionPreview?: (sectionId: number) => Promise<SectionPreview | null>;
};

type Confirming = { id: number; path: string; preview: SectionPreview | null };

/** Сколько найденных путей показываем: больше глазами всё равно не разобрать. */
const SEARCH_LIMIT = 60;

export function CategorySheet({
  open,
  onClose,
  sourceParts,
  previews,
  tree,
  flat,
  currentId,
  saving,
  onPick,
  onUnmap,
  sectionPreview,
}: Props) {
  const [search, setSearch] = useState("");
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [confirming, setConfirming] = useState<Confirming | null>(null);

  const sections = useMemo(() => sectionIds(flat), [flat]);
  const shelves = useMemo(() => shelfCounts(flat), [flat]);
  const allowSections = Boolean(sectionPreview);

  // Открылись — раскрываем ветку до выбранной категории и убираем прошлый
  // поиск. Иначе человек, зашедший поправить связку, видит свёрнутый корень и
  // ищет в нём то, что уже выбрано.
  useEffect(() => {
    if (!open) return;
    setSearch("");
    setConfirming(null);
    const path = currentId == null ? null : (flat.find((row) => row.id === currentId)?.path ?? null);
    if (!path) {
      setExpanded(new Set());
      return;
    }
    const parts = path.split(" / ");
    const branch = new Set<string>();
    for (let i = 1; i < parts.length; i += 1) branch.add(parts.slice(0, i).join(" / "));
    setExpanded(branch);
  }, [open, currentId, flat]);

  const query = search.trim().toLowerCase();
  const found = useMemo(() => {
    if (!query) return [];
    return flat
      .filter((row) => row.path.toLowerCase().includes(query))
      .filter((row) => allowSections || !sections.has(row.id))
      .slice(0, SEARCH_LIMIT);
  }, [flat, query, sections, allowSections]);

  function toggle(path: string) {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });
  }

  function choose(categoryId: number) {
    if (!sections.has(categoryId)) {
      onPick(categoryId);
      return;
    }
    if (!sectionPreview) return;
    const path = flat.find((row) => row.id === categoryId)?.path ?? "";
    setConfirming({ id: categoryId, path, preview: null });
    void sectionPreview(categoryId)
      .then((preview) => {
        setConfirming((prev) => (prev && prev.id === categoryId ? { ...prev, preview } : prev));
      })
      .catch(() => undefined);
  }

  // «Выбрать полку внутри»: раскрываем раздел целиком и возвращаем дерево.
  function chooseInside(path: string) {
    const parts = path.split(" / ");
    const branch = new Set<string>();
    for (let i = 1; i <= parts.length; i += 1) branch.add(parts.slice(0, i).join(" / "));
    setExpanded(branch);
    setSearch("");
    setConfirming(null);
  }

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      dismissible={!saving}
      title={currentId == null ? "Куда положить товары" : "Изменить категорию"}
      subtitle={sourceParts.join(" › ")}
      footer={
        currentId == null || confirming ? undefined : (
          <button
            type="button"
            onClick={onUnmap}
            disabled={saving}
            className="inline-flex h-11 w-full items-center justify-center gap-2 rounded-lg border border-neutral-border text-sm font-bold text-rose-700 hover:bg-rose-50 disabled:opacity-40"
          >
            <Icon name="link_off" className="text-lg" />
            Вернуть путь в очередь
          </button>
        )
      }
    >
      {previews.length > 0 && !confirming ? (
        <div className="mb-3">
          <p className="mb-1.5 text-[13px] leading-relaxed text-neutral-text-secondary">
            Например:
          </p>
          <div className="flex gap-2 overflow-x-auto pb-0.5">
            {previews.map((product) => (
              <div key={product.id} className="w-16 shrink-0">
                <div className="size-16 overflow-hidden rounded-lg bg-gray-100">
                  {product.image_thumbnail ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img
                      src={product.image_thumbnail}
                      alt=""
                      loading="lazy"
                      className="size-full object-cover"
                    />
                  ) : null}
                </div>
                <p className="mt-1 line-clamp-2 text-[11px] leading-tight text-neutral-text-secondary">
                  {product.name}
                </p>
              </div>
            ))}
          </div>
        </div>
      ) : null}

      {confirming ? (
        <SectionConfirm
          confirming={confirming}
          saving={saving}
          onConfirm={() => onPick(confirming.id)}
          onInside={() => chooseInside(confirming.path)}
        />
      ) : (
        <>
          <div className="sticky -top-4 z-10 -mx-4 mb-2 bg-white px-4 pb-2 pt-4 md:-top-5 md:-mx-6 md:px-6 md:pt-5">
            <div className="relative">
              <Icon
                name="search"
                className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[19px] text-gray-400"
              />
              <input
                type="text"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="Найти категорию каталога"
                autoComplete="off"
                className="h-11 w-full rounded-lg border border-neutral-border bg-gray-50 pl-10 pr-3 text-sm outline-none focus:border-primary focus:bg-white"
              />
            </div>
          </div>

          {tree.length === 0 ? (
            <p className="py-8 text-center text-sm text-neutral-text-secondary">
              Каталог категорий сейчас недоступен. Попробуйте открыть страницу заново.
            </p>
          ) : query ? (
            found.length === 0 ? (
              <p className="py-8 text-center text-sm text-neutral-text-secondary">
                Ничего не нашлось.
              </p>
            ) : (
              <div>
                {found.map((row) => (
                  <FoundRow
                    key={row.id}
                    path={row.path}
                    note={sections.has(row.id) ? sectionLabel(shelves.get(row.id) ?? 0) : null}
                    selected={row.id === currentId}
                    disabled={saving}
                    onPick={() => choose(row.id)}
                  />
                ))}
              </div>
            )
          ) : (
            <div>
              {tree.map((node) => (
                <Branch
                  key={node.path}
                  node={node}
                  depth={0}
                  expanded={expanded}
                  currentId={currentId}
                  disabled={saving}
                  shelves={shelves}
                  allowSections={allowSections}
                  onToggle={toggle}
                  onPick={choose}
                />
              ))}
            </div>
          )}
        </>
      )}
    </BottomSheet>
  );
}

function SectionConfirm({
  confirming,
  saving,
  onConfirm,
  onInside,
}: {
  confirming: Confirming;
  saving: boolean;
  onConfirm: () => void;
  onInside: () => void;
}) {
  const { preview } = confirming;
  return (
    <div className="flex flex-col gap-3 pt-1">
      <div className="flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50 p-3.5 text-sm leading-relaxed text-amber-900">
        <Icon name="warning" className="mt-0.5 shrink-0 text-lg" />
        <div className="min-w-0">
          <p className="font-bold">Положить в общий раздел?</p>
          <p className="mt-1">
            {sectionConfirmMessage(confirming.path, preview?.waiting ?? null, preview?.suggested ?? null)}
          </p>
        </div>
      </div>
      <button
        type="button"
        onClick={onConfirm}
        disabled={saving}
        className="inline-flex h-11 w-full items-center justify-center gap-2 rounded-lg bg-primary px-4 text-sm font-bold text-white hover:bg-primary/90 disabled:opacity-40"
      >
        <Icon name="inventory_2" className="text-lg" />
        Положить и разложить
      </button>
      <button
        type="button"
        onClick={onInside}
        disabled={saving}
        className="inline-flex h-11 w-full items-center justify-center gap-2 rounded-lg border border-neutral-border text-sm font-bold text-neutral-text hover:bg-gray-50 disabled:opacity-40"
      >
        <Icon name="category" className="text-lg" />
        Выбрать полку внутри
      </button>
    </div>
  );
}

function Branch({
  node,
  depth,
  expanded,
  currentId,
  disabled,
  shelves,
  allowSections,
  onToggle,
  onPick,
}: {
  node: CategoryNode;
  depth: number;
  expanded: Set<string>;
  currentId: number | null;
  disabled: boolean;
  shelves: Map<number, number>;
  allowSections: boolean;
  onToggle: (path: string) => void;
  onPick: (categoryId: number) => void;
}) {
  const hasKids = node.children.length > 0;
  const open = expanded.has(node.path);
  const selected = node.id != null && node.id === currentId;

  return (
    <>
      <div
        className="flex items-center gap-1.5 rounded-lg pr-1 hover:bg-gray-50"
        style={{ paddingLeft: 4 + depth * 16 }}
      >
        <button
          type="button"
          disabled={disabled || (!hasKids && node.id == null)}
          onClick={() => {
            if (hasKids) onToggle(node.path);
            else if (node.id != null) onPick(node.id);
          }}
          className="flex min-w-0 flex-1 items-center gap-1.5 py-2 text-left disabled:opacity-50"
        >
          {/* Значок слева говорит, что произойдёт от нажатия по строке: стрелка
              раскрывает ветку, кружок кладёт товары сюда. Без него полка без
              подкатегорий выглядела заголовком, на который нечего нажимать. */}
          {hasKids ? (
            <Icon
              name={open ? "keyboard_arrow_down" : "chevron_right"}
              className="shrink-0 text-xl text-gray-400"
            />
          ) : node.id != null ? (
            <Icon
              name={selected ? "radio_button_checked" : "radio_button_unchecked"}
              className={`shrink-0 text-lg ${selected ? "text-primary" : "text-gray-300"}`}
            />
          ) : (
            <span className="w-1.5 shrink-0" />
          )}
          <span className="min-w-0">
            <span
              className={
                depth === 0
                  ? "block truncate text-sm font-bold text-neutral-text"
                  : "block truncate text-[13.5px] font-semibold text-gray-800"
              }
            >
              {node.name}
            </span>
            {hasKids && node.id != null ? (
              <span className="block text-[11.5px] font-medium text-neutral-text-secondary">
                {sectionLabel(shelves.get(node.id) ?? 0)}
              </span>
            ) : null}
          </span>
        </button>

        {selected && hasKids ? (
          <Icon name="check_circle" className="shrink-0 text-lg text-primary" />
        ) : !selected && hasKids && node.id != null && allowSections ? (
          // Узел, у которого есть и дети, и своя полка: нажатие раскрывает
          // ветку, поэтому выбрать его самого можно только отдельной кнопкой.
          <button
            type="button"
            disabled={disabled}
            onClick={() => onPick(node.id as number)}
            className="shrink-0 rounded-full border border-neutral-border bg-white px-2.5 py-1 text-[11.5px] font-bold text-primary hover:bg-primary/5 disabled:opacity-40"
          >
            Выбрать
          </button>
        ) : null}
      </div>

      {hasKids && open
        ? node.children.map((child) => (
            <Branch
              key={child.path}
              node={child}
              depth={depth + 1}
              expanded={expanded}
              currentId={currentId}
              disabled={disabled}
              shelves={shelves}
              allowSections={allowSections}
              onToggle={onToggle}
              onPick={onPick}
            />
          ))
        : null}
    </>
  );
}

/** Строка результата поиска: путь целиком, потому что вне дерева его не видно. */
function FoundRow({
  path,
  note,
  selected,
  disabled,
  onPick,
}: {
  path: string;
  note: string | null;
  selected: boolean;
  disabled: boolean;
  onPick: () => void;
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onPick}
      className="flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left hover:bg-gray-50 disabled:opacity-50"
    >
      <Icon
        name={selected ? "radio_button_checked" : "radio_button_unchecked"}
        className={`shrink-0 text-lg ${selected ? "text-primary" : "text-gray-300"}`}
      />
      <span className="min-w-0 flex-1">
        <span className="block text-[13.5px] text-gray-700">{path}</span>
        {note ? <span className="block text-[11.5px] text-neutral-text-secondary">{note}</span> : null}
      </span>
    </button>
  );
}
