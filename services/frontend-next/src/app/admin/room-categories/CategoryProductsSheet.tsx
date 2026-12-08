"use client";

import { useCallback, useEffect, useState } from "react";

import { ShelfBadge } from "@/components/admin/ProductCard";
import { BottomSheet } from "@/components/cabinet/BottomSheet";
import {
  productHref,
  searchCategoryProducts,
  type CategoryProduct,
} from "@/lib/admin-room-categories";
import { plural } from "@/lib/format";
import { productShelf } from "@/lib/visibility";

/**
 * Что лежит в категории: предпросмотр перед привязкой полки к комнате.
 *
 * Вопрос, на который отвечает эта шторка, один: стоит ли эта категория места в
 * комнате. Список берётся прямо из Typesense админским ключом, потому что
 * списочной ручки у api-server нет, а черновики публичный ключ не показывает.
 *
 * Фильтр по `category_ids` захватывает подкатегории: поле хранит цепочку
 * предков товара, и ответ совпадает с тем, что попадёт в комнату, а не с тем,
 * что лежит ровно на этой полке.
 */

type Props = {
  open: boolean;
  onClose: () => void;
  category: { id: number; name: string } | null;
};

export function CategoryProductsSheet({ open, onClose, category }: Props) {
  const [query, setQuery] = useState("");
  const [items, setItems] = useState<CategoryProduct[]>([]);
  const [total, setTotal] = useState(0);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");

  const categoryId = category?.id ?? null;

  const load = useCallback(
    async (text: string) => {
      if (categoryId === null) return;
      setState("loading");
      try {
        const result = await searchCategoryProducts(categoryId, text);
        setItems(result.items);
        setTotal(result.total);
        setState("ready");
      } catch {
        setState("error");
      }
    },
    [categoryId],
  );

  // Новая категория начинает с пустого поиска: запрос из прошлого открытия
  // относился к другой полке.
  useEffect(() => {
    if (!open) return;
    setQuery("");
  }, [open, categoryId]);

  useEffect(() => {
    if (!open || categoryId === null) return;
    const timer = window.setTimeout(() => void load(query), 250);
    return () => window.clearTimeout(timer);
  }, [open, categoryId, query, load]);

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      wide
      title={category ? `Товары в «${category.name}»` : "Товары"}
      subtitle={
        state === "ready" ? plural(total, "товар", "товара", "товаров") : "Считаем товары"
      }
      toolbar={
        <label className="relative block">
          <span className="sr-only">Поиск по товарам</span>
          <span className="material-symbols-outlined pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[19px] text-neutral-text-secondary">
            search
          </span>
          <input
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Поиск по названию или артикулу"
            className="block h-10 w-full rounded-lg bg-[#f0f2f4] pl-10 pr-3 text-sm text-neutral-text placeholder-neutral-text-secondary focus:bg-white focus:outline-none focus:ring-2 focus:ring-primary"
          />
        </label>
      }
    >
      {state === "loading" ? (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
          {[0, 1, 2, 3, 4, 5, 6, 7].map((card) => (
            <div
              key={card}
              className="overflow-hidden rounded-xl border border-neutral-border bg-white"
            >
              <div className="aspect-[4/3] animate-pulse bg-gray-200" />
              <div className="space-y-2 p-3">
                <div className="h-3 w-24 animate-pulse rounded bg-gray-200" />
                <div className="h-3 w-12 animate-pulse rounded bg-gray-200" />
              </div>
            </div>
          ))}
        </div>
      ) : null}

      {state === "error" ? (
        <div className="flex flex-col items-center gap-3 py-12 text-center">
          <span className="material-symbols-outlined text-[34px] text-neutral-text-secondary">
            cloud_off
          </span>
          <p className="text-sm text-neutral-text">Не удалось получить товары.</p>
          <button
            type="button"
            onClick={() => void load(query)}
            className="inline-flex h-10 items-center gap-2 rounded-lg border border-neutral-border bg-white px-4 text-sm font-bold text-neutral-text transition-colors hover:bg-gray-50"
          >
            <span className="material-symbols-outlined text-[19px]">refresh</span>
            Повторить
          </button>
        </div>
      ) : null}

      {state === "ready" && items.length === 0 ? (
        <p className="py-12 text-center text-sm text-neutral-text-secondary">
          {query.trim() ? "По этому запросу ничего нет." : "В этой категории пока нет товаров."}
        </p>
      ) : null}

      {state === "ready" && items.length > 0 ? (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
          {items.map((product) => (
            <a
              key={String(product.id)}
              href={productHref(product)}
              target="_blank"
              rel="noopener noreferrer"
              className="flex flex-col overflow-hidden rounded-xl border border-neutral-border bg-white transition-shadow hover:shadow-md"
            >
              <div className="relative flex aspect-[4/3] items-center justify-center bg-[#f0f2f4]">
                {product.image_thumbnail ? (
                  <img
                    src={product.image_thumbnail}
                    alt=""
                    className="size-full object-cover"
                    loading="lazy"
                  />
                ) : (
                  <span className="material-symbols-outlined text-[36px] text-neutral-text-secondary">
                    inventory_2
                  </span>
                )}
                <ShelfBadge
                  shelf={productShelf(product)}
                  className="absolute right-2 top-2 px-2 py-0.5 text-xs"
                />
              </div>
              <div className="flex flex-1 flex-col gap-1 p-3">
                <p className="text-xs font-semibold leading-snug text-neutral-text">
                  {product.name || "Без названия"}
                </p>
                {product.sku ? (
                  <p className="text-xs text-neutral-text-secondary">Артикул {product.sku}</p>
                ) : null}
                <div className="mt-auto flex items-center justify-between gap-2 border-t border-neutral-border/60 pt-2">
                  {/*
                    Цена в документе Typesense лежит рублями, а не копейками, —
                    поэтому `money` из lib/format здесь не годится: она делит на
                    сто. `null` означает «цену не указывали», и ноль на этом
                    месте назвал бы товар бесплатным.
                  */}
                  <span className="text-sm font-bold text-neutral-text">
                    {product.price === null || product.price === undefined
                      ? "Цена не указана"
                      : `${product.price.toLocaleString("ru-RU", { maximumFractionDigits: 0 })} ₽`}
                  </span>
                  <span className="material-symbols-outlined text-[15px] text-neutral-text-secondary">
                    open_in_new
                  </span>
                </div>
              </div>
            </a>
          ))}
        </div>
      ) : null}
    </BottomSheet>
  );
}
