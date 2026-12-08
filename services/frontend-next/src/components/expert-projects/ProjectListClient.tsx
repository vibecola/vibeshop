"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { Icon, type IconName } from "@/components/icons";
import type { ProjectScope } from "@/lib/expert-project-scope";
import {
  EMPTY_QUERY,
  hasActiveFilters,
  PAGE_SIZE,
  searchProjects,
  type ProjectDoc,
  type ProjectQuery,
  type StatusCounts,
  type StatusFilter,
} from "@/lib/expert-projects";
import { num, plural } from "@/lib/format";
import type { HiddenReason } from "@/lib/visibility";

import { ProjectCard } from "./ProjectCard";
import { HiddenNotice } from "@/components/cabinet/HiddenNotice";
import { StickyListBar } from "@/components/cabinet/StickyListBar";
import { PageColumn } from "@/components/cabinet/PageColumn";
import { Pagination } from "@/components/cabinet/Pagination";
import { usePhone } from "@/components/cabinet/usePhone";
import { ScrollTopButton } from "@/components/cabinet/ScrollTopButton";
import { tablistKeyDown } from "@/components/cabinet/tablist";
import Link from "next/link";

/**
 * Список работ специалиста: портфолио и сборные интерьеры одним экраном.
 *
 * Порт клиентской части projects-list.js и ideas-list.js, перерисованный под
 * телефон по тому же устройству, что список товаров компании и ролики кабинета.
 * Два файла оригинала делали одно и то же, но уже по-разному: в интерьерах «у
 * вас пока ничего нет» показывалось и после фильтра, если раздел был пуст на
 * первой загрузке. Экран здесь один, а различия приезжают областью
 * (`ProjectScope`) — адреса, подписи и `is_idea`.
 *
 * **Лента на телефоне, страницы на широком экране** — устройство то же, что у
 * списка товаров (`app/products/ProductsClient.tsx`, разбор там). На широком
 * экране ответ заменяет список, номер уходит в адрес `?page=`, а внизу стоят
 * номера (`Pagination`): редактор открывается полной навигацией, и «назад» с
 * ленты возвращал бы к первой порции.
 *
 * Про ленту. Семь кнопок пагинации по 40px на 390px ширины
 * нажимались мимо, а на телефоне «дальше» — это прокрутка. `query.page` остался
 * курсором: ответ дописывается к списку, а не заменяет его. Порцию просит сама
 * прокрутка, когда до конца ленты остаётся меньше двух экранов, — а не метка
 * под `IntersectionObserver`: наблюдатель сообщает о пересечении границы, а не
 * о каждом кадре, и вход метки в зону во время загрузки предыдущей порции молча
 * съедался проверкой `busy`. Лента вставала до тех пор, пока человек не
 * прокрутит вверх и обратно (разобрано в `notes/screen-products.md`).
 *
 * **Две колонки, а не одна.** Карточка во всю ширину показывала полторы работы
 * за экран: обложка 4:3 на 358 точках это 268 точек высоты, а под ней стояли
 * ещё название, описание и строка «Редактировать». Плитка в половину ширины
 * показывает четыре, и этого хватает: работу узнают по обложке.
 *
 * **У каждого запроса номер, и применяется только последний.** Ванильные версии
 * этого не делали, и при быстром вводе в поиск выдача от раннего запроса могла
 * прийти позже и перезаписать актуальную. С лентой цена ошибки выросла: чужая
 * страница не заменила бы список, а дописалась бы в него.
 *
 * **Скелетон только на первой загрузке.** Дальше сетка остаётся на месте:
 * подменять её пульсирующими прямоугольниками на каждый щелчок по вкладке
 * значит мигать экраном там, где данные приедут за сотню миллисекунд.
 *
 * **«Есть ли работы вообще» пересчитывается только при пустых фильтрах.** Иначе
 * пустая выдача по слову в поиске превращала бы экран в приглашение добавить
 * первую работу человеку, у которого их два десятка.
 */

/**
 * За сколько до конца ленты просить следующую порцию — в высотах экрана.
 *
 * Не в пикселях: на телефоне и на широком мониторе одно и то же число значит
 * разное расстояние, а смысл один — успеть сходить за порцией, пока человек
 * долистывает показанное.
 */
const PREFETCH_SCREENS = 2;

/**
 * Зона у конца ленты, где плавающая кнопка «наверх» прячется: там уже стоит
 * обычная «В начало», и две кнопки с одним действием на экране читаются как две
 * разные.
 */
const BOTTOM_ZONE = 200;

type ViewState = "loading" | "grid" | "empty-initial" | "empty-filter" | "error";

type Props = {
  scope: ProjectScope;
  /**
   * Почему люди не видят ни одной работы специалиста
   * (`specialistHiddenReasons`). Непусто — баннер с причинами над списком.
   * Плашки на плитках берутся из `is_public` индекса, а он эти причины уже
   * учитывает.
   */
  hiddenReasons: HiddenReason[];
  /** `?page=` из адреса: с ним широкий экран возвращается на ту же страницу. */
  initialPage?: number;
};

export function ProjectListClient({ scope, hiddenReasons, initialPage = 1 }: Props) {
  const [query, setQuery] = useState<ProjectQuery>(() => ({
    ...EMPTY_QUERY,
    page: initialPage,
  }));
  const [searchText, setSearchText] = useState("");
  const [projects, setProjects] = useState<ProjectDoc[]>([]);
  const [found, setFound] = useState(0);
  const [statusCounts, setStatusCounts] = useState<StatusCounts | null>(null);
  const [view, setView] = useState<ViewState>("loading");
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreFailed, setMoreFailed] = useState(false);
  const [scrolled, setScrolled] = useState(false);
  const [atBottom, setAtBottom] = useState(false);
  // Пояснение «чем этот раздел отличается от соседнего» закрывается на время
  // просмотра, как в оригинале: запоминать отказ негде, да и незачем — строка
  // нужна ровно тем, кто зашёл сюда впервые.
  const [noteHidden, setNoteHidden] = useState(false);

  const firstLoad = useRef(true);
  const hasAnyProjects = useRef(false);
  const requestId = useRef(0);
  const busy = useRef(false);
  const pendingPage = useRef(false);
  // Дозагрузку просит слушатель прокрутки; сюда кладётся актуальная проверка.
  const nearEnd = useRef<() => void>(() => {});
  const searchInput = useRef<HTMLInputElement>(null);
  const mainRef = useRef<HTMLElement | null>(null);
  // Сменилась страница или вкладка при уже показанной сетке: она остаётся на
  // месте и приглушается, а не мигает скелетоном.
  const [pageLoading, setPageLoading] = useState(false);

  /**
   * Лента или страницы. Ref, а не зависимость `runSearch`: иначе смена ширины
   * перезапускала бы поиск сама, мимо сброса страницы ниже. Эффект объявлен
   * раньше эффекта поиска, поэтому поиск того же кадра видит свежее значение.
   */
  const phone = usePhone();
  const feed = useRef(phone);
  const lastPhone = useRef(phone);
  useEffect(() => {
    feed.current = phone;
    if (lastPhone.current === phone) return;
    lastPhone.current = phone;
    // Набранная лента — не страница, а страница — не начало ленты.
    setQuery((prev) => (prev.page === 1 ? prev : { ...prev, page: 1 }));
  }, [phone]);

  const runSearch = useCallback(
    async (current: ProjectQuery) => {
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
        const page = await searchProjects(current, scope, {
          // Числа у вкладок от номера страницы не зависят: их не спрашивают ни
          // дозагрузка ленты, ни переход на другую страницу. Первая загрузка
          // спрашивает всегда: по ссылке с `?page=3` она не первая страница.
          withStatusCounts: firstLoad.current || current.page === 1,
        });
        if (id !== requestId.current) return;

        setProjects((prev) => (append ? [...prev, ...page.projects] : page.projects));
        setFound(page.found);
        // `undefined` — не спрашивали, и прежние числа остаются на месте.
        // `null` — спросили и не посчиталось, вкладки честно теряют числа.
        if (page.statusCounts !== undefined) setStatusCounts(page.statusCounts);

        // Пустая страница в конце ленты — это не пустая выдача: экран состояния
        // вместо уже показанных плиток был бы прямой ложью.
        if (append) {
          firstLoad.current = false;
          return;
        }

        // Страница за концом выдачи: номер пришёл адресом, или работ стало
        // меньше. «Ничего не найдено» здесь было бы ложью.
        if (page.projects.length === 0 && current.page > 1 && page.found > 0) {
          const last = Math.max(1, Math.ceil(page.found / PAGE_SIZE));
          setQuery((prev) => ({ ...prev, page: last }));
          return;
        }

        const filtersActive = hasActiveFilters(current);
        if (page.projects.length > 0) {
          hasAnyProjects.current = true;
        } else if (!filtersActive) {
          // Пусто без единого фильтра — работ действительно нет.
          hasAnyProjects.current = false;
        }

        if (page.projects.length === 0) {
          setView(
            !hasAnyProjects.current && !filtersActive ? "empty-initial" : "empty-filter",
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
    [scope],
  );

  useEffect(() => {
    runSearch(query);
  }, [query, runSearch]);

  // Ввод в поиск обновляет запрос с задержкой: 300 мс — та же пауза, что была
  // в оригинале.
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
  }, [projects.length]);

  const scrollToTop = useCallback((smooth = true) => {
    const main = mainRef.current ?? document.querySelector("main");
    const options: ScrollToOptions = { top: 0, behavior: smooth ? "smooth" : "auto" };
    if (main) main.scrollTo(options);
    else window.scrollTo(options);
  }, []);

  const hasMore = view === "grid" && projects.length < found;

  const loadMore = useCallback(() => {
    // `pendingPage` закрывает гонку двух кадров подряд: между вызовом и тем
    // моментом, когда запрос стартует и поднимет `busy`, проходит ещё один
    // рендер, и без этого флага номер страницы успевал вырасти дважды — то есть
    // порция молча терялась.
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

  // Возврат из bfcache. Редактор уходит с этой страницы полной навигацией, то
  // есть «назад» восстанавливает документ целиком — вместе с лентой, набранной
  // до перехода: без перезапроса человек вернулся бы к списку, где только что
  // переименованная работа называется по-старому. Лента при этом начинается
  // заново, с первой порции: дописать в её середину нечего, а повторить ту же
  // страницу значит показать те же плитки дважды. Страница широкого экрана
  // перезапрашивается та же: там список заменяется, а не дописывается.
  useEffect(() => {
    function onPageShow(event: PageTransitionEvent) {
      if (event.persisted) {
        setQuery((prev) => ({ ...prev, page: feed.current ? 1 : prev.page }));
      }
    }
    window.addEventListener("pageshow", onPageShow);
    return () => window.removeEventListener("pageshow", onPageShow);
  }, []);

  // Любая правка фильтров начинает ленту заново — и с её начала. Остаться на
  // прежней глубине означало бы приземлиться в середину выдачи, которой человек
  // не видел.
  const patchQuery = useCallback(
    (patch: Partial<ProjectQuery>) => {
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

  // Номер страницы в адресе — только на широком экране, по той же причине, что
  // у списка товаров: «назад» из редактора без него возвращал бы на первую.
  useEffect(() => {
    const url = new URL(window.location.href);
    const want = !phone && query.page > 1 ? String(query.page) : null;
    if (url.searchParams.get("page") === want) return;
    if (want) url.searchParams.set("page", want);
    else url.searchParams.delete("page");
    window.history.replaceState(window.history.state, "", url);
  }, [query.page, phone]);

  const totalPages = Math.max(1, Math.ceil(found / PAGE_SIZE));
  const words = scope.list.words;
  const note = scope.list.note;
  const newestFirst = query.sort === "newest";
  const showControls = view !== "empty-initial" && view !== "error";

  const statusTabs: [StatusFilter, string, number | null][] = [
    ["all", "Все", statusCounts?.all ?? null],
    ["published", "Опубликованы", statusCounts?.published ?? null],
    ["draft", "Черновики", statusCounts?.draft ?? null],
  ];

  return (
    <>
      <PageColumn bleed topBar gap={false}>
        <div className="flex flex-col gap-3 px-4 pt-3 md:gap-4 md:px-0 md:pt-6">
          <div className="flex items-baseline justify-between gap-3 md:items-center">
            <div className="min-w-0">
              <h1 className="text-2xl font-bold leading-7 tracking-tight text-neutral-text md:text-4xl">
                {scope.list.title}
              </h1>
              <p className="mt-0.5 hidden text-sm text-neutral-text-secondary md:block">
                {scope.list.lead}
              </p>
            </div>
            {view === "grid" ? (
              <span className="shrink-0 whitespace-nowrap text-[13px] text-neutral-text-secondary md:hidden">
                {plural(found, words.one, words.few, words.many)}
              </span>
            ) : null}
            {/* На телефоне «добавить» живёт круглой кнопкой под большим пальцем,
                а не в дальнем верхнем углу. */}
            <Link prefetch={false}
              href={scope.newHref}
              className="hidden h-10 shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-lg bg-primary px-5 text-sm font-bold text-white shadow-sm transition-[background-color,scale] duration-fast ease-settle hover:bg-primary-dark active:scale-95 md:flex"
            >
              <Icon name="add" className="text-xl" />
              <span>{scope.list.newButton}</span>
            </Link>
          </div>

          {note && !noteHidden ? (
            <div className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-3">
              <Icon name="info" className="mt-px shrink-0 text-lg text-amber-500" />
              <p className="flex-1 text-[13px] leading-snug text-amber-800 md:text-sm">
                <span className="font-semibold">{note.title}</span> {note.text}{" "}
                <Link prefetch={false} href={note.linkHref} className="font-semibold underline">
                  {note.linkLabel}
                </Link>
                .
              </p>
              <button
                type="button"
                onClick={() => setNoteHidden(true)}
                aria-label="Скрыть пояснение"
                className="-my-1 -mr-1.5 flex size-8 shrink-0 items-center justify-center text-amber-400 transition-colors hover:text-amber-600"
              >
                <Icon name="close" className="text-lg" />
              </button>
            </div>
          ) : null}

          <HiddenNotice
            title="Люди пока не видят ваши работы"
            items={hiddenReasons.map((reason) => ({
              reason,
              href: reason === "specialist_hidden" ? "/expert/profile" : undefined,
            }))}
          />

          {showControls ? (
            <>
              {/* На широком экране поле не растягивается на всю тысячу
                  пикселей: строка поиска длиной с абзац читается как поле для
                  абзаца. */}
              <div className="relative md:max-w-md">
                <div className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3">
                  <Icon name="search" className="text-xl text-gray-400" />
                </div>
                <input
                  ref={searchInput}
                  value={searchText}
                  onChange={(event) => setSearchText(event.target.value)}
                  type="search"
                  aria-label={scope.list.searchLabel}
                  placeholder={scope.list.searchPlaceholder}
                  className="block h-11 w-full rounded-[10px] border-none bg-[#f0f2f4] pl-10 pr-3 text-sm text-gray-900 placeholder:text-gray-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-primary"
                />
              </div>

              {/* Число рядом с подписью отвечает на «сколько скрыто от людей»
                  без перехода на вкладку. Пока счётчики не посчитаны, чисел
                  нет: нарисованный ноль читается как ответ. */}
              <div
                role="tablist"
                aria-label="Статус работ"
                onKeyDown={tablistKeyDown}
                className="flex gap-1 rounded-[10px] bg-[#f0f2f4] p-1 md:self-start"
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
                      className={`flex h-9 flex-1 items-center justify-center gap-1.5 rounded-[7px] px-2 text-[13px] transition-colors duration-fast ease-out md:flex-none md:px-4 ${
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
                          {num(count)}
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
          /* Одна полоса на оба состояния: пока экран не прокручен, это обычный
             ряд под вкладками; уехал заголовок — она же липнет к верху,
             получает фон и отращивает кнопку возврата к поиску. Двумя полосами
             это разъехалось бы на первой же правке отступа. */
          <StickyListBar
            onSearch={() => {
              scrollToTop();
              searchInput.current?.focus();
            }}
            onStuckChange={setScrolled}
          >
            <span className="hidden text-sm text-neutral-text-secondary md:inline">
              {plural(found, words.one, words.few, words.many)}
            </span>

            {/* Порядок всего один и переключается нажатием, поэтому кнопка, а не
                меню: галочка обещала бы список, в котором два пункта. Стрелка
                показывает выбранный порядок, а не действие кнопки: что она
                делает, сказано рядом словами. */}
            <button
              type="button"
              onClick={() =>
                patchQuery({ sort: newestFirst ? "oldest" : "newest" })
              }
              className="ml-auto flex h-11 items-center gap-1.5 rounded-[10px] px-2 text-sm font-bold text-neutral-text-secondary transition-colors hover:text-neutral-text md:h-10"
            >
              {/* Сравнение вынесено в переменную не для красоты: генератор
                  карты значков считает именем значка любой строковый литерал
                  внутри `name={...}`, и `"newest"` рядом уронил бы
                  `icons:generate` на несуществующем контуре. */}
              <Icon
                name={newestFirst ? "arrow_downward" : "arrow_upward"}
                className="text-lg"
              />
              <span>Сначала {newestFirst ? "новые" : "старые"}</span>
            </button>
          </StickyListBar>
        ) : null}

        {view === "loading" ? (
          <div className="grid grid-cols-2 gap-3 px-4 pt-3 md:grid-cols-3 md:gap-6 md:px-0 md:pt-6">
            {[0, 1, 2, 3, 4, 5].map((index) => (
              <SkeletonTile key={index} />
            ))}
          </div>
        ) : null}

        {view === "empty-initial" ? (
          <EmptyState
            icon={scope.list.icon}
            disc
            title={scope.list.emptyTitle}
            text={scope.list.emptyLead}
          >
            <Link prefetch={false}
              href={scope.newHref}
              className="mt-1 inline-flex h-12 items-center justify-center gap-2 rounded-xl bg-primary px-5 text-[15px] font-bold text-white shadow-sm transition-[background-color,scale] duration-fast ease-settle hover:bg-primary-dark active:scale-95"
            >
              <Icon name="add" className="text-[22px]" />
              {scope.list.emptyButton}
            </Link>
          </EmptyState>
        ) : null}

        {view === "empty-filter" ? (
          <EmptyState
            icon="search_off"
            title={scope.list.notFoundTitle}
            text={`Под эти условия не подошёл ни один ${words.one}. Смените вкладку или измените запрос.`}
          >
            <button
              type="button"
              onClick={resetAll}
              className="inline-flex h-12 items-center justify-center rounded-xl px-4 text-[15px] font-bold text-primary transition-colors hover:text-primary-dark"
            >
              Сбросить
            </button>
          </EmptyState>
        ) : null}

        {view === "error" ? (
          <EmptyState
            icon="cloud_off"
            iconClass="text-red-500"
            title={scope.list.errorTitle}
            text={`Проверьте соединение и попробуйте снова. Сами ${words.many} никуда не делись.`}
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
            <div
              aria-busy={pageLoading}
              className={`grid grid-cols-2 gap-3 px-4 pt-3 transition-opacity duration-fast ease-out md:grid-cols-3 md:gap-6 md:px-0 md:pt-6 ${
                pageLoading ? "opacity-60" : ""
              }`}
            >
              {projects.map((project) => (
                <ProjectCard key={project.id} project={project} scope={scope} />
              ))}
              {/* Догружаются плитки-скелетоны, а не спиннер: они держат высоту,
                  поэтому лента не дёргается под пальцем. */}
              {loadingMore
                ? [0, 1].map((index) => <SkeletonTile key={`more-${index}`} />)
                : null}
            </div>

            {moreFailed ? (
              <div className="flex flex-col items-center gap-2 px-4 pt-6 text-center">
                <p className="text-[13px] text-neutral-text-secondary">
                  Не удалось догрузить список.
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
                знает, кончился список или отвалилась загрузка, и тянет вниз ещё
                раз. Пока порция не набралась целиком, ленты не было вовсе —
                список кончился на первом же экране, и «Показаны все 1 проект»
                отвечало бы на вопрос, которого никто не задавал. */}
            {phone && !hasMore && !moreFailed && projects.length >= PAGE_SIZE ? (
              <div className="px-4 pb-2 pt-6 text-center md:px-0">
                <div className="mx-auto mb-3.5 h-px max-w-[220px] bg-gray-200" />
                <p className="text-[13px] text-neutral-text-secondary">
                  Показаны все {plural(found, words.one, words.few, words.many)}
                </p>
                {projects.length > 8 ? (
                  <button
                    type="button"
                    onClick={() => scrollToTop()}
                    className="mt-3 inline-flex h-11 items-center gap-1.5 rounded-xl bg-[#f0f2f4] px-4 text-sm font-bold text-primary transition-colors hover:bg-gray-200"
                  >
                    <Icon name="arrow_upward" className="text-lg" />
                    В начало
                  </button>
                ) : null}
              </div>
            ) : null}

            {!phone ? (
              <Pagination page={query.page} totalPages={totalPages} onChange={goToPage} />
            ) : null}
          </>
        ) : null}
      </PageColumn>

      {/* «Наверх» слева и тише главной кнопки справа: два одинаковых круга по
          углам спорили бы за внимание. Обе стоят над нижней панелью — 4.5rem
          это её высота плюс запас.

          В отступ входит `var(--vv-bottom)` — поправка из `useViewportBottom`:
          низ у `fixed` iOS замеряет при видимых панелях браузера и после их
          сворачивания не пересчитывает. Ту же поправку берёт сама панель, и
          брать её они обязаны одну: разойдясь в измерении низа, кнопка и панель
          разъедутся на экране. */}
      <ScrollTopButton
        shown={scrolled && view === "grid" && !(atBottom && !hasMore)}
        onClick={() => scrollToTop()}
      />

      {/* На пустом разделе и на ошибке круглой кнопки нет: там «добавить» уже
          стоит в середине экрана словами, а на ошибке единственное осмысленное
          действие — «Повторить», и спорить с ним нечему. */}
      {view === "grid" || view === "empty-filter" ? (
        <Link prefetch={false}
          href={scope.newHref}
          aria-label={scope.list.newButton}
          className="fixed bottom-[calc(var(--nav-bar-space)_+_1rem_+_var(--vv-bottom))] right-4 z-30 flex size-14 items-center justify-center rounded-2xl bg-primary text-white shadow-[0_6px_16px_rgba(19,127,236,0.34),0_2px_4px_rgba(17,20,24,0.1)] transition-[background-color,scale] duration-fast ease-settle hover:bg-primary-dark active:scale-95 md:hidden"
        >
          <Icon name="add" className="text-[28px]" />
        </Link>
      ) : null}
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
  icon: IconName;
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
          <Icon name={icon} className={`text-[44px] ${iconClass}`} />
        </div>
      ) : (
        <Icon name={icon} className={`text-[52px] ${iconClass}`} />
      )}
      <div className="flex flex-col gap-1.5">
        <p className="text-[19px] font-bold leading-6 text-neutral-text">{title}</p>
        <p className="max-w-sm text-sm leading-5 text-neutral-text-secondary">{text}</p>
      </div>
      {children}
    </div>
  );
}
