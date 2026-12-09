"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { CategoryTreePicker } from "@/components/CategoryTreePicker";
import { plural } from "@/lib/format";
import { loadCategories, type CategoryOption } from "@/lib/procurement";
import { filterCategories, orderCategories } from "@/lib/procurement-logic";

import { SearchField } from "./ui";

/** Справочник спрашивается на первом открытии: шторка стоит в разметке и закрытой. */
function useCategories(open: boolean, load: () => Promise<CategoryOption[]>) {
  const [categories, setCategories] = useState<CategoryOption[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open || categories) return;
    let stale = false;
    setError(null);
    load().then(
      (list) => {
        if (!stale) setCategories(list);
      },
      (failure: Error) => {
        if (!stale) setError(failure.message);
      },
    );
    return () => {
      stale = true;
    };
  }, [open, categories, load]);

  return { categories, error };
}

/** Список категорий с числом компаний в каждой. */
export function CategoryList({
  open,
  query,
  selectedId,
  disabled = false,
  load = loadCategories,
  showCompanies = true,
  onPick,
}: {
  open: boolean;
  query: string;
  selectedId: number | null;
  disabled?: boolean;
  /** Чей справочник: у компании свой маршрут, дизайнерский ей закрыт. */
  load?: () => Promise<CategoryOption[]>;
  /** «N компаний» нужно дизайнеру; компании это число ни о чём не говорит. */
  showCompanies?: boolean;
  onPick: (category: CategoryOption) => void;
}) {
  const { categories, error } = useCategories(open, load);
  const shown = useMemo(
    () =>
      orderCategories(filterCategories(categories ?? [], query), selectedId),
    [categories, query, selectedId],
  );

  if (error)
    return <p className="text-sm text-neutral-text-secondary">{error}</p>;
  if (!categories)
    return <div className="h-40 animate-pulse rounded-xl bg-gray-100" />;
  if (shown.length === 0) {
    return (
      <p className="text-[13px] text-neutral-text-secondary">
        Такой категории нет
      </p>
    );
  }
  return (
    <CategoryTreePicker
      key={String(open)}
      options={shown}
      searching={Boolean(query.trim())}
      selectedId={selectedId}
      disabled={disabled}
      onPick={onPick}
      renderMeta={(category) =>
        !showCompanies
          ? null
          : category.companies_count > 0
          ? plural(category.companies_count, "компания", "компании", "компаний")
          : "нет компаний"
      }
    />
  );
}

/**
 * Выбор категории заявки. Что делать с выбранным, решает родитель: мастер
 * кладёт её в черновик, страница проекта сразу сохраняет (`busy` на время запроса).
 */
export function CategorySheet({
  open,
  onClose,
  selectedId,
  subtitle,
  busy = false,
  load,
  showCompanies,
  onPick,
}: {
  open: boolean;
  onClose: () => void;
  selectedId: number | null;
  /** Текст заявки: чью категорию выбирают. */
  subtitle?: string;
  busy?: boolean;
  load?: () => Promise<CategoryOption[]>;
  showCompanies?: boolean;
  onPick: (category: CategoryOption) => void;
}) {
  const [query, setQuery] = useState("");
  const results = useRef<HTMLDivElement>(null);
  const buttons = () => Array.from(results.current?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ?? []);
  useEffect(() => {
    if (open) setQuery("");
  }, [open]);

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title="Категория"
      subtitle={subtitle}
      toolbar={
        <SearchField
          value={query}
          onChange={setQuery}
          label="Поиск по категориям"
          autofocus
          onKeyDown={(event) => {
            if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
            event.preventDefault();
            const options = buttons();
            options.at(event.key === "ArrowDown" ? 0 : -1)?.focus();
          }}
          placeholder="Поиск по категориям"
        />
      }
    >
      <div ref={results} onKeyDown={(event) => {
        if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
        const options = buttons();
        const index = options.indexOf(event.target as HTMLButtonElement);
        if (index < 0) return;
        event.preventDefault();
        const offset = event.key === "ArrowDown" ? 1 : -1;
        options[(index + offset + options.length) % options.length]?.focus();
      }}>
      <CategoryList
        open={open}
        query={query}
        selectedId={selectedId}
        disabled={busy}
        load={load}
        showCompanies={showCompanies}
        onPick={onPick}
      />
      </div>
    </BottomSheet>
  );
}
