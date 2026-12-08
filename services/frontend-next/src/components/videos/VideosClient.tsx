"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import { TransferPicker } from "@/components/ui/TransferPicker";
import { publishVideo, transferVideo } from "@/lib/admin-videos";
import {
  ALWAYS_SHOWN,
  EMPTY_QUERY,
  FILTER_LABELS,
  FILTER_ORDER,
  formatNumber,
  IN_FLIGHT,
  pluralVideos,
  POLL_INTERVAL,
  removeVideo,
  searchMyVideos,
  SYNC_LAG,
  updateVideo,
  type VideoCounts,
  type VideoDoc,
  type VideosQuery,
} from "@/lib/videos";
import type { VideosScope } from "@/lib/videos-scope";
import { EditSheet } from "./EditSheet";
import { PlayerModal } from "./PlayerModal";
import { UploadSheet } from "./UploadSheet";
import { VideoActionsSheet } from "./VideoActionsSheet";
import { VideoCard } from "./VideoCard";
import type { VideoHandlers } from "./actions";
import { PageColumn } from "@/components/cabinet/PageColumn";
import { StickyListBar } from "@/components/cabinet/StickyListBar";
import { tablistKeyDown } from "@/components/cabinet/tablist";
import { ScrollTopButton } from "@/components/cabinet/ScrollTopButton";

/**
 * Ролики кабинета — порт клиентской части cabinet-videos.js, перерисованный под
 * телефон. Экран один на два кабинета: в оригинале их тоже обслуживал один
 * файл, различаются только подписи, и приезжают они областью `scope`.
 *
 * Что изменилось по сравнению с оригиналом и почему.
 *
 * **Лента вместо кнопки «Показать ещё».** На телефоне «дальше» — это прокрутка.
 * `query.page` остался курсором: ответ дописывается к списку, а не заменяет
 * его. Дозагрузку запускает наблюдатель за меткой в конце сетки с запасом в
 * 1200px — плитки должны появиться раньше, чем палец упрётся в пустоту, а
 * запас покрывает не высоту экрана, а расстояние, которое палец проходит за
 * время запроса.
 *
 * **У каждого запроса номер, и применяется только последний.** Оригинал этого
 * не делал: при быстром вводе в поиск ответ на более ранний запрос мог прийти
 * позже и перезаписать актуальный, а с лентой чужая страница не заменила бы
 * список, а дописалась бы в него. Тот же номер защищает от гонки поллинга с
 * переключением вкладки.
 *
 * **Поллинг живёт, только пока есть чего ждать.** Как только все ролики дошли
 * до `ready`/`failed`, таймер снимается. Вкладка в фоне не опрашивает вовсе, а
 * при возвращении перечитывает список сразу — иначе человек видел бы состояние
 * пятиминутной давности.
 *
 * **Поллинг не трогает уже загруженные страницы ленты.** Оригинал перечитывал
 * всё показанное разом, потому что «показать ещё» держало не больше пары
 * страниц. Здесь перечитывается первая страница и её ролики подменяются в
 * списке по id: перезапрос десяти страниц каждые пять секунд ради прогресса
 * одного ролика — это десять запросов на то, что меняется в первой строке.
 * Ролик, уехавший вниз ленты, свой статус обновит на ближайшей смене фильтра.
 */

/** Зона у конца ленты, где плавающая кнопка «наверх» прячется. */
const BOTTOM_ZONE = 200;

type ViewState = "loading" | "grid" | "empty-initial" | "empty-filter" | "error";

export function VideosClient({ scope }: { scope: VideosScope }) {
  const showToast = useToast();
  const confirm = useConfirm();

  const [query, setQuery] = useState<VideosQuery>(EMPTY_QUERY);
  const [searchText, setSearchText] = useState("");
  const [videos, setVideos] = useState<VideoDoc[]>([]);
  const [found, setFound] = useState(0);
  const [counts, setCounts] = useState<VideoCounts | null>(null);
  const [view, setView] = useState<ViewState>("loading");
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreFailed, setMoreFailed] = useState(false);
  const [scrolled, setScrolled] = useState(false);
  const [atBottom, setAtBottom] = useState(false);

  const [uploadOpen, setUploadOpen] = useState(false);
  const [uploadKey, setUploadKey] = useState(0);
  const [playing, setPlaying] = useState<VideoDoc | null>(null);
  const [editing, setEditing] = useState<VideoDoc | null>(null);
  const [actionsFor, setActionsFor] = useState<VideoDoc | null>(null);
  // Кому передаётся ролик, спрашивают только там, где такое действие есть
  // (`scope.transfer`). Держим сам ролик, а не флаг: шторка уезжает вниз
  // переходом, и на это время ей нужно, что показывать.
  const [transferring, setTransferring] = useState<VideoDoc | null>(null);

  const firstLoad = useRef(true);
  const hasAnyVideos = useRef(false);
  const lastTransfer = useRef<VideoDoc | null>(null);
  const requestId = useRef(0);
  const busy = useRef(false);
  const pollTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const refreshTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const sentinel = useRef<HTMLDivElement>(null);
  const searchInput = useRef<HTMLInputElement>(null);
  const mainRef = useRef<HTMLElement | null>(null);
  const queryRef = useRef(query);
  queryRef.current = query;

  const runSearch = useCallback(async (current: VideosQuery) => {
    const id = ++requestId.current;
    const append = current.page > 1;
    busy.current = true;
    if (append) {
      setLoadingMore(true);
      setMoreFailed(false);
    } else if (firstLoad.current) {
      setView("loading");
    }

    try {
      const page = await searchMyVideos(current, {
        // Дозагрузка ленты числа у вкладок не спрашивает: от номера страницы
        // они не зависят.
        withCounts: !append,
      });
      if (id !== requestId.current) return;

      setVideos((prev) => (append ? [...prev, ...page.videos] : page.videos));
      setFound(page.found);
      // `undefined` — не спрашивали, прежние числа остаются. `null` — спросили
      // и не посчиталось, вкладки честно теряют числа.
      if (page.counts !== undefined) setCounts(page.counts);

      if (append) {
        firstLoad.current = false;
        return;
      }

      const filtersActive = current.filter !== "all" || !!current.search;
      if (page.videos.length > 0) hasAnyVideos.current = true;
      else if (!filtersActive) hasAnyVideos.current = false;

      if (page.videos.length === 0) {
        setView(
          !hasAnyVideos.current && !filtersActive ? "empty-initial" : "empty-filter",
        );
      } else {
        setView("grid");
      }
      firstLoad.current = false;
    } catch {
      if (id !== requestId.current) return;
      // Упавшая дозагрузка не уносит уже показанные плитки: экран ошибки на их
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

  // Ввод в поиск обновляет запрос с задержкой: запрос на каждый символ дал бы
  // залп из десятка обращений на одно слово.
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

  /**
   * Тихо перечитать первую страницу и подменить в ленте то, что изменилось.
   *
   * Ролики, доехавшие до готовности, лежат в начале выдачи по умолчанию
   * («сначала новые»), поэтому первой страницы хватает. Порядок и длину ленты
   * это не трогает: подменяются документы по id, а новые дописываются сверху
   * только если лента и есть первая страница.
   */
  const refreshHead = useCallback(async () => {
    const current = { ...queryRef.current, page: 1 };
    try {
      const page = await searchMyVideos(current, { withCounts: true });
      setFound(page.found);
      if (page.counts !== undefined) setCounts(page.counts);
      setVideos((prev) => {
        if (prev.length <= page.videos.length) return page.videos;
        const fresh = new Map(page.videos.map((item) => [item.id, item]));
        return prev.map((item) => fresh.get(item.id) ?? item);
      });
    } catch {
      // Молча: список на экране остаётся прежним, а следующая попытка придёт
      // через POLL_INTERVAL. Ошибка фонового обновления не повод рисовать
      // экран ошибки поверх работающего списка.
    }
  }, []);

  // Опрос идёт, только пока есть чего ждать: у вкладки в фоне таймер снят
  // вовсе, а возвращение к вкладке освежает список сразу.
  useEffect(() => {
    function clear() {
      if (pollTimer.current) clearTimeout(pollTimer.current);
      pollTimer.current = null;
    }
    const waiting = videos.some(
      (video) => video.status !== null && IN_FLIGHT.has(video.status),
    );
    if (!waiting || document.hidden) {
      clear();
    } else {
      pollTimer.current = setTimeout(refreshHead, POLL_INTERVAL);
    }

    function onVisibility() {
      if (document.hidden) clear();
      else refreshHead();
    }
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      clear();
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [videos, refreshHead]);

  /**
   * Перечитать список с форой на синхронизацию индекса.
   *
   * api-server пишет в Typesense fire-and-forget, и сразу после PATCH оттуда
   * приезжает ещё старый документ. Карточку правим оптимистично, а списку даём
   * эту паузу.
   */
  const refreshSoon = useCallback(() => {
    if (refreshTimer.current) clearTimeout(refreshTimer.current);
    refreshTimer.current = setTimeout(refreshHead, SYNC_LAG);
  }, [refreshHead]);

  useEffect(
    () => () => {
      if (refreshTimer.current) clearTimeout(refreshTimer.current);
    },
    [],
  );

  const patchLocal = useCallback((id: number, changes: Partial<VideoDoc>) => {
    setVideos((prev) =>
      prev.map((video) => (video.id === id ? { ...video, ...changes } : video)),
    );
  }, []);

  // Прокручивается `<main>` оболочки кабинета, а не окно: слушатель на window
  // не сработал бы ни разу.
  useEffect(() => {
    const main = document.querySelector("main");
    if (!main) return;
    mainRef.current = main;
    let frame = 0;
    const onScroll = () => {
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        setAtBottom(
          main.scrollTop + main.clientHeight > main.scrollHeight - BOTTOM_ZONE,
        );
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
  }, [videos.length]);

  const scrollToTop = useCallback((smooth = true) => {
    const main = mainRef.current ?? document.querySelector("main");
    const options: ScrollToOptions = { top: 0, behavior: smooth ? "smooth" : "auto" };
    if (main) main.scrollTo(options);
    else window.scrollTo(options);
  }, []);

  const hasMore = view === "grid" && videos.length < found;

  const loadMore = useCallback(() => {
    if (busy.current || moreFailed) return;
    setQuery((prev) => ({ ...prev, page: prev.page + 1 }));
  }, [moreFailed]);

  // Метка в конце сетки. `root` не задан намеренно: `<main>` — обычный
  // прокручиваемый предок, и его обрезку наблюдатель учитывает сам.
  useEffect(() => {
    const node = sentinel.current;
    if (!node || !hasMore || moreFailed) return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) loadMore();
      },
      { rootMargin: "1200px 0px" },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [hasMore, moreFailed, loadMore, videos.length]);

  // Любая правка фильтра начинает ленту заново — и с её начала. Остаться на
  // прежней глубине значило бы приземлиться в середину выдачи, которой человек
  // не видел.
  const patchQuery = useCallback(
    (patch: Partial<VideosQuery>) => {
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

  // ── Действия над роликом ─────────────────────────────────────
  //
  // Автору доступен только выключатель показа: `is_verified` ставит модератор,
  // и ручка /verify закрыта проверкой роли, поэтому кнопки «Опубликовать» в
  // кабинете нет не для красоты: её нажатие вернуло бы 403. Два последних
  // действия приезжают областью и есть только у редакции, которая сама себе и
  // автор, и модератор.

  const handlers: VideoHandlers = {
    onPlay: (video) => setPlaying(video),

    onToggleActive: async (video, next) => {
      try {
        await updateVideo(video.id, { is_active: next });
        patchLocal(video.id, { is_active: next });
        showToast(next ? "Ролик снова показывается" : "Ролик скрыт");
        refreshSoon();
      } catch (error) {
        showToast(messageOf(error, "Не удалось изменить показ"), "error");
      }
    },

    onShare: async (video) => {
      if (!video.share_url) return;
      try {
        await navigator.clipboard.writeText(video.share_url);
        showToast("Ссылка скопирована");
      } catch {
        // Буфер недоступен (не защищённый origin или отказ) — показываем адрес,
        // чтобы его можно было скопировать руками.
        showToast(video.share_url, "info");
      }
    },

    onEdit: (video) => setEditing(video),

    onDelete: async (video) => {
      const ok = await confirm({
        title: "Удалить ролик?",
        message: `«${video.title || "Без названия"}» будет удалён безвозвратно.`,
        confirmLabel: "Удалить",
        danger: true,
      });
      if (!ok) return;
      try {
        await removeVideo(video.id);
        setVideos((prev) => prev.filter((item) => item.id !== video.id));
        setFound((prev) => Math.max(0, prev - 1));
        showToast("Ролик удалён");
        refreshSoon();
      } catch (error) {
        showToast(messageOf(error, "Не удалось удалить ролик"), "error");
      }
    },

    ...(scope.selfModerated
      ? {
          onPublish: async (video: VideoDoc) => {
            try {
              // Показ включаем, только если он выключен: PATCH ради значения,
              // которое уже стоит, — это лишний повод для отказа.
              await publishVideo(video.id, { activate: !video.is_active });
              patchLocal(video.id, { is_verified: true, is_active: true });
              showToast("Ролик опубликован");
            } catch (error) {
              showToast(messageOf(error, "Не удалось опубликовать ролик"), "error");
            } finally {
              // Даже на половине пути список обязан показать то, что вышло:
              // одобренный и скрытый ролик — состояние, а не сбой запроса.
              refreshSoon();
            }
          },
        }
      : {}),

    ...(scope.transfer ? { onTransfer: (video: VideoDoc) => setTransferring(video) } : {}),
  };

  const openUpload = () => setUploadOpen(true);

  /**
   * Закрыть загрузку и через ход анимации пересобрать её с нуля.
   *
   * Смена `key` — это и есть сброс формы: в оригинале за него отвечала
   * `resetUploadForm()`, которую звали из шести мест, и забытый вызов оставлял
   * прошлый файл в следующей загрузке. Меняется ключ не в момент открытия, а
   * после закрытия: размонтировать шторку, пока она едет вниз, значит оборвать
   * её движение, а смонтировать сразу открытой — лишить её движения вовсе.
   */
  const closeUpload = useCallback(() => {
    setUploadOpen(false);
    window.setTimeout(() => setUploadKey((value) => value + 1), 350);
  }, []);

  // Вкладка рисуется, если она из постоянных или если в ней что-то есть.
  // Постоянно висящая пустая «Ошибка» читалась бы как обещание, что ошибки тут
  // обычное дело; а пропавшая под фильтром вкладка ничего не прячет — её ноль
  // виден на «Всех».
  const tabs = FILTER_ORDER.filter(
    (name) =>
      ALWAYS_SHOWN.includes(name) ||
      name === query.filter ||
      (counts?.[name] ?? 0) > 0,
  );

  const showControls = view !== "empty-initial" && view !== "error";

  /** Сколько роликов ждёт: обработки или модератора. */
  const waiting = (counts?.pending ?? 0) + (counts?.moderation ?? 0);

  // Пока шторка передачи уезжает вниз, в состоянии уже `null`, а на экране она
  // ещё видна: без последнего ролика из-под пальца уезжала бы пустая рамка.
  if (transferring) lastTransfer.current = transferring;
  const transferTarget = transferring ?? lastTransfer.current;

  return (
    <>
      <PageColumn bleed topBar gap={false}>
        <div className="flex flex-col gap-3 px-4 pt-3 md:gap-4 md:px-0 md:pt-6">
          <div className="flex items-baseline justify-between gap-3 md:items-center">
            <div className="min-w-0">
              <h1 className="text-2xl font-bold leading-7 tracking-tight text-neutral-text md:text-4xl">
                {scope.title}
              </h1>
              <p className="mt-0.5 hidden text-sm text-neutral-text-secondary md:block">
                {scope.lead}
              </p>
            </div>
            {view === "grid" ? (
              <span className="shrink-0 whitespace-nowrap text-[13px] text-neutral-text-secondary md:hidden">
                {formatNumber(found)} {pluralVideos(found)}
              </span>
            ) : null}
            {/* На телефоне «загрузить» живёт круглой кнопкой под большим
                пальцем, а не в дальнем верхнем углу. */}
            <button
              type="button"
              onClick={openUpload}
              className="hidden h-10 shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-lg bg-primary px-5 text-sm font-bold text-white shadow-sm transition-[background-color,scale] duration-fast ease-settle hover:bg-primary-dark active:scale-95 md:flex"
            >
              <span className="material-symbols-outlined text-xl">upload</span>
              Загрузить видео
            </button>
          </div>

          {showControls ? (
            <>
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
                  aria-label="Поиск по роликам"
                  placeholder="Поиск по названию и описанию"
                  className="block h-11 w-full rounded-[10px] border-none bg-[#f0f2f4] pl-10 pr-3 text-sm text-gray-900 placeholder:text-gray-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-primary"
                />
              </div>

              {/* Ряд прокручивается вбок, а не жмётся в сегментированный
                  переключатель: состояний пять, и на 390px каждое получило бы
                  по 78px — то есть подпись из огрызка. Слить их нельзя,
                  распоряжаются ими разные стороны. */}
              <div
                role="tablist"
      onKeyDown={tablistKeyDown}
                aria-label="Состояние роликов"
                className="-mx-4 flex gap-1.5 overflow-x-auto px-4 pb-0.5 [scrollbar-width:none] md:mx-0 md:flex-wrap md:overflow-visible md:px-0"
              >
                {tabs.map((name) => {
                  const on = query.filter === name;
                  const count = counts?.[name] ?? null;
                  return (
                    <button
                      key={name}
                      type="button"
                      role="tab"
                      aria-selected={on}
                      onClick={() => patchQuery({ filter: name })}
                      className={`flex h-9 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full px-3.5 text-[13px] transition-colors duration-fast ease-out ${
                        on
                          ? "bg-primary font-bold text-white"
                          : "bg-[#f0f2f4] font-medium text-gray-600 hover:text-gray-900"
                      }`}
                    >
                      {FILTER_LABELS[name]}
                      {/* Пока счётчики не посчитаны, чисел нет вовсе:
                          нарисованный ноль читается как ответ. */}
                      {count !== null ? (
                        <span
                          className={`tabular-nums text-xs ${
                            on ? "text-white/70" : "text-gray-400"
                          }`}
                        >
                          {formatNumber(count)}
                        </span>
                      ) : null}
                    </button>
                  );
                })}
              </div>
              {/* Строка про модерацию появляется, только когда есть чего
                  ждать. Раньше она висела над списком всегда: место она
                  занимает, а отвечает на вопрос, который возникает ровно у
                  того, у кого ролик уже не в ленте и непонятно почему. */}
              {waiting > 0 ? (
                <div className="flex items-start gap-2.5 rounded-xl border border-blue-100 bg-blue-50/60 px-3.5 py-3">
                  <span className="material-symbols-outlined shrink-0 text-lg text-primary">
                    info
                  </span>
                  {/* Хвост строки приезжает областью: у кабинета ролик ждёт
                      модератора, у редакции — своей же кнопки «Опубликовать»,
                      и обещать ей чужую проверку значит соврать. */}
                  <p className="text-[13px] leading-snug text-[#3f5c7a]">
                    {waiting} {pluralVideos(waiting)} ещё не в ленте: {scope.waitingNote}
                  </p>
                </div>
              ) : null}
            </>
          ) : null}
        </div>

        {showControls ? (
          <StickyListBar
            onSearch={() => {
              scrollToTop();
              searchInput.current?.focus();
            }}
            onStuckChange={setScrolled}
          >
            <span className="hidden text-sm text-neutral-text-secondary md:inline">
              {formatNumber(found)} {pluralVideos(found)}
            </span>

            {/* Порядок всего один и переключается нажатием, поэтому кнопка, а не
                меню: галочка обещала бы список, в котором два пункта. */}
            <button
              type="button"
              onClick={() =>
                patchQuery({ sort: query.sort === "newest" ? "oldest" : "newest" })
              }
              className="ml-auto flex h-11 items-center gap-1.5 rounded-[10px] px-2 text-sm font-bold text-neutral-text-secondary transition-colors hover:text-neutral-text md:h-10"
            >
              <span className="material-symbols-outlined text-lg">swap_vert</span>
              <span>Сначала {query.sort === "newest" ? "новые" : "старые"}</span>
            </button>
          </StickyListBar>
        ) : null}

        {view === "loading" ? (
          <div className="grid grid-cols-2 gap-3 px-4 pt-3 md:grid-cols-3 md:gap-6 md:px-0 md:pt-6 xl:grid-cols-4">
            {[0, 1, 2, 3, 4, 5].map((index) => (
              <SkeletonTile key={index} />
            ))}
          </div>
        ) : null}

        {view === "empty-initial" ? (
          <EmptyState
            icon="video_library"
            disc
            title="Роликов пока нет"
            text={scope.emptyLead}
          >
            <button
              type="button"
              onClick={openUpload}
              className="mt-1 inline-flex h-12 items-center justify-center gap-2 rounded-xl bg-primary px-5 text-[15px] font-bold text-white shadow-sm transition-[background-color,scale] duration-fast ease-settle hover:bg-primary-dark active:scale-95"
            >
              <span className="material-symbols-outlined text-[22px]">upload</span>
              Загрузить видео
            </button>
          </EmptyState>
        ) : null}

        {view === "empty-filter" ? (
          <EmptyState
            icon="search_off"
            title="Ничего не нашлось"
            text="Под эти условия не подошёл ни один ролик. Смените вкладку или измените запрос."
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
            title="Не удалось загрузить ролики"
            text="Проверьте соединение и попробуйте снова. Сами ролики никуда не делись."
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

        {view === "grid" ? (
          <>
            <div className="grid grid-cols-2 gap-3 px-4 pt-3 md:grid-cols-3 md:gap-6 md:px-0 md:pt-6 xl:grid-cols-4">
              {videos.map((video) => (
                <VideoCard
                  key={video.id}
                  video={video}
                  handlers={handlers}
                  onMore={setActionsFor}
                />
              ))}
              {/* Догружаются плитки-скелетоны, а не спиннер: они держат высоту,
                  поэтому лента не дёргается под пальцем. */}
              {loadingMore
                ? [0, 1].map((index) => <SkeletonTile key={`more-${index}`} />)
                : null}
            </div>

            <div ref={sentinel} aria-hidden="true" className="h-px w-full" />

            {moreFailed ? (
              <div className="flex flex-col items-center gap-2 px-4 pt-6 text-center">
                <p className="text-[13px] text-neutral-text-secondary">
                  Не удалось догрузить ролики.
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
                знает, кончился список или отвалилась загрузка. */}
            {!hasMore && !moreFailed && found > 0 ? (
              <div className="px-4 pb-2 pt-6 text-center md:px-0">
                <div className="mx-auto mb-3.5 h-px max-w-[220px] bg-gray-200" />
                <p className="text-[13px] text-neutral-text-secondary">
                  Показаны все {formatNumber(found)} {pluralVideos(found)}
                </p>
                {videos.length > 8 ? (
                  <button
                    type="button"
                    onClick={() => scrollToTop()}
                    className="mt-3 inline-flex h-11 items-center gap-1.5 rounded-xl bg-[#f0f2f4] px-4 text-sm font-bold text-primary transition-colors hover:bg-gray-200"
                  >
                    <span className="material-symbols-outlined text-lg">
                      arrow_upward
                    </span>
                    В начало
                  </button>
                ) : null}
              </div>
            ) : null}
          </>
        ) : null}
      </PageColumn>

      {/* «Наверх» слева и тише главной кнопки справа: два одинаковых круга по
          углам спорили бы за внимание. Обе стоят над нижней панелью — 4.5rem
          это её высота плюс запас.

          В отступ входит `var(--vv-bottom)` — поправка из
          `useViewportBottom`: низ у `fixed` iOS замеряет при видимых панелях
          браузера и после их сворачивания не пересчитывает, поэтому без
          поправки кнопка зависала бы на высоте спрятанной адресной строки.
          Ту же поправку берёт нижняя панель, и брать её они обязаны одну:
          разойдясь в измерении низа, кнопка и панель разъедутся на экране. */}
      <ScrollTopButton
        shown={scrolled && view === "grid" && !(atBottom && !hasMore)}
        onClick={() => scrollToTop()}
      />

      {/* На пустом кабинете и на ошибке круглой кнопки нет: там «загрузить» уже
          стоит в середине экрана словами, а на ошибке единственное осмысленное
          действие — «Повторить». */}
      {view === "grid" || view === "empty-filter" ? (
        <button
          type="button"
          onClick={openUpload}
          aria-label="Загрузить видео"
          className="fixed bottom-[calc(var(--nav-bar-space)_+_1rem_+_var(--vv-bottom))] right-4 z-30 flex size-14 items-center justify-center rounded-2xl bg-primary text-white shadow-[0_6px_16px_rgba(19,127,236,0.34),0_2px_4px_rgba(17,20,24,0.1)] transition-[background-color,scale] duration-fast ease-settle hover:bg-primary-dark active:scale-95 md:hidden"
        >
          <span className="material-symbols-outlined text-[28px]">upload</span>
        </button>
      ) : null}

      {/* `key` меняется на каждое открытие: состояние формы сбрасывается
          размонтированием, а не забываемым вручную сбросом. */}
      <UploadSheet
        key={uploadKey}
        scope={scope}
        open={uploadOpen}
        onClose={closeUpload}
        onUploaded={() => {
          closeUpload();
          showToast("Ролик загружен. После обработки он уйдёт на модерацию");
          refreshSoon();
        }}
      />

      <EditSheet
        video={editing}
        onClose={() => setEditing(null)}
        onSaved={(id, patch) => {
          patchLocal(id, patch);
          showToast("Изменения сохранены");
          refreshSoon();
        }}
      />

      <VideoActionsSheet
        video={actionsFor}
        onClose={() => setActionsFor(null)}
        handlers={handlers}
      />

      <PlayerModal video={playing} onClose={() => setPlaying(null)} />

      {/* Выбор получателя — общая шторка передачи, та же, что у статей
          редакции. Рисуется только там, где действие есть: без `scope.transfer`
          в разметке кабинета не появляется ни строчки этого кода.

          Условие здесь только на область, но НЕ на `transferTarget`. Шторка
          обязана стоять в дереве до первого открытия: смонтированная уже в
          состоянии `open`, она не имеет кадра, с которого начинать переход, и
          первый раз появляется рывком, а дальше выезжает нормально. Ровно
          поэтому соседние `AddExistingSheet` и `ProductPicker` тоже стоят
          всегда. Пока получателя нет, шторка закрыта, и рисовать ей нечего. */}
      {scope.transfer ? (
        <TransferPicker
          open={transferring !== null}
          onClose={() => setTransferring(null)}
          title={scope.transfer.title}
          subtitle={
            transferTarget
              ? `«${transferTarget.title || "Без названия"}». ${scope.transfer.note}`
              : scope.transfer.note
          }
          types={["specialist", "company"]}
          onTransfer={async (target) => {
            if (!transferTarget) return;
            await transferVideo(transferTarget.id, target.type, target.id);
            // Ролик ушёл к другому автору, а список строится по ключу автора:
            // снимаем плитку сразу, не дожидаясь переиндексации.
            setVideos((prev) => prev.filter((item) => item.id !== transferTarget.id));
            setFound((prev) => Math.max(0, prev - 1));
            setTransferring(null);
            showToast(`Ролик передан: ${target.name}`);
            refreshSoon();
          }}
        />
      ) : null}
    </>
  );
}

function messageOf(error: unknown, fallback: string): string {
  return error instanceof Error && error.message ? error.message : fallback;
}

function SkeletonTile() {
  return (
    <div className="overflow-hidden rounded-xl border border-gray-100 bg-white">
      <div className="aspect-[4/5] w-full animate-pulse bg-gray-200 md:aspect-[4/3]" />
      <div className="flex flex-col gap-1.5 p-2.5 md:p-4">
        <div className="h-3 w-[45%] animate-pulse rounded bg-gray-200" />
        <div className="h-3 w-[92%] animate-pulse rounded bg-gray-200" />
        <div className="h-2.5 w-[40%] animate-pulse rounded bg-gray-200" />
        <div className="mt-1 h-8 w-full animate-pulse rounded-lg bg-gray-100" />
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
