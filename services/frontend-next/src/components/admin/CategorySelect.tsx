"use client";

import { useMemo, useState } from "react";

import { descendantIds, pathOf, type AdminCategory } from "@/lib/admin-categories";

/**
 * Выбор места в каталоге: поиск плюс список.
 *
 * Один компонент на четыре места, где спрашивают «куда»: форма категории,
 * одобрение предложения, перенаправление товаров и «создать новую и
 * перенаправить». В Jinja это была фабрика `createCategoryPicker`, и она уже
 * начинала расходиться: у одного вызова список подписывался «Будет создана в»,
 * у другого не подписывался вовсе, а сама подпись врала про одобрение.
 *
 * Пикер товара (`components/product/CategoryPicker`) сюда не годится и наоборот:
 * там три уезжающие вбок панели для телефона и право предложить свою категорию,
 * здесь плоский поиск по всему дереву с исключением собственной ветки. Один и
 * тот же вопрос это только на слух.
 *
 * Список подрезан 80 строками: дерево из двух с лишним сотен узлов целиком
 * никто не читает, а строка поиска стоит прямо над ним.
 */

const MAX_OPTIONS = 80;

type Props = {
  categories: AdminCategory[];
  /** Выбранное. `null` — верхний пункт списка (см. `rootLabel`). */
  value: number | null;
  onChange: (id: number | null) => void;
  /**
   * Ветка, которую нельзя выбрать: сама категория и все её потомки. Иначе
   * категорию можно положить внутрь себя, и сервер ответит отказом о цикле.
   */
  excludeId?: number | null;
  /**
   * Подпись верхнего пункта. `null` — пункта нет вовсе: у перенаправления
   * товаров цель обязана быть категорией.
   */
  rootLabel?: string | null;
  /**
   * Только подтверждённые категории. Сервер иначе откажет: и одобрение, и
   * перенос товаров требуют, чтобы цель была верифицирована.
   */
  verifiedOnly?: boolean;
  /** Подпись под списком: «Будет создана в …». */
  targetHint?: string;
};

export function CategorySelect({
  categories,
  value,
  onChange,
  excludeId = null,
  rootLabel = "Корень каталога",
  verifiedOnly = false,
  targetHint,
}: Props) {
  const [query, setQuery] = useState("");

  const excluded = useMemo(
    () =>
      excludeId === null
        ? new Set<number>()
        : new Set<number>([excludeId, ...descendantIds(categories, excludeId)]),
    [categories, excludeId],
  );

  const options = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return categories
      .filter((c) => !excluded.has(c.id))
      .filter((c) => !verifiedOnly || c.is_verified !== false)
      .filter(
        (c) =>
          !needle ||
          c.name.toLowerCase().includes(needle) ||
          pathOf(categories, c.parent_id).toLowerCase().includes(needle),
      )
      .slice(0, MAX_OPTIONS);
  }, [categories, excluded, query, verifiedOnly]);

  return (
    <div>
      <div className="relative">
        <span className="material-symbols-outlined pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-lg text-gray-400">
          search
        </span>
        <input
          type="text"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Поиск категории"
          aria-label="Поиск категории"
          className="block w-full rounded-lg border-none bg-[#f0f2f4] py-2.5 pl-9 pr-3 text-sm text-gray-900 transition-colors placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary"
        />
      </div>

      <div className="mt-2 max-h-44 overflow-y-auto rounded-lg border border-gray-200 bg-white">
        {rootLabel ? (
          <button
            type="button"
            onClick={() => onChange(null)}
            aria-pressed={value === null}
            className={`flex w-full items-center gap-2 border-b border-gray-50 px-3 py-2 text-left transition-colors ${
              value === null ? "bg-primary/5" : "hover:bg-gray-50"
            }`}
          >
            <span className="material-symbols-outlined shrink-0 text-base text-gray-400">home</span>
            <span className="min-w-0 flex-1 truncate text-sm font-bold text-neutral-text">
              {rootLabel}
            </span>
            {value === null ? (
              <span className="material-symbols-outlined ml-auto shrink-0 text-base text-primary">
                check
              </span>
            ) : null}
          </button>
        ) : null}

        {options.length === 0 && !rootLabel ? (
          <p className="px-3 py-4 text-center text-xs text-gray-400">Ничего не найдено</p>
        ) : null}

        {options.map((category) => {
          const path = pathOf(categories, category.parent_id) || "Корень каталога";
          const selected = value === category.id;
          return (
            <button
              key={category.id}
              type="button"
              onClick={() => onChange(category.id)}
              aria-pressed={selected}
              className={`flex w-full items-center gap-2 border-b border-gray-50 px-3 py-2 text-left transition-colors last:border-b-0 ${
                selected ? "bg-primary/5" : "hover:bg-gray-50"
              }`}
            >
              <span className="truncate text-sm text-neutral-text">{category.name}</span>
              <span className="ml-auto max-w-[40%] shrink-0 truncate text-xs text-gray-400">
                {path}
              </span>
              {selected ? (
                <span className="material-symbols-outlined shrink-0 text-base text-primary">
                  check
                </span>
              ) : null}
            </button>
          );
        })}
      </div>

      {targetHint ? (
        <p className="mt-2 flex items-center gap-1 text-xs text-neutral-text-secondary">
          <span className="material-symbols-outlined text-[14px]">subdirectory_arrow_right</span>
          {targetHint}:{" "}
          <span className="font-semibold text-neutral-text">
            {value === null ? (rootLabel ?? "Не выбрано") : pathOf(categories, value)}
          </span>
        </p>
      ) : null}
    </div>
  );
}
