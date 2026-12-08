"use client";

import { useEffect, useRef, useState } from "react";

import { ProductCard } from "@/components/admin/ProductCard";
import { Pagination } from "@/components/cabinet/Pagination";
import { oneOf, pageParam, useUrlQuery } from "@/components/admin/useUrlQuery";
import { num } from "@/lib/format";
import {
  EMPTY_QUERY,
  searchAllProducts,
  type AdminProductDoc,
  type ProductsQuery,
  type SortOrder,
  type StatusFilter,
} from "@/lib/admin-products";
import { SEARCH_DEBOUNCE_MS } from "@/lib/search-debounce";

/**
 * Все товары площадки — /admin/products.
 *
 * Порт `admin_static/js/admin-all-products.js`. Выдача идёт в Typesense по
 * админскому ключу, тем же способом, что список компаний.
 *
 * Два отличия от оригинала, оба про поведение:
 *
 * * **У каждого запроса есть номер, и применяется только последний.** При
 *   быстром вводе в поиск ответ раннего запроса приходил позже актуального и
 *   перезаписывал его. Та же поправка сделана в `CompaniesClient` и на
 *   `/products`.
 * * **Кнопки страниц не ходят через `window`.** Оригинал рисовал разметку
 *   строкой и вешал `onclick="window.__allProductsGoToPage(…)"`, потому что
 *   иначе обработчик было некуда деть.
 *
 * Скелетон показывается только на первой загрузке: подменять сетку
 * пульсирующими прямоугольниками на каждое переключение фильтра значит мигать
 * экраном там, где данные приедут за сотню миллисекунд.
 */


type ViewState = "loading" | "grid" | "empty-initial" | "empty-filter" | "error";

const STATUS_TABS: { value: StatusFilter; label: string }[] = [
  { value: "all", label: "Все" },
  { value: "published", label: "На витрине" },
  { value: "hidden", label: "Не видны" },
  { value: "disabled", label: "Черновики" },
];

const SORT_BUTTONS: { value: SortOrder; label: string; icon: string }[] = [
  { value: "relevance", label: "Подходящие", icon: "sort" },
  { value: "newest", label: "Новые", icon: "arrow_downward" },
  { value: "oldest", label: "Старые", icon: "arrow_upward" },
];

/** Отбор в адресе: `q`, `status`, `sort`, `page`. Умолчания в адрес не пишутся. */
const CODEC = {
  parse: (params: URLSearchParams): ProductsQuery => ({
    search: params.get("q") ?? "",
    status: oneOf(params, "status", ["all", "published", "hidden", "disabled"] as const),
    sort: oneOf(params, "sort", ["relevance", "newest", "oldest"] as const),
    page: pageParam(params),
  }),
  serialize: (state: ProductsQuery) => ({
    q: state.search,
    status: state.status === "all" ? null : state.status,
    sort: state.sort === "relevance" ? null : state.sort,
    page: state.page > 1 ? state.page : null,
  }),
};

export function ProductsClient() {
  const [query, setQuery] = useUrlQuery(CODEC);
  const [searchText, setSearchText] = useState(query.search);
  const pushedSearch = useRef(query.search);
  useEffect(() => {
    if (query.search !== pushedSearch.current) {
      pushedSearch.current = query.search;
      setSearchText(query.search);
    }
  }, [query.search]);
  const [reloadTick, setReloadTick] = useState(0);
  const [products, setProducts] = useState<AdminProductDoc[]>([]);
  const [found, setFound] = useState(0);
  const [totalPages, setTotalPages] = useState(1);
  const [view, setView] = useState<ViewState>("loading");
  const [busy, setBusy] = useState(false);

  const firstLoad = useRef(true);
  const hasAnyProducts = useRef(false);
  const requestId = useRef(0);

  useEffect(() => {
    const timer = setTimeout(() => {
      const search = searchText.trim();
      pushedSearch.current = search;
      setQuery((prev) => (prev.search === search ? prev : { ...prev, search, page: 1 }));
    }, SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [searchText, setQuery]);

  useEffect(() => {
    const id = ++requestId.current;
    if (firstLoad.current) setView("loading");
    // Не первая загрузка: сетка остаётся на месте и приглушается, а не
    // мигает скелетоном. Раньше смена вкладки полсекунды не показывала ничего.
    setBusy(true);

    void (async () => {
      try {
        const result = await searchAllProducts(query);
        if (id !== requestId.current) return;

        if (result.products.length > 0) hasAnyProducts.current = true;
        else if (query.status === "all" && !query.search && query.page === 1) {
          hasAnyProducts.current = false;
        }

        setProducts(result.products);
        setFound(result.found);
        setTotalPages(result.totalPages);
        setView(
          result.products.length > 0
            ? "grid"
            : !hasAnyProducts.current && query.status === "all" && !query.search
              ? "empty-initial"
              : "empty-filter",
        );
      } catch {
        if (id === requestId.current) setView("error");
      } finally {
        if (id === requestId.current) {
          firstLoad.current = false;
          setBusy(false);
        }
      }
    })();
  }, [query, reloadTick]);

  function goToPage(page: number) {
    if (page < 1 || page > totalPages) return;
    setQuery((prev) => ({ ...prev, page }));
    // Прокручивается <main>, а не окно: сайдбар зафиксирован, страница целиком
    // не двигается.
    const main = document.querySelector("main");
    (main ?? window).scrollTo({ top: 0, behavior: "smooth" });
  }

  return (
    <>
      <div className="rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
        {/* На телефоне каждый ряд фильтров во всю ширину и делится по длине подписей:
            в одну строку вкладки не помещались, и «Черновики» уезжали за
            край экрана. */}
        <div className="flex flex-col items-stretch justify-between gap-3 lg:flex-row lg:items-center">
          <div className="relative w-full lg:max-w-xs">
            <span className="material-symbols-outlined pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-xl text-gray-400">
              search
            </span>
            <input
              type="text"
              value={searchText}
              onChange={(event) => setSearchText(event.target.value)}
              placeholder="Название или артикул"
              aria-label="Поиск по названию или артикулу"
              className="block w-full rounded-lg border-none bg-[#f0f2f4] py-2.5 pl-10 pr-3 text-sm text-gray-900 transition-colors placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary"
            />
          </div>

          <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center">
            <div className="flex gap-1 rounded-lg bg-[#f0f2f4] p-1 sm:items-center">
              {STATUS_TABS.map((tab) => (
                <button
                  key={tab.value}
                  type="button"
                  aria-pressed={query.status === tab.value}
                  onClick={() => setQuery((prev) => ({ ...prev, status: tab.value, page: 1 }))}
                  className={`min-h-10 flex-auto rounded-md px-1.5 py-1.5 text-[13px] leading-tight transition-colors sm:flex-none sm:whitespace-nowrap sm:px-4 sm:py-2 sm:text-sm ${
                    query.status === tab.value
                      ? "bg-white font-semibold text-primary shadow-sm"
                      : "font-medium text-gray-600 hover:text-gray-900"
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            <div className="flex gap-1 rounded-lg bg-[#f0f2f4] p-1 sm:items-center">
              {SORT_BUTTONS.map((button) => (
                <button
                  key={button.value}
                  type="button"
                  aria-pressed={query.sort === button.value}
                  onClick={() => setQuery((prev) => ({ ...prev, sort: button.value, page: 1 }))}
                  className={`flex min-h-10 flex-auto items-center justify-center gap-1 whitespace-nowrap rounded-md px-1.5 py-1.5 text-[13px] transition-colors sm:flex-none sm:px-3 sm:py-2 sm:text-sm ${
                    query.sort === button.value
                      ? "bg-white font-semibold text-primary shadow-sm"
                      : "font-medium text-gray-600 hover:text-gray-900"
                  }`}
                >
                  {/* Стрелки только на широком экране: на телефоне три подписи со
                      значками не помещались в строку. */}
                  <span className="material-symbols-outlined hidden text-base sm:inline">
                    {button.icon}
                  </span>
                  {button.label}
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>

      {view === "grid" ? (
        <div className="text-sm text-neutral-text-secondary">
          Найдено: <span className="font-semibold text-neutral-text">{num(found)}</span> товаров
        </div>
      ) : null}

      {view === "loading" ? (
        <div className="grid grid-cols-2 gap-3 md:gap-6 lg:grid-cols-3 2xl:grid-cols-4">
          {Array.from({ length: 6 }, (_, index) => (
            <div
              key={index}
              className="animate-pulse overflow-hidden rounded-xl border border-gray-100 bg-white shadow-sm"
            >
              <div className="aspect-[4/3] bg-gray-200" />
              <div className="space-y-3 p-2.5 md:p-4">
                <div className="h-4 w-3/4 rounded bg-gray-200" />
                <div className="h-3 w-1/2 rounded bg-gray-200" />
                <div className="flex items-center justify-between pt-2">
                  <div className="h-5 w-1/3 rounded bg-gray-200" />
                  <div className="h-6 w-1/4 rounded-full bg-gray-200" />
                </div>
              </div>
            </div>
          ))}
        </div>
      ) : null}

      {view === "empty-initial" ? (
        <div className="flex flex-col items-center justify-center gap-5 rounded-xl border border-gray-100 bg-white py-20 text-center shadow-sm">
          <span className="flex size-24 items-center justify-center rounded-2xl bg-[#f0f2f4]">
            <span className="material-symbols-outlined text-[52px] text-gray-300">inventory_2</span>
          </span>
          <div className="flex flex-col gap-2">
            <p className="text-xl font-bold text-neutral-text">Товаров пока нет</p>
            <p className="max-w-sm text-sm text-neutral-text-secondary">
              Товары появятся здесь после того, как компании их добавят.
            </p>
          </div>
        </div>
      ) : null}

      {view === "empty-filter" ? (
        <div className="flex flex-col items-center justify-center gap-4 rounded-xl border border-gray-100 bg-white py-16 text-center shadow-sm">
          <span className="material-symbols-outlined text-[52px] text-gray-300">search_off</span>
          <div className="flex flex-col gap-1">
            <p className="font-semibold text-neutral-text">Ничего не найдено</p>
            <p className="text-sm text-neutral-text-secondary">
              Попробуйте изменить запрос или сбросить фильтры.
            </p>
          </div>
          <button
            type="button"
            onClick={() => {
              setSearchText("");
              pushedSearch.current = "";
              setQuery(EMPTY_QUERY);
            }}
            className="text-sm font-semibold text-primary transition-colors hover:text-primary-dark"
          >
            Сбросить фильтры
          </button>
        </div>
      ) : null}

      {view === "error" ? (
        <div className="flex flex-col items-center justify-center gap-4 rounded-xl border border-gray-100 bg-white py-16 text-center shadow-sm">
          <span className="material-symbols-outlined text-5xl text-red-400">error_outline</span>
          <div className="flex flex-col gap-1">
            <p className="font-semibold text-neutral-text">Не удалось загрузить товары</p>
            <p className="text-sm text-neutral-text-secondary">
              Проверьте соединение и попробуйте снова.
            </p>
          </div>
          <button
            type="button"
            onClick={() => setReloadTick((n) => n + 1)}
            className="flex items-center gap-2 text-sm font-semibold text-primary transition-colors hover:text-primary-dark"
          >
            <span className="material-symbols-outlined text-lg">refresh</span>
            Повторить
          </button>
        </div>
      ) : null}

      {view === "grid" ? (
        <>
          <div aria-busy={busy} className={`grid grid-cols-2 gap-3 md:gap-6 lg:grid-cols-3 2xl:grid-cols-4 transition-opacity duration-fast ${busy ? "opacity-60" : ""}`}>
            {products.map((product) => (
              <ProductCard key={String(product.id)} product={product} />
            ))}
          </div>

          <Pagination
            page={query.page}
            totalPages={totalPages}
            onChange={goToPage}
            className="pb-6"
          />
        </>
      ) : null}
    </>
  );
}
