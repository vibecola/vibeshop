"use client";

import { useEffect, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { ProductCard } from "@/components/admin/ProductCard";
import { plural } from "@/lib/format";
import { searchCategoryProducts } from "@/lib/admin-categories";
import type { AdminProductDoc } from "@/lib/admin-products";
import { SEARCH_DEBOUNCE_MS } from "@/lib/search-debounce";

/**
 * Товары категории: ответ на вопрос «что тут вообще лежит».
 *
 * Спрашивают его перед удалением категории и перед решением по предложению, и
 * ответ обязан включать вложенные подкатегории: у раздела своих товаров обычно
 * нет вовсе. За это отвечает фильтр по `category_ids` в
 * `lib/admin-categories.ts`.
 *
 * Ответ применяется, только если он последний: при быстром вводе выдача раннего
 * запроса приходит позже актуальной. Та же поправка сделана в `CompaniesClient`
 * и на `/products`.
 */


/**
 * Хватает id и названия: шторку открывают и с узла дерева, и с карточки
 * предложения, а предложенная категория приезжает со своей ручки и полным
 * узлом дерева не является.
 */
export type ProductsTarget = { id: number; name: string };

type Props = {
  open: boolean;
  category: ProductsTarget | null;
  onClose: () => void;
};

type State = "loading" | "ready" | "error";

export function CategoryProductsSheet({ open, category, onClose }: Props) {
  const [query, setQuery] = useState("");
  const [products, setProducts] = useState<AdminProductDoc[]>([]);
  const [found, setFound] = useState(0);
  const [state, setState] = useState<State>("loading");
  const [attempt, setAttempt] = useState(0);
  const requestId = useRef(0);

  useEffect(() => {
    if (open) setQuery("");
  }, [open, category]);

  useEffect(() => {
    if (!open || !category) return undefined;
    const timer = setTimeout(() => {
      const id = ++requestId.current;
      setState("loading");
      void searchCategoryProducts(category.id, query.trim())
        .then((result) => {
          if (id !== requestId.current) return;
          if (result.error) {
            setState("error");
            return;
          }
          setProducts(result.products);
          setFound(result.found);
          setState("ready");
        })
        .catch(() => {
          if (id === requestId.current) setState("error");
        });
    }, query ? SEARCH_DEBOUNCE_MS : 0);
    return () => clearTimeout(timer);
  }, [open, category, query, attempt]);

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      wide
      title={category ? `Товары категории «${category.name}»` : "Товары категории"}
      subtitle={
        state === "ready" && found > 0
          ? plural(found, "товар", "товара", "товаров")
          : "Считая вложенные подкатегории"
      }
      toolbar={
        <input
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Название, артикул или компания"
          aria-label="Поиск товара в категории"
          className="h-11 w-full rounded-lg border-none bg-[#f0f2f4] px-4 text-sm text-gray-900 transition-colors placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary"
        />
      }
    >
      {state === "loading" ? (
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4">
          {Array.from({ length: 8 }, (_, index) => (
            <div
              key={index}
              className="animate-pulse overflow-hidden rounded-xl border border-gray-100 bg-white"
            >
              <div className="aspect-[4/3] bg-gray-200" />
              <div className="space-y-2 p-3">
                <div className="h-3 w-3/4 rounded bg-gray-200" />
                <div className="h-3 w-1/2 rounded bg-gray-200" />
              </div>
            </div>
          ))}
        </div>
      ) : null}

      {state === "error" ? (
        <div className="flex flex-col items-center justify-center gap-4 py-16 text-center">
          <span className="material-symbols-outlined text-4xl text-red-400">error_outline</span>
          <div>
            <p className="text-sm font-semibold text-neutral-text">Не удалось загрузить товары</p>
            <p className="mt-1 text-xs text-neutral-text-secondary">
              Проверьте соединение и попробуйте снова.
            </p>
          </div>
          <button
            type="button"
            onClick={() => setAttempt((n) => n + 1)}
            className="flex items-center gap-1.5 text-sm font-semibold text-primary transition-colors hover:text-primary-dark"
          >
            <span className="material-symbols-outlined text-base">refresh</span>
            Повторить
          </button>
        </div>
      ) : null}

      {state === "ready" && products.length === 0 ? (
        <div className="flex flex-col items-center justify-center gap-4 py-16 text-center">
          <span className="flex size-16 items-center justify-center rounded-2xl bg-gray-100">
            <span className="material-symbols-outlined text-4xl text-gray-300">inventory_2</span>
          </span>
          <div>
            <p className="text-sm font-semibold text-neutral-text">Товаров нет</p>
            <p className="mt-1 text-xs text-neutral-text-secondary">
              {query.trim()
                ? "По этому запросу ничего не нашлось."
                : "В этой категории пока пусто."}
            </p>
          </div>
        </div>
      ) : null}

      {state === "ready" && products.length > 0 ? (
        <>
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4">
            {products.map((product) => (
              <ProductCard key={String(product.id)} product={product} dense />
            ))}
          </div>
          {found > products.length ? (
            <p className="mt-4 text-center text-xs text-neutral-text-secondary">
              Показаны первые {products.length}. Уточните запрос, чтобы найти нужный.
            </p>
          ) : null}
        </>
      ) : null}
    </BottomSheet>
  );
}
