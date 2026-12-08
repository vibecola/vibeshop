"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { Icon } from "@/components/icons";
import {
  CATALOG_PAGE_SIZE,
  knownFavoriteIds,
  loadFavoriteIds,
  pluralProducts,
} from "@/lib/expert-catalog";
import { searchCatalog, type PickedProduct } from "@/lib/interior-products";
import { formatNumber } from "@/lib/products";

import { CatalogCard } from "./CatalogCard";
import { CategorySheet } from "./CategorySheet";
import { EmptyState, SkeletonTile } from "./states";
import { PageColumn } from "@/components/cabinet/PageColumn";
import { StickyListBar } from "@/components/cabinet/StickyListBar";
import { ScrollTopButton } from "@/components/cabinet/ScrollTopButton";

/**
 * Каталог товаров специалиста — порт клиентской части `static/js/catalog.js`.
 *
 * Что перенесено как есть: публичный ключ поиска, фильтр `is_public:true`,
 * пресеты Typesense с тремя отступлениями на неготовый индекс (всё это живёт в
 * `searchCatalog`), пауза 300 мс после ввода, категории фасетом и отметки
 * избранного, приезжающие вместе с первой выдачей.
 *
 * Что изменено, и почему.
 *
 * **Лента вместо страниц.** Оригинал рисовал семь кнопок пагинации по 40px, а
 * на 390 пикселях ширины по ним попадают мимо. Причина та же, что на
 * `/products`: на телефоне «дальше» — это прокрутка. Номер страницы остался
 * курсором, ответ дописывается к списку, а следующая порция просится за два
 * экрана до конца. Просит её слушатель прокрутки, а не `IntersectionObserver` за
 * меткой: наблюдатель сообщает о пересечении границы, и вход метки в зону во
 * время загрузки предыдущей порции молча съедался бы проверкой `busy` — лента
 * вставала до тех пор, пока человек не прокрутит вверх и обратно.
 *
 * **У каждого запроса номер, и применяется только последний.** Ванильная версия
 * этого не делала: при быстром вводе ответ раннего запроса приходил позже и
 * перезаписывал актуальный. С лентой цена ошибки выше — чужая страница не
 * заменила бы список, а дописалась бы в него.
 *
 * **Скелетон только на первой загрузке.** Дальше сетка остаётся на месте:
 * подменять её пульсирующими прямоугольниками на каждую букву в поиске значит
 * мигать экраном там, где данные приедут за сотню миллисекунд.
 *
 * **Категория выбирается в шторке, а не родным `<select>`.** Барабан на
 * телефоне показывает три строки из сотни — см. `CategorySheet`.
 *
 * Чего экран не умеет: вернуть прокрутку вглубь ленты. `useScrollMemory` помнит
 * положение по адресу, но после возврата лента состоит из одной первой порции,
 * и возвращать прокрутку некуда. Общая беда с `/products`, чинится памятью о
 * числе загруженных порций.
 */

/** За сколько до конца ленты просить следующую порцию — в высотах экрана. */
const PREFETCH_SCREENS = 2;

/** Зона у конца ленты, где плавающая кнопка «наверх» прячется. */
const BOTTOM_ZONE = 200;

type ViewState = "loading" | "grid" | "empty" | "error";

type Query = { search: string; category: string; page: number };

const EMPTY_QUERY: Query = { search: "", category: "", page: 1 };

export function CatalogClient() {
  const [query, setQuery] = useState<Query>(EMPTY_QUERY);
  const [searchText, setSearchText] = useState("");
  const [products, setProducts] = useState<PickedProduct[]>([]);
  const [found, setFound] = useState(0);
  const [view, setView] = useState<ViewState>("loading");
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreFailed, setMoreFailed] = useState(false);
  const [scrolled, setScrolled] = useState(false);
  const [atBottom, setAtBottom] = useState(false);
  const [sheetOpen, setSheetOpen] = useState(false);
  // Набор отметок избранного. Копия модульного набора в состоянии нужна ради
  // перерисовки: сам набор живёт в `lib/expert-catalog` и переживает переход в
  // карточку товара и обратно.
  const [favorites, setFavorites] = useState<Set<number>>(
    () => knownFavoriteIds() ?? new Set(),
  );

  const firstLoad = useRef(true);
  const requestId = useRef(0);
  const busy = useRef(false);
  const pendingPage = useRef(false);
  const nearEnd = useRef<() => void>(() => {});
  const searchInput = useRef<HTMLInputElement>(null);
  const mainRef = useRef<HTMLElement | null>(null);

  // Отметки избранного не задерживают выдачу: каталог обязан открываться и
  // тогда, когда ручка избранного молчит, — просто с пустыми сердцами.
  useEffect(() => {
    let alive = true;
    loadFavoriteIds()
      .then((ids) => {
        if (alive) setFavorites(new Set(ids));
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, []);

  const runSearch = useCallback(async (current: Query) => {
    const id = ++requestId.current;
    const append = current.page > 1;
    busy.current = true;
    pendingPage.current = false;
    if (append) {
      setLoadingMore(true);
      setMoreFailed(false);
    } else if (firstLoad.current) {
      setView("loading");
    }

    try {
      const page = await searchCatalog(current.search, current.page, {
        category: current.category || undefined,
        perPage: CATALOG_PAGE_SIZE,
      });
      if (id !== requestId.current) return;

      setProducts((prev) => (append ? [...prev, ...page.items] : page.items));
      setFound(page.total);
      // Пустая страница в конце ленты — не пустая выдача: экран состояния на
      // месте уже показанных плиток был бы прямой ложью.
      if (!append) setView(page.items.length ? "grid" : "empty");
      firstLoad.current = false;
    } catch {
      if (id !== requestId.current) return;
      // Упавшая дозагрузка не уносит показанные плитки: экран ошибки на их
      // месте стёр бы то, что человек уже пролистал.
      if (append) setMoreFailed(true);
      else setView("error");
    } finally {
      if (id === requestId.current) {
        busy.current = false;
        setLoadingMore(false);
      }
    }
  }, []);

  useEffect(() => {
    runSearch(query);
  }, [query, runSearch]);

  // Пауза после ввода — 300 мс, та же, что в оригинале.
  useEffect(() => {
    const timer = setTimeout(() => {
      setQuery((prev) =>
        prev.search === searchText.trim()
          ? prev
          : { ...prev, search: searchText.trim(), page: 1 },
      );
    }, 300);
    return () => clearTimeout(timer);
  }, [searchText]);

  // Прокручивается `<main>` оболочки кабинета, а не окно: слушатель на `window`
  // не сработал бы здесь ни разу.
  useEffect(() => {
    const main = document.querySelector("main");
    if (!main) return;
    mainRef.current = main;
    let frame = 0;
    const onScroll = () => {
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        const remaining = main.scrollHeight - main.scrollTop - main.clientHeight;
        setAtBottom(remaining < BOTTOM_ZONE);
        if (remaining < main.clientHeight * PREFETCH_SCREENS) nearEnd.current();
      });
    };
    main.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
    return () => {
      main.removeEventListener("scroll", onScroll);
      if (frame) cancelAnimationFrame(frame);
    };
    // Пересчитываем и когда лента выросла: «докрутили до низа» зависит от
    // высоты содержимого, а она меняется без единого события прокрутки.
  }, [products.length]);

  const scrollToTop = useCallback((smooth = true) => {
    const main = mainRef.current ?? document.querySelector("main");
    const options: ScrollToOptions = { top: 0, behavior: smooth ? "smooth" : "auto" };
    if (main) main.scrollTo(options);
    else window.scrollTo(options);
  }, []);

  const hasMore = view === "grid" && products.length < found;

  const loadMore = useCallback(() => {
    // `pendingPage` закрывает гонку двух кадров подряд: между вызовом и стартом
    // запроса, который поднимет `busy`, проходит ещё один рендер, и без флага
    // номер страницы успевал вырасти дважды — порция при этом молча терялась.
    if (busy.current || pendingPage.current || moreFailed) return;
    pendingPage.current = true;
    setQuery((prev) => ({ ...prev, page: prev.page + 1 }));
  }, [moreFailed]);

  // Проверка живёт в ref, а не в зависимостях слушателя: иначе он
  // переподписывался бы на каждый ответ поиска.
  useEffect(() => {
    nearEnd.current = () => {
      if (hasMore && !moreFailed) loadMore();
    };
  }, [hasMore, moreFailed, loadMore]);

  // Правка фильтров начинает ленту заново — и с её начала. Остаться на прежней
  // глубине значило бы приземлиться в середину выдачи, которой человек не видел.
  const patchQuery = useCallback(
    (patch: Partial<Query>) => {
      setQuery((prev) => ({ ...prev, ...patch, page: 1 }));
      scrollToTop(false);
    },
    [scrollToTop],
  );

  const resetAll = useCallback(() => {
    setSearchText("");
    setQuery(EMPTY_QUERY);
    scrollToTop(false);
  }, [scrollToTop]);

  const markFavorite = useCallback((productId: number, next: boolean) => {
    setFavorites((prev) => {
      const copy = new Set(prev);
      if (next) copy.add(productId);
      else copy.delete(productId);
      return copy;
    });
  }, []);

  const filtered = Boolean(query.search || query.category);

  return (
    <>
      <PageColumn bleed topBar gap={false}>
        <div className="flex flex-col gap-3 px-4 pt-3 md:gap-4 md:px-0 md:pt-6">
          <div className="flex items-baseline justify-between gap-3 md:items-center">
            <div className="min-w-0">
              <h1 className="text-2xl font-bold leading-7 tracking-tight text-neutral-text md:text-4xl">
                Каталог товаров
              </h1>
              <p className="mt-0.5 hidden text-sm text-neutral-text-secondary md:block">
                Мебель, отделка, освещение и декор для ваших проектов. Добавляйте
                нужное в избранное.
              </p>
            </div>
            {view === "grid" ? (
              <span className="shrink-0 whitespace-nowrap text-[13px] text-neutral-text-secondary md:hidden">
                {formatNumber(found)} {pluralProducts(found)}
              </span>
            ) : null}
          </div>

          {view !== "error" ? (
            <div className="relative md:max-w-md">
              <div className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3">
                <Icon name="search" className="text-xl text-gray-400" />
              </div>
              <input
                ref={searchInput}
                value={searchText}
                onChange={(event) => setSearchText(event.target.value)}
                type="search"
                aria-label="Поиск по каталогу"
                placeholder="Поиск по названию"
                className="block h-11 w-full rounded-[10px] border-none bg-[#f0f2f4] pl-10 pr-3 text-sm text-gray-900 placeholder:text-gray-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-primary"
              />
            </div>
          ) : null}
        </div>

        {view !== "error" ? (
          // Одна полоса на оба состояния: пока экран не прокручен, это обычный
          // ряд под поиском; уехал заголовок — она же липнет к верху, получает
          // фон и отращивает кнопку возврата к поиску. Двумя полосами это
          // разъехалось бы на первой же правке отступа.
          <StickyListBar
            onSearch={() => {
              scrollToTop();
              searchInput.current?.focus();
            }}
            onStuckChange={setScrolled}
          >
            <button
              type="button"
              onClick={() => setSheetOpen(true)}
              className={`flex h-11 min-w-0 items-center gap-2 rounded-[10px] px-3.5 text-sm font-bold transition-colors md:h-10 ${
                query.category
                  ? "bg-primary/[0.10] text-primary"
                  : "bg-[#f0f2f4] text-neutral-text hover:bg-primary/10 hover:text-primary"
              }`}
            >
              <Icon
                name="category"
                className={`shrink-0 text-xl ${
                  query.category ? "text-primary" : "text-neutral-text-secondary"
                }`}
              />
              <span className="max-w-[46vw] truncate md:max-w-[240px]">
                {query.category || "Все категории"}
              </span>
              <Icon name="keyboard_arrow_down" className="shrink-0 text-lg opacity-60" />
            </button>

            {query.category ? (
              <button
                type="button"
                onClick={() => patchQuery({ category: "" })}
                aria-label="Снять категорию"
                className="flex size-11 shrink-0 items-center justify-center rounded-[10px] text-neutral-text-secondary transition-colors hover:bg-gray-100 hover:text-neutral-text md:size-10"
              >
                <Icon name="close" className="text-xl" />
              </button>
            ) : null}

            {view === "grid" ? (
              <span className="ml-auto hidden shrink-0 whitespace-nowrap text-sm text-neutral-text-secondary md:inline">
                {formatNumber(found)} {pluralProducts(found)}
              </span>
            ) : null}
          </StickyListBar>
        ) : null}

        {view === "loading" ? (
          <div className="grid grid-cols-2 gap-3 px-4 pt-3 md:grid-cols-3 md:gap-6 md:px-0 md:pt-6">
            {[0, 1, 2, 3, 4, 5].map((i) => (
              <SkeletonTile key={i} />
            ))}
          </div>
        ) : null}

        {view === "empty" ? (
          <EmptyState
            icon="search_off"
            title="Ничего не нашлось"
            text={
              filtered
                ? "Под эти условия не подошёл ни один товар. Измените запрос или снимите категорию."
                : "В каталоге пока нет опубликованных товаров. Загляните позже."
            }
          >
            {filtered ? (
              <button
                type="button"
                onClick={resetAll}
                className="inline-flex h-12 items-center justify-center rounded-xl px-4 text-[15px] font-bold text-primary transition-colors hover:text-primary-dark"
              >
                Сбросить фильтры
              </button>
            ) : null}
          </EmptyState>
        ) : null}

        {view === "error" ? (
          <EmptyState
            icon="error"
            iconClass="text-red-500"
            title="Не удалось загрузить каталог"
            text="Проверьте соединение и попробуйте снова."
          >
            <button
              type="button"
              onClick={() => runSearch(query)}
              className="inline-flex h-12 items-center justify-center gap-2 rounded-xl px-4 text-[15px] font-bold text-primary transition-colors hover:text-primary-dark"
            >
              <Icon name="refresh" className="text-xl" />
              Повторить
            </button>
          </EmptyState>
        ) : null}

        {view === "grid" ? (
          <>
            <div className="grid grid-cols-2 gap-3 px-4 pt-3 md:grid-cols-3 md:gap-6 md:px-0 md:pt-6">
              {products.map((product) => (
                <CatalogCard
                  key={product.id}
                  product={product}
                  favorite={favorites.has(product.id)}
                  onFavoriteChange={(next) => markFavorite(product.id, next)}
                />
              ))}
              {/* Догружаются плитки-скелетоны, а не спиннер: они держат высоту,
                  поэтому лента не дёргается под пальцем. */}
              {loadingMore ? [0, 1].map((i) => <SkeletonTile key={`more-${i}`} />) : null}
            </div>

            {moreFailed ? (
              <div className="flex flex-col items-center gap-2 px-4 pt-6 text-center">
                <p className="text-[13px] text-neutral-text-secondary">
                  Не удалось догрузить товары.
                </p>
                <button
                  type="button"
                  onClick={() => {
                    setMoreFailed(false);
                    runSearch(query);
                  }}
                  className="inline-flex h-11 items-center gap-2 rounded-xl bg-[#f0f2f4] px-4 text-sm font-bold text-primary transition-colors hover:bg-gray-200"
                >
                  <Icon name="refresh" className="text-lg" />
                  Повторить
                </button>
              </div>
            ) : null}

            {/* У бесконечной ленты обязателен конец: без этой строки человек не
                знает, кончился каталог или отвалилась загрузка. */}
            {!hasMore && !moreFailed && found > 0 ? (
              <div className="px-4 pb-2 pt-6 text-center md:px-0">
                <div className="mx-auto mb-3.5 h-px max-w-[220px] bg-gray-200" />
                <p className="text-[13px] text-neutral-text-secondary">
                  Показаны все {formatNumber(found)} {pluralProducts(found)}
                </p>
                {products.length > 8 ? (
                  <button
                    type="button"
                    onClick={() => scrollToTop()}
                    className="mt-3 inline-flex h-11 items-center gap-1.5 rounded-xl bg-[#f0f2f4] px-4 text-sm font-bold text-primary transition-colors hover:bg-gray-200"
                  >
                    <Icon name="arrow_upward" className="text-lg" />В начало
                  </button>
                ) : null}
              </div>
            ) : null}
          </>
        ) : null}
      </PageColumn>

      {/* Поправка `--vv-bottom` и место панели `--nav-bar-space` — те же, что
          у самой нижней панели: разойдясь в измерении низа, кнопка и панель
          разъедутся на экране ровно на высоту спрятанной строки браузера. */}
      <ScrollTopButton
        shown={scrolled && view === "grid" && !(atBottom && !hasMore)}
        onClick={() => scrollToTop()}
      />

      <CategorySheet
        open={sheetOpen}
        onClose={() => setSheetOpen(false)}
        value={query.category}
        onChange={(category) => patchQuery({ category })}
      />
    </>
  );
}
