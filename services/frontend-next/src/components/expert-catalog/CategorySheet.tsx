"use client";

import { useEffect, useMemo, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { Icon } from "@/components/icons";
import { loadCatalogCategories, type CatalogCategory } from "@/lib/expert-catalog";
import { formatNumber } from "@/lib/products";

/**
 * Выбор категории каталога.
 *
 * В оригинале это был `<select>` с сотней пунктов. Родной список на телефоне
 * открывается барабаном, где видно три строки, и найти в нём «Плитку» среди
 * сотни категорий можно только пролистав их все. Здесь общая шторка кабинета
 * (`BottomSheet`: снизу на телефоне, диалог выше 768px) со строкой отбора и
 * числами товаров.
 *
 * Числа считаны по всему публичному каталогу, а не по текущему поиску, и это
 * видно из подписи шапки. Считать их по выдаче нельзя: фасет по
 * отфильтрованной выборке вернул бы одну выбранную категорию — см.
 * `loadCatalogCategories`.
 *
 * Список грузится при первом открытии, а не вместе со страницей: пока шторку не
 * тронули, эти сто строк никому не нужны, а первую отрисовку каталога они
 * задерживали бы своим запросом.
 */

type Props = {
  open: boolean;
  onClose: () => void;
  value: string;
  onChange: (category: string) => void;
};

export function CategorySheet({ open, onClose, value, onChange }: Props) {
  const [categories, setCategories] = useState<CatalogCategory[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [needle, setNeedle] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!open || categories) return;
    let alive = true;
    setFailed(false);
    loadCatalogCategories()
      .then((list) => {
        if (alive) setCategories(list);
      })
      .catch(() => {
        if (alive) setFailed(true);
      });
    return () => {
      alive = false;
    };
  }, [open, categories, attempt]);

  // Закрыли — строка отбора очищается: вернувшись в шторку за другой
  // категорией, человек видит весь список, а не остаток прошлого поиска.
  useEffect(() => {
    if (!open) setNeedle("");
  }, [open]);

  const shown = useMemo(() => {
    if (!categories) return [];
    const text = needle.trim().toLowerCase();
    if (!text) return categories;
    return categories.filter((row) => row.name.toLowerCase().includes(text));
  }, [categories, needle]);

  function pick(category: string) {
    onChange(category);
    onClose();
  }

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title="Категория"
      subtitle="Числа — сколько товаров во всём каталоге"
    >
      {/* Своих боковых отступов у содержимого нет: их держит сама шторка. */}
      <div className="flex flex-col gap-3">
        {categories && categories.length > 8 ? (
          <div className="relative">
            <div className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3">
              <Icon name="search" className="text-xl text-gray-400" />
            </div>
            <input
              value={needle}
              onChange={(event) => setNeedle(event.target.value)}
              type="search"
              aria-label="Найти категорию"
              placeholder="Название категории"
              className="block h-11 w-full rounded-[10px] border-none bg-[#f0f2f4] pl-10 pr-3 text-sm text-gray-900 placeholder:text-gray-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-primary"
            />
          </div>
        ) : null}

        {failed ? (
          <div className="flex flex-col items-center gap-3 py-10 text-center">
            <Icon name="error" className="text-4xl text-red-400" />
            <p className="text-sm text-neutral-text-secondary">
              Не удалось загрузить категории.
            </p>
            <button
              type="button"
              onClick={() => {
                setFailed(false);
                setAttempt((n) => n + 1);
              }}
              className="inline-flex h-11 items-center gap-2 rounded-xl px-4 text-sm font-bold text-primary"
            >
              <Icon name="refresh" className="text-lg" />
              Повторить
            </button>
          </div>
        ) : null}

        {!categories && !failed ? (
          <div className="flex flex-col gap-2 py-2">
            {[0, 1, 2, 3, 4, 5].map((i) => (
              <div
                key={i}
                className="h-11 animate-pulse rounded-[10px] bg-gray-100"
              />
            ))}
          </div>
        ) : null}

        {categories ? (
          <div className="flex flex-col">
            <Row
              label="Все категории"
              count={null}
              selected={value === ""}
              onClick={() => pick("")}
            />
            {shown.map((row) => (
              <Row
                key={row.name}
                label={row.name}
                count={row.count}
                selected={value === row.name}
                onClick={() => pick(row.name)}
              />
            ))}
            {shown.length === 0 ? (
              <p className="py-8 text-center text-sm text-neutral-text-secondary">
                Такой категории нет.
              </p>
            ) : null}
          </div>
        ) : null}
      </div>
    </BottomSheet>
  );
}

function Row({
  label,
  count,
  selected,
  onClick,
}: {
  label: string;
  count: number | null;
  selected: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={selected}
      className={`flex h-12 items-center gap-3 rounded-[10px] px-3 text-left transition-colors duration-fast ease-out hover:bg-gray-50 ${
        selected ? "bg-primary/[0.08]" : ""
      }`}
    >
      <span
        className={`min-w-0 flex-1 truncate text-[15px] ${
          selected ? "font-bold text-primary" : "text-neutral-text"
        }`}
      >
        {label}
      </span>
      {count !== null ? (
        <span className="shrink-0 text-[13px] tabular-nums text-neutral-text-secondary">
          {formatNumber(count)}
        </span>
      ) : null}
      {/* Галочка, а не только заливка: выбранная строка обязана отличаться не
          одним цветом — на солнце и на чёрно-белом экране цвет пропадает. */}
      <Icon
        name="check"
        className={`shrink-0 text-xl text-primary ${selected ? "" : "invisible"}`}
      />
    </button>
  );
}
