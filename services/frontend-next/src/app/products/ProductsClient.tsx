"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  cabinetProductScope,
  productHref,
  type ProductScope,
} from "@/lib/product-scope";
import {
  countActiveFilters,
  EMPTY_QUERY,
  formatNumber,
  formatPrice,
  labelForField,
  loadAttrLabels,
  PAGE_SIZE,
  searchCompanyProducts,
  SORT_OPTIONS,
  type ProductDoc,
  type ProductsQuery,
  type StatusCounts,
  type StatusFilter,
} from "@/lib/products";
import type { FacetCount } from "@/lib/typesense";
import type { HiddenReason } from "@/lib/visibility";
import { Icon } from "@/components/icons/Icon";
import { FiltersDrawer } from "./FiltersDrawer";
import { ProductCard } from "./ProductCard";
import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { HiddenNotice } from "@/components/cabinet/HiddenNotice";
import { setCompanyPublished } from "@/lib/company-profile";
import { ProfilePublishBar, type PublishBarState } from "./ProfilePublishBar";
import { StickyListBar } from "@/components/cabinet/StickyListBar";
import { PageColumn } from "@/components/cabinet/PageColumn";
import { Pagination } from "@/components/cabinet/Pagination";
import { usePhone } from "@/components/cabinet/usePhone";
import {
  SelectionAction,
  SelectionBar,
  bulkSummary,
  useSelection,
} from "@/components/cabinet/SelectionBar";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { FormSelect } from "@/components/ui/FormSelect";
import { useToast } from "@/components/ui/Toast";
import { deleteProduct, updateProduct } from "@/lib/product";
import { tablistKeyDown } from "@/components/cabinet/tablist";
import { ScrollTopButton } from "@/components/cabinet/ScrollTopButton";

/**
 * Список товаров компании — порт клиентской части products.js, перерисованный
 * под телефон по макетам из канвы.
 *
 * Три решения, из-за которых экран устроен именно так.
 *
 * **Лента на телефоне, страницы на широком экране.** Семь кнопок пагинации по
 * 40px на 390px ширины нажимались мимо, а на телефоне «дальше» — это
 * прокрутка, а не выбор номера. Там `query.page` — курсор ленты: ответ
 * дописывается к списку, а не заменяет его. Порцию просит сама прокрутка, когда
 * до конца ленты остаётся меньше двух экранов.
 *
 * На широком экране лента мешала: до середины каталога из тысячи товаров не
 * докрутить, а карточка товара открывается полной навигацией, и «назад»
 * начинал ленту заново. Поэтому там номера страниц (`Pagination`), ответ
 * заменяет список, а номер уходит в адрес `?page=`. Разводит это `usePhone`,
 * а не медиазапрос: у ленты и у страниц разное поведение запроса, а не вид.
 *
 * Просила её раньше метка в конце сетки под `IntersectionObserver`, и это
 * ошибка, из-за которой лента вставала. Наблюдатель сообщает о пересечении
 * границы, а не о каждом кадре: если метка вошла в зону, пока грузилась
 * предыдущая порция, вызов молча выходил по `busy`, а повторить было нечему —
 * новый наблюдатель создаётся только когда лента выросла. На быстром
 * пролистывании лента замирала до тех пор, пока человек не прокрутит вверх и
 * обратно. Слушатель прокрутки от этого свободен по устройству: не сработало
 * сейчас — сработает на следующем кадре движения пальца.
 *
 * **У каждого запроса номер, и применяется только последний.** Ванильная
 * версия этого не делала, и при быстром вводе в поиск ответ от более раннего
 * запроса мог прийти позже и перезаписать актуальный. С лентой цена ошибки
 * выросла: чужая страница не заменила бы список, а дописалась бы в него.
 *
 * **Скелетон только на первой загрузке.** Дальше сетка остаётся на месте:
 * подменять её пульсирующими прямоугольниками на каждый чих фильтра значит
 * терять позицию прокрутки и мигать экраном там, где данные приедут за сотню
 * миллисекунд.
 *
 * Чего экран пока не умеет: вернуть прокрутку вглубь ленты. `useScrollMemory`
 * в `CabinetChrome` помнит положение по адресу страницы, но лента после
 * возврата состоит из одной первой страницы выдачи, и возвращать прокрутку
 * некуда — хук честно сдаётся и оставляет человека наверху. Чтобы это
 * починить, надо помнить ещё и число загруженных страниц и догружать их до
 * восстановления.
 */

/**
 * За сколько до конца ленты просить следующую порцию — в высотах экрана.
 *
 * Не в пикселях: на телефоне и на широком мониторе одно и то же число значит
 * разное расстояние, а смысл один — успеть сходить за порцией, пока человек
 * долистывает показанное. Два экрана это примерно половина порции в две
 * колонки, то есть новая партия просится с середины предыдущей.
 */
const PREFETCH_SCREENS = 2;

/**
 * Зона у конца ленты, где плавающая кнопка «наверх» прячется.
 *
 * В конце ленты стоит обычная кнопка «В начало», и две кнопки с одним и тем же
 * действием на одном экране — это уже вопрос «а они разные?». Побеждает
 * обычная: у неё есть подпись.
 */
const BOTTOM_ZONE = 200;

type ViewState = "loading" | "grid" | "empty-initial" | "empty-filter" | "error";

type Props = {
  /** Запрос из адреса страницы — `initialProductsQuery`. */
  initialQuery: ProductsQuery;
  /**
   * Почему покупатели не видят ни одного товара компании
   * (`companyHiddenReasons`). Пусто — компания витрину не закрывает. Непусто —
   * баннер с причинами над списком и «Не виден покупателям» на каждой
   * опубликованной плитке: так и есть, и плитка без плашки соврала бы.
   */
  hiddenReasons: HiddenReason[];
  /** Заголовок баннера: у кабинета «ваши товары», у админки — товары компании. */
  hiddenTitle?: string;
  /**
   * Чей список: адреса ссылок и область ключа поиска. По умолчанию кабинет
   * компании. Админка открывает этот же экран про конкретную компанию — второй
   * список товаров разошёлся бы с этим на первой же правке фильтров.
   */
  scope?: ProductScope;
  /** Крошки админки над заголовком. В кабинете их нет: раздел один. */
  breadcrumbs?: React.ReactNode;
  title?: string;
  intro?: string;
  /** Кнопки рядом с «Добавить товар» на широком экране. */
  actions?: React.ReactNode;
};

export function ProductsClient({
  initialQuery,
  hiddenReasons,
  hiddenTitle = "Покупатели пока не видят ваши товары",
  scope: scopeProp,
  breadcrumbs,
  title = "Товары",
  intro = "Все товары вашей компании. Здесь видно, какие из них уже видят покупатели.",
  actions,
}: Props) {
  // Область запоминается: без этого каждый рендер давал бы новый объект,
  // `runSearch` пересоздавался бы вместе с ним, а эффект поиска зависит от
  // `runSearch` — то есть поиск уходил бы на сервер по кругу.
  const scope = useMemo(() => scopeProp ?? cabinetProductScope(), [scopeProp]);
  const [query, setQuery] = useState<ProductsQuery>(initialQuery);
  const [searchText, setSearchText] = useState("");
  const [products, setProducts] = useState<ProductDoc[]>([]);
  const [found, setFound] = useState(0);
  const [statusCounts, setStatusCounts] = useState<StatusCounts | null>(null);
  const [facetCounts, setFacetCounts] = useState<FacetCount[]>([]);
  const [attrLabels, setAttrLabels] = useState<Record<string, string>>({});
  const [priceStats, setPriceStats] = useState<{ min: number; max: number } | null>(
    null,
  );
  const [view, setView] = useState<ViewState>("loading");
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreFailed, setMoreFailed] = useState(false);
  const [scrolled, setScrolled] = useState(false);
  const [atBottom, setAtBottom] = useState(false);

  const firstLoad = useRef(true);
  const hasAnyProducts = useRef(false);
  const requestId = useRef(0);
  const busy = useRef(false);
  const pendingPage = useRef(false);
  // Дозагрузку просит слушатель прокрутки; сюда кладётся актуальная проверка.
  const nearEnd = useRef<() => void>(() => {});
  const searchInput = useRef<HTMLInputElement>(null);
  const mainRef = useRef<HTMLElement | null>(null);
  // Сменилась страница или фильтр при уже показанной сетке: она остаётся на
  // месте и приглушается, а не мигает скелетоном.
  const [pageLoading, setPageLoading] = useState(false);
  /*
   * Скрытый профиль кабинет публикует прямо отсюда (строка статуса, вариант А
   * в Products.dc.html). Админке своя строка не нужна: у неё есть профиль
   * компании, а ссылка из `HiddenNotice` ведёт туда.
   */
  const ownProfileBar = !scopeProp && hiddenReasons.includes("company_hidden");
  const [publishBar, setPublishBar] = useState<PublishBarState>("hidden");
  const [publishBusy, setPublishBusy] = useState(false);
  const [returnedCount, setReturnedCount] = useState<number | null>(null);
  const profileLive = ownProfileBar && publishBar !== "hidden";
  const liveReasons = useMemo(
    () => (profileLive ? hiddenReasons.filter((reason) => reason !== "company_hidden") : hiddenReasons),
    [profileLive, hiddenReasons],
  );
  const noticeReasons = ownProfileBar ? liveReasons.filter((reason) => reason !== "company_hidden") : liveReasons;
  const shelfBlocked = liveReasons.length > 0;

  /**
   * Массовые действия: выбрать плитки и разом опубликовать, снять с витрины
   * или удалить. Ручки у сервера штучные, поэтому запросы уходят пачкой через
   * `allSettled`, а итог называется одной строкой. Список перечитывается с
   * форой на синхронизацию индекса, как у роликов.
   */
  const toast = useToast();
  const confirm = useConfirm();
  const selection = useSelection<number>();
  const [selecting, setSelecting] = useState(false);
  const [bulkBusy, setBulkBusy] = useState(false);
  const stopSelecting = useCallback(() => {
    setSelecting(false);
    selection.clear();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selection.clear]);

  /**
   * Лента или страницы. Ref, а не зависимость `runSearch`: иначе смена ширины
   * перезапускала бы поиск сама, мимо сброса страницы ниже. Эффект объявлен
   * раньше эффекта поиска, поэтому поиск того же кадра видит свежее значение.
   */
  const phone = usePhone();
  /** Шторка с кнопками слота `actions` на телефоне. */
  const [actionsOpen, setActionsOpen] = useState(false);
  const feed = useRef(phone);
  const lastPhone = useRef(phone);
  useEffect(() => {
    feed.current = phone;
    if (lastPhone.current === phone) return;
    lastPhone.current = phone;
    // Ширина сменилась посреди просмотра: набранная лента — не страница, а
    // страница — не начало ленты. Начинаем с первой.
    setQuery((prev) => (prev.page === 1 ? prev : { ...prev, page: 1 }));
  }, [phone]);

  // Русские названия attr_-полей: ими подписаны секции шторки и чипы. На
  // запрос они не влияют, поэтому грузятся сами по себе и никого не ждут.
  useEffect(() => {
    let alive = true;
    loadAttrLabels().then((labels) => {
      if (alive) setAttrLabels(labels);
    });
    return () => {
      alive = false;
    };
  }, []);

  const runSearch = useCallback(
    async (current: ProductsQuery) => {
      const id = ++requestId.current;
      const append = feed.current && current.page > 1;
      busy.current = true;
      pendingPage.current = false;
      if (append) {
        setLoadingMore(true);
        setMoreFailed(false);
      } else if (firstLoad.current) {
        setView("loading");
      } else {
        setPageLoading(true);
      }

      try {
        const page = await searchCompanyProducts(current, {
          // Числа у вкладок от номера страницы не зависят: их не спрашивают
          // ни дозагрузка ленты, ни переход на другую страницу. Первая загрузка
          // спрашивает всегда: по ссылке с `?page=3` она не первая страница.
          withStatusCounts: firstLoad.current || current.page === 1,
          scope,
          shelfBlocked,
        });
        if (id !== requestId.current) return;

        setProducts((prev) => (append ? [...prev, ...page.products] : page.products));
        setFound(page.found);
        // `undefined` — не спрашивали, и прежние числа остаются на месте.
        // `null` — спросили и не посчиталось, вкладки честно теряют числа.
        if (page.statusCounts !== undefined) setStatusCounts(page.statusCounts);
        setFacetCounts(page.facetCounts);

        const priceFacet = page.facetCounts.find((f) => f.field_name === "price");
        if (priceFacet?.stats && typeof priceFacet.stats.min === "number") {
          setPriceStats({
            min: Math.floor(priceFacet.stats.min),
            max: Math.ceil(priceFacet.stats.max ?? priceFacet.stats.min),
          });
        }

        // Пустая страница в конце ленты — это не пустая выдача: экран состояния
        // вместо уже показанных плиток был бы прямой ложью.
        if (append) {
          firstLoad.current = false;
          return;
        }

        // Страница за концом выдачи: номер пришёл адресом, или товаров стало
        // меньше. Пустой экран «ничего не нашлось» здесь был бы ложью, поэтому
        // уходим на последнюю настоящую страницу.
        if (page.products.length === 0 && current.page > 1 && page.found > 0) {
          const last = Math.max(1, Math.ceil(page.found / PAGE_SIZE));
          setQuery((prev) => ({ ...prev, page: last }));
          return;
        }

        const filtersActive =
          current.status !== "all" ||
          !!current.search ||
          countActiveFilters(current) > 0;

        if (page.products.length > 0) {
          hasAnyProducts.current = true;
        } else if (!filtersActive) {
          // Пусто без единого фильтра — товаров действительно нет.
          hasAnyProducts.current = false;
        }

        if (page.products.length === 0) {
          setView(
            !hasAnyProducts.current && !filtersActive ? "empty-initial" : "empty-filter",
          );
        } else {
          setView("grid");
        }
        firstLoad.current = false;
      } catch {
        if (id !== requestId.current) return;
        // Упавшая дозагрузка не уносит уже показанные плитки: экран ошибки на
        // их месте стёр бы то, что человек уже пролистал.
        if (append) setMoreFailed(true);
        else setView("error");
      } finally {
        if (id === requestId.current) {
          busy.current = false;
          setLoadingMore(false);
          setPageLoading(false);
        }
      }
    },
    [scope, shelfBlocked],
  );

  // Справочник подписей поиск больше не задерживает: фасеты характеристик
  // уезжают маской `attr_*`, а не поимённым списком из него. Подписи нужны
  // шторке фильтров и чипам, и те дорисуются, когда справочник приедет.
  useEffect(() => {
    runSearch(query);
  }, [query, runSearch]);

  // Ввод в поиск обновляет запрос с задержкой: 220 мс — та же пауза, что была в
  // products.js.
  useEffect(() => {
    const timer = setTimeout(() => {
      setQuery((prev) =>
        prev.search === searchText.trim()
          ? prev
          : { ...prev, search: searchText.trim(), page: 1 },
      );
    }, 220);
    return () => clearTimeout(timer);
  }, [searchText]);

  // Прокручивается `<main>` оболочки кабинета, а не окно: window.scrollTo здесь
  // ничего бы не сдвинул, а слушатель на window не сработал бы ни разу.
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
    // Пересчитываем ещё и когда лента выросла: «докрутили до низа» зависит от
    // высоты содержимого, а она меняется без единого события прокрутки.
  }, [products.length]);

  const scrollToTop = useCallback((smooth = true) => {
    const main = mainRef.current ?? document.querySelector("main");
    const options: ScrollToOptions = { top: 0, behavior: smooth ? "smooth" : "auto" };
    if (main) main.scrollTo(options);
    else window.scrollTo(options);
  }, []);

  const hasMore = view === "grid" && products.length < found;

  // Кнопка «в начало» больше не снимается условием, а гаснет, поэтому условие
  // читают три места сразу — класс, `inert` и сам вопрос. Записанное трижды,
  // оно разошлось бы на первой правке: кнопка гасла бы, оставаясь нажимаемой.
  const showScrollTop = scrolled && view === "grid" && !(atBottom && !hasMore);

  const loadMore = useCallback(() => {
    // `pendingPage` закрывает гонку двух кадров подряд: между вызовом и тем
    // моментом, когда запрос стартует и поднимет `busy`, проходит ещё один
    // рендер, и без этого флага номер страницы успевал вырасти дважды — то
    // есть порция молча терялась.
    if (busy.current || pendingPage.current || moreFailed) return;
    pendingPage.current = true;
    setQuery((prev) => ({ ...prev, page: prev.page + 1 }));
  }, [moreFailed]);

  // Функция живёт в ref, а не в зависимостях слушателя прокрутки: иначе он
  // переподписывался бы на каждый ответ поиска.
  useEffect(() => {
    nearEnd.current = () => {
      if (feed.current && hasMore && !moreFailed) loadMore();
    };
  }, [hasMore, moreFailed, loadMore]);

  // Любая правка фильтров начинает ленту заново — и с её начала. Остаться на
  // прежней глубине означало бы приземлиться в середину выдачи, которой человек
  // не видел.
  const patchQuery = useCallback(
    (patch: Partial<ProductsQuery>) => {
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

  const goToPage = useCallback(
    (page: number) => {
      setQuery((prev) => ({ ...prev, page }));
      scrollToTop(false);
    },
    [scrollToTop],
  );

  const runBulk = useCallback(
    async (verb: string, act: (id: number) => Promise<unknown>) => {
      const ids = [...selection.selected];
      if (!ids.length) return;
      setBulkBusy(true);
      const results = await Promise.allSettled(ids.map((id) => act(id)));
      const done = results.filter((r) => r.status === "fulfilled").length;
      setBulkBusy(false);
      toast(bulkSummary(done, ids.length, verb), done === ids.length ? "success" : "warning");
      stopSelecting();
      // Индекс поиска догоняет базу не сразу: перечитать сразу значит
      // увидеть прежнее состояние.
      setTimeout(() => runSearch(query), 900);
    },
    [selection.selected, toast, stopSelecting, runSearch, query],
  );

  async function toggleProfile(publish: boolean) {
    if (publishBusy) return;
    setPublishBusy(true);
    // Сколько вернётся на витрину: опубликованные товары, которых сейчас не видно.
    // Причины у товара бывают и свои, поэтому число берётся, только когда
    // других причин у компании нет.
    const returned = publish && hiddenReasons.length === 1 ? statusCounts?.hidden ?? null : null;
    try {
      await setCompanyPublished(publish);
      setReturnedCount(returned);
      setPublishBar(publish ? "published" : "hidden");
      // Документы товаров пересобираются в фоне: перечитать сразу значит увидеть прежнее.
      setTimeout(() => runSearch(query), 1200);
    } catch (failure) {
      toast((failure as Error).message, "error");
    } finally {
      setPublishBusy(false);
    }
  }

  const bulkPublish = (publish: boolean) =>
    runBulk(publish ? "Опубликовано" : "Снято с витрины", (id) =>
      updateProduct(id, { is_published: publish }),
    );

  const bulkDelete = async () => {
    const count = selection.selected.size;
    const ok = await confirm({
      title: `Удалить ${count} ${pluralProducts(count)}?`,
      message: "Товары исчезнут из каталога вместе с фото. Отменить удаление нельзя.",
      confirmLabel: "Удалить",
      danger: true,
    });
    if (!ok) return;
    await runBulk("Удалено", (id) => deleteProduct(id));
  };

  // Номер страницы живёт в адресе, но только на широком экране: там карточка
  // товара открывается полной навигацией, и «назад» без номера возвращал бы на
  // первую страницу. У ленты номер — курсор порции, и в адресе ему не место.
  // `replaceState`, а не новая запись: листание страниц не должно забивать
  // историю, через которую человек уходит назад.
  useEffect(() => {
    const url = new URL(window.location.href);
    const want = !phone && query.page > 1 ? String(query.page) : null;
    if (url.searchParams.get("page") === want) return;
    if (want) url.searchParams.set("page", want);
    else url.searchParams.delete("page");
    window.history.replaceState(window.history.state, "", url);
  }, [query.page, phone]);

  const totalPages = Math.max(1, Math.ceil(found / PAGE_SIZE));
  const activeCount = countActiveFilters(query);
  const chips = buildChips(query, attrLabels);
  const showControls = view !== "empty-initial" && view !== "error";

  // «На витрине» — только то, что правда видят покупатели. Опубликованное, но
  // скрытое лежит рядом во «Не видны» (NEC-412): раньше оно считалось витриной,
  // и компания не знала, что этих товаров в каталоге нет.
  const statusTabs: [StatusFilter, string, number | null][] = [
    ["all", "Все", statusCounts?.all ?? null],
    ["published", "В каталоге", statusCounts?.published ?? null],
    ["hidden", "Скрытые", statusCounts?.hidden ?? null],
    ["disabled", "Черновики", statusCounts?.draft ?? null],
    ["uncategorized", "Ждут категории", statusCounts?.uncategorized ?? null],
  ];

  return (
    <>
      <PageColumn bleed topBar gap={false}>
        <div className="flex flex-col gap-3 px-4 pt-3 md:gap-4 md:px-0 md:pt-6">
          {breadcrumbs}
          {/* На широком экране ряд переносится: в админке у шапки есть ещё
              кнопки слота, и рядом с боковым меню на ~768px «Добавить товар»
              уезжала за край. */}
          <div className="flex items-baseline justify-between gap-3 md:flex-wrap md:items-center">
            <div className="min-w-0 md:flex-1 md:basis-64">
              <h1 className="text-2xl font-bold leading-7 tracking-tight text-neutral-text md:text-4xl">
                {title}
              </h1>
              <p className="mt-0.5 hidden text-sm text-neutral-text-secondary md:block">
                {intro}
              </p>
            </div>
            {view === "grid" ? (
              <span className="shrink-0 whitespace-nowrap text-[13px] text-neutral-text-secondary md:hidden">
                {formatNumber(found)} {pluralProducts(found)}
              </span>
            ) : null}
            {/* Кнопки слота на телефоне — в шторке за значком «⋯»: в шапке
                рядом с числом товаров им нет места, а спрятать их значило бы,
                что с телефона до импорта каталога не добраться. */}
            {actions ? (
              <button
                type="button"
                onClick={() => setActionsOpen(true)}
                aria-label="Ещё действия"
                className="-mr-2 flex size-10 shrink-0 items-center justify-center self-center rounded-lg text-neutral-text-secondary transition-colors active:bg-gray-100 md:hidden"
              >
                <span className="material-symbols-outlined text-[22px]">more_horiz</span>
              </button>
            ) : null}
            {/* На телефоне «добавить» живёт круглой кнопкой под большим пальцем,
                а не в дальнем верхнем углу. */}
            <div className="hidden min-w-0 flex-wrap items-center gap-2 md:flex">
              {actions}
              <a
                href={scope.newProductHref}
                className="flex h-10 shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-lg bg-primary px-5 text-sm font-bold text-white shadow-sm transition-[background-color,scale] duration-fast ease-settle hover:bg-primary-dark active:scale-95"
              >
                <span className="material-symbols-outlined text-xl">add</span>
                <span>Добавить товар</span>
              </a>
            </div>
          </div>

          {ownProfileBar ? (
            <ProfilePublishBar
              state={publishBar}
              busy={publishBusy}
              returned={returnedCount}
              onPublish={() => void toggleProfile(true)}
              onUndo={() => void toggleProfile(false)}
              onDismiss={() => setPublishBar("dismissed")}
            />
          ) : null}

          <HiddenNotice
            title={hiddenTitle}
            items={noticeReasons.map((reason) => ({
              reason,
              href: reason === "company_unverified" ? undefined : scope.profileHref,
            }))}
          />

          {showControls ? (
            <>
              {/* На широком экране поле не растягивается на всю тысячу
                  пикселей: строка поиска длиной с абзац читается как поле для
                  абзаца. */}
              <div className="relative md:max-w-md">
                <div className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3">
                  <span className="material-symbols-outlined text-xl text-gray-400">
                    search
                  </span>
                </div>
                <input
                  ref={searchInput}
                  value={searchText}
                  onChange={(event) => setSearchText(event.target.value)}
                  type="search"
                  aria-label="Поиск по товарам"
                  placeholder="Поиск по названию, артикулу"
                  className="block h-11 w-full rounded-[10px] border-none bg-[#f0f2f4] pl-10 pr-3 text-sm text-gray-900 placeholder:text-gray-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-primary"
                />
              </div>

              {/* Число рядом с подписью отвечает на «сколько скрыто от
                  покупателя» без перехода на вкладку. Пока счётчики не
                  посчитаны, чисел нет: нарисованный ноль читается как ответ. */}
              <div
                role="tablist"
      onKeyDown={tablistKeyDown}
                aria-label="Статус товаров"
                className="flex gap-1 overflow-x-auto rounded-[10px] bg-[#f0f2f4] p-1 md:self-start"
              >
                {statusTabs.map(([value, label, count]) => {
                  const on = query.status === value;
                  return (
                    <button
                      key={value}
                      type="button"
                      role="tab"
                      aria-selected={on}
                      onClick={() => patchQuery({ status: value })}
                      className={`flex h-9 shrink-0 items-center justify-center gap-1.5 rounded-[7px] px-3 text-[13px] transition-colors duration-fast ease-out md:px-4 ${
                        on
                          ? "bg-white font-bold text-primary shadow-sm"
                          : "font-medium text-gray-500 hover:text-gray-900"
                      }`}
                    >
                      <span className="truncate">{label}</span>
                      {count !== null ? (
                        <span
                          className={`shrink-0 text-xs tabular-nums ${
                            on ? "text-primary/65" : "text-gray-400"
                          }`}
                        >
                          {formatNumber(count)}
                        </span>
                      ) : null}
                    </button>
                  );
                })}
              </div>
            </>
          ) : null}
        </div>

        {showControls ? (
          <>
            {/* Одна полоса на оба состояния из макетов: пока экран не прокручен,
                это обычный ряд под переключателем; уехал заголовок — она же
                липнет к верху и отращивает кнопку поиска. Двумя разными
                полосами это разъехалось бы на первой же правке. */}
            <StickyListBar
              onSearch={() => {
                scrollToTop();
                searchInput.current?.focus();
              }}
              onStuckChange={setScrolled}
            >
              <button
                type="button"
                onClick={() => setDrawerOpen(true)}
                className="flex h-11 items-center gap-2 rounded-[10px] bg-[#f0f2f4] px-3.5 text-sm font-bold text-neutral-text transition-colors hover:bg-primary/10 hover:text-primary md:h-10"
              >
                <span className="material-symbols-outlined text-xl text-neutral-text-secondary">
                  tune
                </span>
                <span>Фильтры</span>
                {activeCount > 0 ? (
                  <span className="inline-flex h-5 min-w-[20px] items-center justify-center rounded-full bg-primary px-1.5 text-[11px] font-bold text-white">
                    {activeCount}
                  </span>
                ) : null}
              </button>

              <button
                type="button"
                onClick={() => (selecting ? stopSelecting() : setSelecting(true))}
                aria-pressed={selecting}
                className={`flex h-11 items-center gap-1.5 rounded-[10px] px-3 text-sm font-bold transition-colors md:h-10 ${
                  selecting
                    ? "bg-primary/10 text-primary"
                    : "bg-[#f0f2f4] text-neutral-text hover:bg-primary/10 hover:text-primary"
                }`}
              >
                <span className="material-symbols-outlined text-xl">
                  {selecting ? "close" : "check_box"}
                </span>
                <span>{selecting ? "Готово" : "Выбрать"}</span>
              </button>

              {/* Число найденных на широком экране: на телефоне его несёт
                  конец ленты, а здесь страницы, и без него неясно, сколько
                  всего подошло под отбор. */}
              {view === "grid" ? (
                <span className="ml-auto hidden text-sm text-neutral-text-secondary md:inline">
                  {formatNumber(found)} {pluralProducts(found)}
                </span>
              ) : null}

              {/* Порядков четыре: по дате в обе стороны и по цене в обе.
                  Своё меню, а не системный select: так же, как у остальных
                  списков кабинета. */}
              {/* На узком телефоне «Фильтры», «Выбрать» и порядок втроём шире
                  экрана: порядок ужимается, а не торчит за край. */}
              <div className={`${view === "grid" ? "" : "ml-auto "}min-w-0 max-w-[168px] flex-1 md:w-[168px] md:flex-none`}>
                <FormSelect
                  value={query.sort}
                  options={SORT_OPTIONS}
                  onChange={(sort) => patchQuery({ sort })}
                  ariaLabel="Порядок товаров"
                />
              </div>
            </StickyListBar>

            {chips.length > 0 ? (
              <div className="flex flex-wrap items-center gap-1.5 px-4 pt-2 md:px-0">
                {chips.map((chip) => (
                  <button
                    key={chip.key}
                    type="button"
                    onClick={() => patchQuery(chip.remove(query))}
                    className="group inline-flex h-8 items-center gap-1.5 rounded-full bg-primary/[0.08] py-1 pl-3 pr-2 text-[13px] font-bold text-primary ring-1 ring-inset ring-primary/25 transition-colors hover:bg-primary/[0.16]"
                  >
                    <span className="max-w-[180px] truncate">{chip.label}</span>
                    <span className="material-symbols-outlined text-base opacity-60 transition-opacity group-hover:opacity-100">
                      close
                    </span>
                  </button>
                ))}
                <button
                  type="button"
                  onClick={resetAll}
                  className="ml-auto whitespace-nowrap px-1 text-[13px] font-bold text-neutral-text-secondary transition-colors hover:text-primary"
                >
                  Сбросить
                </button>
              </div>
            ) : null}
          </>
        ) : null}

        {view === "loading" ? (
          <div className="grid grid-cols-2 gap-3 px-4 pt-3 md:grid-cols-3 md:gap-6 md:px-0 md:pt-6">
            {[0, 1, 2, 3, 4, 5].map((i) => (
              <SkeletonTile key={i} />
            ))}
          </div>
        ) : null}

        {view === "empty-initial" ? (
          <EmptyState
            icon="inventory_2"
            title="Товаров пока нет"
            text="Добавьте первый товар. Он появится в каталоге сразу после публикации."
            disc
          >
            <a
              href={scope.newProductHref}
              className="mt-1 inline-flex h-12 items-center justify-center gap-2 rounded-xl bg-primary px-5 text-[15px] font-bold text-white shadow-sm transition-[background-color,scale] duration-fast ease-settle hover:bg-primary-dark active:scale-95"
            >
              <span className="material-symbols-outlined text-[22px]">add</span>
              Добавить товар
            </a>
          </EmptyState>
        ) : null}

        {view === "empty-filter" ? (
          <EmptyState
            icon="search_off"
            title="Ничего не нашлось"
            text="Под эти условия не подошёл ни один товар. Снимите часть фильтров или измените запрос."
          >
            <button
              type="button"
              onClick={resetAll}
              className="inline-flex h-12 items-center justify-center rounded-xl px-4 text-[15px] font-bold text-primary transition-colors hover:text-primary-dark"
            >
              Сбросить фильтры
            </button>
          </EmptyState>
        ) : null}

        {view === "error" ? (
          <EmptyState
            icon="error"
            iconClass="text-red-500"
            title="Не удалось загрузить товары"
            text="Проверьте соединение и попробуйте снова. Сами товары никуда не делись."
          >
            <button
              type="button"
              onClick={() => runSearch(query)}
              className="inline-flex h-12 items-center justify-center gap-2 rounded-xl px-4 text-[15px] font-bold text-primary transition-colors hover:text-primary-dark"
            >
              <span className="material-symbols-outlined text-xl">refresh</span>
              Повторить
            </button>
          </EmptyState>
        ) : null}

        {query.folder ? (
          <div className="mx-4 mt-3 flex items-center gap-2 rounded-lg bg-primary/[0.06] px-3.5 py-2.5 text-[13px] text-primary md:mx-0 md:mt-6">
            <Icon name="category" className="shrink-0 text-lg" />
            <span className="flex-1">Товары одной папки поставщика</span>
            <button
              type="button"
              onClick={() => patchQuery({ folder: null })}
              className="shrink-0 whitespace-nowrap font-bold underline-offset-2 hover:underline"
            >
              Показать все
            </button>
          </div>
        ) : null}

        {view === "grid" ? (
          <>
            <div
              aria-busy={pageLoading}
              className={`grid grid-cols-2 gap-3 px-4 pt-3 transition-opacity duration-fast ease-out md:grid-cols-3 md:gap-6 md:px-0 md:pt-6 ${
                pageLoading ? "opacity-60" : ""
              }`}
            >
              {products.map((product) => (
                <ProductCard
                  key={product.id}
                  product={product}
                  href={productHref(scope, product.id)}
                  shelfBlocked={shelfBlocked}
                  selecting={selecting}
                  selected={selection.has(Number(product.id))}
                  onToggleSelect={() => selection.toggle(Number(product.id))}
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
                  <span className="material-symbols-outlined text-lg">refresh</span>
                  Повторить
                </button>
              </div>
            ) : null}

            {/* У бесконечной ленты обязателен конец: без этой строки человек не
                знает, кончился каталог или отвалилась загрузка, и тянет вниз
                ещё раз. */}
            {phone && !hasMore && !moreFailed && found > 0 ? (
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
                    <span className="material-symbols-outlined text-lg">arrow_upward</span>
                    В начало
                  </button>
                ) : null}
              </div>
            ) : null}

            {!phone ? (
              <Pagination page={query.page} totalPages={totalPages} onChange={goToPage} />
            ) : null}

            <SelectionBar
              count={selection.selected.size}
              words={["товар", "товара", "товаров"]}
              busy={bulkBusy}
              onClear={stopSelecting}
              onSelectAll={() => selection.selectAll(products.map((item) => Number(item.id)))}
            >
              <SelectionAction icon="visibility" label="Опубликовать" primary disabled={bulkBusy} onClick={() => void bulkPublish(true)} />
              <SelectionAction icon="visibility_off" label="В черновик" disabled={bulkBusy} onClick={() => void bulkPublish(false)} />
              <SelectionAction icon="delete" label="Удалить" danger disabled={bulkBusy} onClick={() => void bulkDelete()} />
            </SelectionBar>
          </>
        ) : null}
      </PageColumn>

      <ScrollTopButton shown={showScrollTop} onClick={() => scrollToTop()} />

      {/* На пустом кабинете и на ошибке круглой кнопки нет. Там «добавить» уже
          стоит в середине экрана словами, а на ошибке единственное осмысленное
          действие — «Повторить», и спорить с ним нечему. */}
      {view === "grid" || view === "empty-filter" ? (
        <a
          href={scope.newProductHref}
          aria-label="Добавить товар"
          className="fixed bottom-[calc(var(--nav-bar-space)_+_1rem_+_var(--vv-bottom))] right-4 z-30 flex size-14 items-center justify-center rounded-2xl bg-primary text-white shadow-[0_6px_16px_rgba(19,127,236,0.34),0_2px_4px_rgba(17,20,24,0.1)] transition-[background-color,scale] duration-fast ease-settle hover:bg-primary-dark active:scale-95 md:hidden"
        >
          <span className="material-symbols-outlined text-[28px]">add</span>
        </a>
      ) : null}

      {phone && actions ? (
        <BottomSheet open={actionsOpen} onClose={() => setActionsOpen(false)} title="Ещё">
          <div className="flex flex-col gap-2">{actions}</div>
        </BottomSheet>
      ) : null}

      <FiltersDrawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        query={query}
        onChange={patchQuery}
        onReset={resetAll}
        facetCounts={facetCounts}
        attrLabels={attrLabels}
        found={found}
        priceStats={priceStats}
      />
    </>
  );
}

function SkeletonTile() {
  return (
    <div className="overflow-hidden rounded-xl border border-gray-100 bg-white">
      <div className="aspect-[4/3] w-full animate-pulse bg-gray-200" />
      <div className="flex flex-col gap-1.5 p-2.5 md:p-4">
        <div className="h-3 w-[92%] animate-pulse rounded bg-gray-200" />
        <div className="h-3 w-[64%] animate-pulse rounded bg-gray-200" />
        <div className="mt-0.5 h-2.5 w-[40%] animate-pulse rounded bg-gray-200" />
        <div className="h-3.5 w-[55%] animate-pulse rounded bg-gray-200" />
      </div>
    </div>
  );
}

function EmptyState({
  icon,
  iconClass = "text-gray-300",
  title,
  text,
  disc = false,
  children,
}: {
  icon: string;
  iconClass?: string;
  title: string;
  text: string;
  disc?: boolean;
  children?: React.ReactNode;
}) {
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-3.5 px-8 py-16 text-center">
      {disc ? (
        <div className="flex size-[88px] items-center justify-center rounded-[22px] bg-[#f0f2f4]">
          <span className={`material-symbols-outlined text-[44px] ${iconClass}`}>
            {icon}
          </span>
        </div>
      ) : (
        <span className={`material-symbols-outlined text-[52px] ${iconClass}`}>
          {icon}
        </span>
      )}
      <div className="flex flex-col gap-1.5">
        <p className="text-[19px] font-bold leading-6 text-neutral-text">{title}</p>
        <p className="max-w-sm text-sm leading-5 text-neutral-text-secondary">{text}</p>
      </div>
      {children}
    </div>
  );
}

/** «товар / товара / товаров» — русские правила, не `Intl.PluralRules`. */
function pluralProducts(n: number): string {
  const abs = Math.abs(n) % 100;
  const last = abs % 10;
  if (abs > 10 && abs < 20) return "товаров";
  if (last > 1 && last < 5) return "товара";
  if (last === 1) return "товар";
  return "товаров";
}

type Chip = {
  key: string;
  label: string;
  remove: (query: ProductsQuery) => Partial<ProductsQuery>;
};

function buildChips(
  query: ProductsQuery,
  attrLabels: Record<string, string>,
): Chip[] {
  const chips: Chip[] = [];

  if (query.priceMin !== null || query.priceMax !== null) {
    const lo = query.priceMin !== null ? formatPrice(query.priceMin) : null;
    const hi = query.priceMax !== null ? formatPrice(query.priceMax) : null;
    const label =
      lo && hi ? `Цена: ${lo} — ${hi}` : lo ? `Цена: от ${lo}` : `Цена: до ${hi}`;
    chips.push({
      key: "price",
      label,
      remove: () => ({ priceMin: null, priceMax: null }),
    });
  }

  if (query.hasDiscount) {
    chips.push({
      key: "discount",
      label: "Со скидкой",
      remove: () => ({ hasDiscount: false }),
    });
  }

  if (query.outOfStock) {
    chips.push({
      key: "out-of-stock",
      label: "Нет в наличии",
      remove: () => ({ outOfStock: false }),
    });
  }

  for (const [field, values] of Object.entries(query.facets)) {
    for (const value of values) {
      chips.push({
        key: `${field}:${value}`,
        label: `${labelForField(field, attrLabels)}: ${value}`,
        remove: (current) => {
          const facets = { ...current.facets };
          const next = (facets[field] ?? []).filter((v) => v !== value);
          if (next.length) facets[field] = next;
          else delete facets[field];
          return { facets };
        },
      });
    }
  }

  return chips;
}
