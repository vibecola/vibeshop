"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { Icon } from "@/components/icons";
import {
  fetchFavorites,
  formatPrice,
  PICKER_PAGE_SIZE,
  searchCatalog,
  type PickedProduct,
} from "@/lib/interior-products";
import { buildPageRange } from "@/lib/products";

/**
 * Выбор товаров каталога для интерьера — порт модала `products-modal` из
 * expert-idea.js и idea_edit.html.
 *
 * Модальное окно во весь экран заменено общей шторкой кабинета: на телефоне
 * она выезжает снизу и утягивается пальцем, на широком экране это тот же
 * диалог, что был. Своей рамки, своего затемнения и своего Escape у этого
 * экрана быть не должно — их четыре штуки в кабинете, и разъезжаются они на
 * первой же правке.
 *
 * Два источника, а не один: каталог ищется в Typesense, избранное приходит
 * списком из api-server и фильтруется на клиенте. Избранное здесь потому, что
 * интерьер обычно собирают из того, что уже отобрано, и заставлять человека
 * второй раз искать те же товары поиском значит не заметить эту работу.
 *
 * Отметки живут до закрытия шторки, а привязка происходит по «Добавить»: в
 * оригинале так же. Уже привязанный товар показан отмеченным зелёным и не
 * нажимается: убрать его можно в самой секции, и делать это двумя способами из
 * двух мест значит держать два ответа на вопрос «сколько тут товаров».
 */

type Source = "catalog" | "favorites";
type ViewState = "loading" | "grid" | "empty" | "error";

type Props = {
  open: boolean;
  onClose: () => void;
  /** Уже привязанные: их нельзя выбрать второй раз. */
  linked: PickedProduct[];
  onAdd: (products: PickedProduct[]) => void;
};

export function ProductsSheet({ open, onClose, linked, onAdd }: Props) {
  const [source, setSource] = useState<Source>("catalog");
  const [searchText, setSearchText] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [items, setItems] = useState<PickedProduct[]>([]);
  const [totalPages, setTotalPages] = useState(1);
  const [view, setView] = useState<ViewState>("loading");
  const [selected, setSelected] = useState<Map<number, PickedProduct>>(new Map());

  // Избранное запрашивается один раз за жизнь шторки: список личный и
  // короткий, а перезапрос на каждую букву поиска гонял бы его целиком.
  const favorites = useRef<PickedProduct[] | null>(null);
  const requestId = useRef(0);
  const bodyRef = useRef<HTMLDivElement>(null);
  const [reloadTick, setReloadTick] = useState(0);

  const linkedIds = new Set(linked.map((product) => product.id));

  // Каждое открытие начинается с чистого листа: отметки прошлого раза уже
  // применены или отменены, и показывать их снова значит предлагать добавить
  // то, что человек уже добавил.
  useEffect(() => {
    if (!open) return;
    setSource("catalog");
    setSearchText("");
    setQuery("");
    setPage(1);
    setSelected(new Map());
    setReloadTick((n) => n + 1);
  }, [open]);

  useEffect(() => {
    const timer = setTimeout(() => {
      setQuery((prev) => {
        const next = searchText.trim();
        if (prev === next) return prev;
        setPage(1);
        return next;
      });
    }, 300);
    return () => clearTimeout(timer);
  }, [searchText]);

  const load = useCallback(async () => {
    const id = ++requestId.current;
    setView("loading");
    try {
      let result: { items: PickedProduct[]; total: number };
      if (source === "favorites") {
        if (!favorites.current) favorites.current = await fetchFavorites();
        const needle = query.toLowerCase();
        const filtered = favorites.current.filter(
          (product) =>
            !needle ||
            product.name.toLowerCase().includes(needle) ||
            product.category.toLowerCase().includes(needle),
        );
        const start = (page - 1) * PICKER_PAGE_SIZE;
        result = {
          items: filtered.slice(start, start + PICKER_PAGE_SIZE),
          total: filtered.length,
        };
      } else {
        result = await searchCatalog(query, page);
      }
      // Ответ на устаревший запрос применять нельзя: при быстром вводе он
      // приходит после свежего и перезаписывает правильную выдачу.
      if (id !== requestId.current) return;

      setItems(result.items);
      setTotalPages(Math.max(1, Math.ceil(result.total / PICKER_PAGE_SIZE)));
      setView(result.items.length ? "grid" : "empty");
    } catch {
      if (id !== requestId.current) return;
      setView("error");
    }
  }, [source, query, page]);

  useEffect(() => {
    if (!open) return;
    load();
  }, [open, load, reloadTick]);

  function toggle(product: PickedProduct) {
    if (linkedIds.has(product.id)) return;
    setSelected((prev) => {
      const next = new Map(prev);
      if (next.has(product.id)) next.delete(product.id);
      else next.set(product.id, product);
      return next;
    });
  }

  function apply() {
    const added = [...selected.values()].filter((product) => !linkedIds.has(product.id));
    if (added.length) onAdd(added);
    onClose();
  }

  function goToPage(next: number) {
    if (next < 1 || next > totalPages) return;
    setPage(next);
    bodyRef.current?.closest(".custom-scrollbar")?.scrollTo({ top: 0, behavior: "smooth" });
  }

  const count = selected.size;

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      wide
      title="Добавить товары в интерьер"
      subtitle="Найдите товары в каталоге и отметьте нужные: можно выбрать сразу несколько"
      footer={
        <div className="flex items-center justify-between gap-3">
          <div className="flex min-w-0 items-center gap-2">
            <span className="inline-flex h-6 min-w-6 items-center justify-center rounded-full bg-primary/10 px-2 text-xs font-bold text-primary">
              {count}
            </span>
            <span className="truncate text-sm text-neutral-text-secondary">выбрано</span>
            {count ? (
              <button
                type="button"
                onClick={() => setSelected(new Map())}
                className="ml-1 text-xs font-semibold text-gray-400 transition-colors hover:text-red-500"
              >
                Сбросить
              </button>
            ) : null}
          </div>
          <button
            type="button"
            onClick={apply}
            disabled={count === 0}
            className="flex h-11 items-center gap-2 rounded-lg bg-primary px-5 text-sm font-bold text-white shadow-sm transition-all hover:bg-primary-dark active:scale-95 disabled:cursor-not-allowed disabled:opacity-40 disabled:active:scale-100"
          >
            <Icon name="check" className="text-lg" />
            {count === 0 ? "Добавить" : `Добавить (${count})`}
          </button>
        </div>
      }
    >
      <div ref={bodyRef} className="flex flex-col gap-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
          <div className="relative flex-1">
            <div className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3">
              <Icon name="search" className="text-xl text-gray-400" />
            </div>
            <input
              value={searchText}
              onChange={(event) => setSearchText(event.target.value)}
              type="text"
              autoComplete="off"
              aria-label="Поиск товаров"
              placeholder="Поиск по названию, категории, бренду..."
              className="block w-full rounded-lg border-none bg-[#f0f2f4] py-2.5 pl-10 pr-3 text-sm text-gray-900 transition-all placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary"
            />
          </div>
          <div className="flex items-center gap-1 self-start rounded-lg bg-[#f0f2f4] p-1 sm:self-auto">
            {(
              [
                ["catalog", "Каталог"],
                ["favorites", "Избранное"],
              ] as [Source, string][]
            ).map(([value, label]) => (
              <button
                key={value}
                type="button"
                onClick={() => {
                  if (value === source) return;
                  setSource(value);
                  setPage(1);
                }}
                className={`whitespace-nowrap rounded-md px-4 py-2 text-sm transition-all ${
                  source === value
                    ? "bg-white font-semibold text-primary shadow-sm"
                    : "font-medium text-gray-600 hover:text-gray-900"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        {view === "loading" ? (
          <div className="grid grid-cols-2 gap-4 md:grid-cols-3 lg:grid-cols-4">
            {Array.from({ length: 8 }, (_, i) => (
              <div
                key={i}
                className="animate-pulse overflow-hidden rounded-xl border border-gray-100 bg-white"
              >
                <div className="aspect-[4/3] bg-gray-200" />
                <div className="space-y-2 p-3">
                  <div className="h-3.5 w-3/4 rounded bg-gray-200" />
                  <div className="h-3 w-1/2 rounded bg-gray-200" />
                </div>
              </div>
            ))}
          </div>
        ) : null}

        {view === "empty" ? (
          <div className="flex flex-col items-center justify-center gap-3 py-20 text-center">
            <Icon name="search_off" className="text-5xl text-gray-300" />
            <p className="max-w-xs text-sm text-neutral-text-secondary">
              {source === "favorites" && !query
                ? "В избранном пока нет товаров. Добавьте их из каталога или ищите по всему каталогу на соседней вкладке."
                : "Ничего не найдено. Попробуйте изменить запрос."}
            </p>
          </div>
        ) : null}

        {view === "error" ? (
          <div className="flex flex-col items-center justify-center gap-3 py-20 text-center">
            <Icon name="error" className="text-[44px] text-red-400" />
            <p className="text-sm text-neutral-text-secondary">
              Не удалось загрузить каталог.
            </p>
            <button
              type="button"
              onClick={() => setReloadTick((n) => n + 1)}
              className="flex items-center gap-1.5 text-sm font-semibold text-primary transition-colors hover:text-primary-dark"
            >
              <Icon name="refresh" className="text-lg" />
              Повторить
            </button>
          </div>
        ) : null}

        {view === "grid" ? (
          <>
            <div className="grid grid-cols-2 gap-4 md:grid-cols-3 lg:grid-cols-4">
              {items.map((product) => {
                const already = linkedIds.has(product.id);
                const picked = selected.has(product.id);
                return (
                  <button
                    key={product.id}
                    type="button"
                    onClick={() => toggle(product)}
                    disabled={already}
                    aria-pressed={picked}
                    className={`group relative flex select-none flex-col overflow-hidden rounded-xl border-2 text-left transition-all ${
                      already
                        ? "cursor-default border-green-400/70 opacity-60"
                        : picked
                          ? "border-primary shadow-md ring-2 ring-primary/25"
                          : "border-gray-100 hover:border-primary/40 hover:shadow-md"
                    }`}
                  >
                    <div className="relative aspect-[4/3] w-full overflow-hidden bg-[#f0f2f4]">
                      {product.imageUrl ? (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img
                          src={product.imageUrl}
                          alt={product.name}
                          loading="lazy"
                          className="h-full w-full object-cover"
                        />
                      ) : (
                        <div className="flex h-full w-full items-center justify-center">
                          <Icon name="image" className="text-4xl text-gray-300" />
                        </div>
                      )}
                      <span
                        className={`absolute right-2 top-2 flex size-7 items-center justify-center rounded-full shadow-sm transition-all ${
                          already
                            ? "bg-green-500 text-white"
                            : picked
                              ? "bg-primary text-white"
                              : "border border-gray-300 bg-white/90 text-transparent"
                        }`}
                      >
                        <Icon name="check" className="text-lg" />
                      </span>
                    </div>
                    <div className="flex flex-1 flex-col gap-1 p-3">
                      <p className="line-clamp-2 text-sm font-semibold leading-snug text-neutral-text">
                        {product.name}
                      </p>
                      {product.category ? (
                        <p className="truncate text-xs text-neutral-text-secondary">
                          {product.category}
                        </p>
                      ) : null}
                      <p className="mt-auto pt-1.5 text-sm font-bold text-primary">
                        {formatPrice(product.price)}
                      </p>
                      {already ? (
                        <p className="text-[11px] font-semibold text-green-600">
                          Уже в интерьере
                        </p>
                      ) : null}
                    </div>
                  </button>
                );
              })}
            </div>

            {totalPages > 1 ? (
              <div className="flex justify-center pt-2">
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => goToPage(page - 1)}
                    disabled={page <= 1}
                    aria-label="Предыдущая страница"
                    className="flex size-9 items-center justify-center rounded-lg border border-gray-200 bg-white text-gray-500 transition-colors hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    <Icon name="chevron_left" className="text-xl" />
                  </button>
                  {buildPageRange(page, totalPages, 7).map((item, index) =>
                    item === "..." ? (
                      <span
                        key={`gap-${index}`}
                        className="flex size-9 items-center justify-center text-sm text-gray-400"
                      >
                        …
                      </span>
                    ) : item === page ? (
                      <button
                        key={item}
                        type="button"
                        aria-current="page"
                        className="flex size-9 items-center justify-center rounded-lg bg-primary text-sm font-semibold text-white"
                      >
                        {item}
                      </button>
                    ) : (
                      <button
                        key={item}
                        type="button"
                        onClick={() => goToPage(item)}
                        className="flex size-9 items-center justify-center rounded-lg border border-gray-200 bg-white text-sm text-gray-700 transition-colors hover:bg-gray-50"
                      >
                        {item}
                      </button>
                    ),
                  )}
                  <button
                    type="button"
                    onClick={() => goToPage(page + 1)}
                    disabled={page >= totalPages}
                    aria-label="Следующая страница"
                    className="flex size-9 items-center justify-center rounded-lg border border-gray-200 bg-white text-gray-500 transition-colors hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    <Icon name="chevron_right" className="text-xl" />
                  </button>
                </div>
              </div>
            ) : null}
          </>
        ) : null}
      </div>
    </BottomSheet>
  );
}
