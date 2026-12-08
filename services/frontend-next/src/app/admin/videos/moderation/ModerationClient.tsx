"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { oneOf, useUrlQuery } from "@/components/admin/useUrlQuery";
import {
  SelectionAction,
  SelectionBar,
  bulkSummary,
  useSelection,
} from "@/components/cabinet/SelectionBar";

import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import { EditSheet } from "@/components/videos/EditSheet";
import { PlayerModal } from "@/components/videos/PlayerModal";
import {
  authorName,
  EMPTY_QUERY,
  PAGE_SIZE,
  POLL_INTERVAL,
  removeModerated,
  searchModerationVideos,
  setVerified,
  TAB_EMPTY,
  TAB_LABELS,
  TAB_ORDER,
  updateModerated,
  type ModerationQuery,
  type ModerationVideo,
} from "@/lib/admin-video-moderation";
import { formatNumber, IN_FLIGHT, pluralVideos, SYNC_LAG } from "@/lib/videos";

import { ModerationCard } from "./ModerationCard";
import Link from "next/link";
import { SEARCH_DEBOUNCE_MS } from "@/lib/search-debounce";

/**
 * Очередь модерации роликов — порт клиентской части
 * admin_static/js/admin-video-moderation.js.
 *
 * Это отдельный экран, а не вкладка в разделе редакции, и причина не в вёрстке:
 * там админ автор и распоряжается своим показом, здесь он модератор и решает,
 * пускать ли в ленту чужое. Кнопки «Опубликовать» и «Одобрить» рядом друг с
 * другом означали бы, что одно и то же нажатие делает разное в зависимости от
 * того, чей ролик под пальцем.
 *
 * Что изменилось против оригинала.
 *
 * **У каждого запроса номер, и применяется только последний.** Ванильная версия
 * этого не делала: при быстром вводе в поиск ответ на ранний запрос мог прийти
 * позже и перезаписать актуальный.
 *
 * **Снятие с публикации спрашивают.** В оригинале оно происходило по нажатию,
 * без вопроса, а стоит эта кнопка ровно там, где секунду назад стояла
 * «Одобрить»: промах по инерции снимал с ленты только что одобренный ролик.
 * Вопрос задаёт общий `useConfirm`, тот же, что и у остальных подтверждений
 * кабинета.
 *
 * **Причины отказа нет.** Ручка `PATCH /video-posts/{id}/verify` принимает один
 * `is_verified` и больше ничего: хранить причину негде и показать её автору
 * нечем. Форма, которая спрашивает причину и молча её выбрасывает, хуже
 * отсутствующей.
 *
 * **Скелетон только на первой загрузке.** Дальше сетка остаётся на месте:
 * подменять её пульсирующими прямоугольниками на каждый щелчок по вкладке
 * значит мигать экраном там, где данные приедут за сотню миллисекунд.
 *
 * **Опрос живёт, только пока есть чего ждать,** и вкладка в фоне не опрашивает
 * вовсе: статус меняет воркер, и модератору незачем жать «обновить». Ошибка
 * фонового обновления не рисует экран ошибки поверх работающего списка.
 */

/**
 * Три состояния, а не четыре. «Пусто» из них выведено, а не хранится:
 * хранимое, оно расходилось с самим списком на каждом решении — одобрили
 * последний ролик очереди, список опустел, а экран остался в «grid» и показывал
 * пустое место вместо «Очередь пуста».
 */
type ViewState = "loading" | "ready" | "error";

/**
 * Отбор в адресе: `tab` и `q`. Страница в адрес не пишется: здесь «показать
 * ещё» дописывает список, и адрес `page=3` после перезагрузки означал бы
 * «третья страница без двух первых». Номер догрузки живёт в `pageRef`.
 */
const CODEC = {
  parse: (params: URLSearchParams): Omit<ModerationQuery, "page"> => ({
    tab: oneOf(params, "tab", TAB_ORDER),
    search: params.get("q") ?? "",
  }),
  serialize: (state: Omit<ModerationQuery, "page">) => ({
    tab: state.tab === EMPTY_QUERY.tab ? null : state.tab,
    q: state.search,
  }),
};

export function ModerationClient() {
  const showToast = useToast();
  const confirm = useConfirm();

  const [urlQuery, setUrlQuery] = useUrlQuery(CODEC);
  const pageRef = useRef(1);
  const query: ModerationQuery = { ...urlQuery, page: pageRef.current };
  const setQuery = useCallback(
    (next: (prev: ModerationQuery) => ModerationQuery) => {
      const value = next({ ...urlQuery, page: pageRef.current });
      pageRef.current = value.page;
      setUrlQuery({ tab: value.tab, search: value.search });
    },
    [urlQuery, setUrlQuery],
  );
  const [searchText, setSearchText] = useState(urlQuery.search);
  const pushedSearch = useRef(urlQuery.search);
  useEffect(() => {
    if (urlQuery.search !== pushedSearch.current) {
      pushedSearch.current = urlQuery.search;
      setSearchText(urlQuery.search);
    }
  }, [urlQuery.search]);
  const [videos, setVideos] = useState<ModerationVideo[]>([]);
  const [found, setFound] = useState(0);
  const [pending, setPending] = useState<number | null>(null);
  const [view, setView] = useState<ViewState>("loading");
  const [loadingMore, setLoadingMore] = useState(false);

  const [playing, setPlaying] = useState<ModerationVideo | null>(null);
  /**
   * Массовое одобрение: галочки на готовых роликах очереди и «Одобрить N».
   * Ролики одного автора часто приходят пачкой, и по одному это двадцать
   * нажатий. Снятие и удаление по-прежнему по одному: там вопрос на каждый.
   */
  const selection = useSelection<number>();
  const [bulkBusy, setBulkBusy] = useState(false);
  const [editing, setEditing] = useState<ModerationVideo | null>(null);

  const firstLoad = useRef(true);
  const requestId = useRef(0);
  const pollTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const refreshTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const queryRef = useRef(query);
  queryRef.current = query;

  const runSearch = useCallback(async (current: ModerationQuery) => {
    const id = ++requestId.current;
    const append = current.page > 1;
    if (append) setLoadingMore(true);
    else if (firstLoad.current) setView("loading");

    try {
      const page = await searchModerationVideos(current, { withPending: !append });
      if (id !== requestId.current) return;

      setVideos((prev) => (append ? [...prev, ...page.videos] : page.videos));
      setFound(page.found);
      if (!append) setPending(page.pending);
      setView("ready");
      firstLoad.current = false;
    } catch {
      if (id !== requestId.current) return;
      // Упавшая дозагрузка не уносит уже показанные карточки: экран ошибки на
      // их месте стёр бы то, что человек уже просмотрел.
      if (!append) setView("error");
      else showToast("Не удалось загрузить следующие ролики", "error");
    } finally {
      if (id === requestId.current) setLoadingMore(false);
    }
  }, [showToast]);

  // Смена вкладки или поиска начинает список заново, с первой страницы.
  useEffect(() => {
    pageRef.current = 1;
    void runSearch({ ...urlQuery, page: 1 });
  }, [urlQuery, runSearch]);

  // Ввод в поиск обновляет запрос с задержкой: запрос на каждый символ дал бы
  // залп из десятка обращений на одно слово.
  useEffect(() => {
    const timer = setTimeout(() => {
      const search = searchText.trim();
      pushedSearch.current = search;
      setUrlQuery((prev) => (prev.search === search ? prev : { ...prev, search }));
    }, SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [searchText, setUrlQuery]);

  /** Тихо перечитать первую страницу и подменить в списке то, что изменилось. */
  const refreshHead = useCallback(async () => {
    try {
      const page = await searchModerationVideos(
        { ...queryRef.current, page: 1 },
        { withPending: true },
      );
      setFound(page.found);
      setPending(page.pending);
      setVideos((prev) => {
        if (prev.length <= page.videos.length) return page.videos;
        const fresh = new Map(page.videos.map((item) => [item.id, item]));
        return prev.map((item) => fresh.get(item.id) ?? item);
      });
    } catch {
      // Молча: список на экране остаётся прежним, следующая попытка придёт
      // через POLL_INTERVAL.
    }
  }, []);

  useEffect(() => {
    function clear() {
      if (pollTimer.current) clearTimeout(pollTimer.current);
      pollTimer.current = null;
    }
    const waiting = videos.some(
      (video) => video.status !== null && IN_FLIGHT.has(video.status),
    );
    if (!waiting || document.hidden) clear();
    else pollTimer.current = setTimeout(refreshHead, POLL_INTERVAL);

    function onVisibility() {
      if (document.hidden) clear();
      else void refreshHead();
    }
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      clear();
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [videos, refreshHead]);

  /**
   * Перечитать список с форой на синхронизацию индекса: api-server пишет в
   * Typesense fire-and-forget, и сразу после PATCH оттуда приезжает ещё старый
   * документ. Карточку правим на месте, а списку даём эту паузу.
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

  const patchQuery = useCallback(
    (patch: Partial<ModerationQuery>) => {
      setQuery((prev) => ({ ...prev, ...patch, page: 1 }));
      const main = document.querySelector("main");
      (main ?? window).scrollTo({ top: 0 });
    },
    [setQuery],
  );

  // ── Решение ───────────────────────────────────────────────────

  const decide = useCallback(
    async (video: ModerationVideo, approve: boolean): Promise<boolean> => {
      if (!approve) {
        const ok = await confirm({
          title: "Снять ролик с публикации?",
          message: `«${video.title || "Без названия"}» пропадёт из ленты. Файлы останутся на месте, вернуть ролик можно тем же нажатием.`,
          confirmLabel: "Снять",
        });
        if (!ok) return false;
      }
      try {
        await setVerified(video.id, approve);
      } catch (error) {
        showToast(messageOf(error, "Не удалось изменить решение"), "error");
        return false;
      }
      // На вкладках-выборках решённый ролик из выдачи уходит: убираем его
      // сразу, иначе карточка секунду висит с кнопкой, которую уже нажали.
      const tab = queryRef.current.tab;
      const leaves = tab === "pending" || (tab === "approved" && !approve);
      if (leaves) {
        setVideos((prev) => prev.filter((item) => item.id !== video.id));
        setFound((prev) => Math.max(0, prev - 1));
      } else {
        setVideos((prev) =>
          prev.map((item) =>
            item.id === video.id ? { ...item, is_verified: approve } : item,
          ),
        );
      }
      showToast(approve ? "Ролик одобрен и попадёт в ленту" : "Ролик снят с публикации");
      refreshSoon();
      return true;
    },
    [confirm, refreshSoon, showToast],
  );

  const approveSelected = useCallback(async () => {
    const ids = [...selection.selected];
    if (!ids.length) return;
    setBulkBusy(true);
    const results = await Promise.allSettled(ids.map((id) => setVerified(id, true)));
    const okIds = new Set(ids.filter((_, index) => results[index].status === "fulfilled"));
    setBulkBusy(false);
    if (queryRef.current.tab === "pending") {
      setVideos((prev) => prev.filter((item) => !okIds.has(item.id)));
      setFound((prev) => Math.max(0, prev - okIds.size));
      setPending((prev) => (prev === null ? prev : Math.max(0, prev - okIds.size)));
    }
    showToast(
      bulkSummary(okIds.size, ids.length, "Одобрено"),
      okIds.size === ids.length ? "success" : "warning",
    );
    selection.clear();
    refreshSoon();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selection.selected, selection.clear, showToast, refreshSoon]);

  const remove = useCallback(
    async (video: ModerationVideo) => {
      const ok = await confirm({
        title: "Удалить чужой ролик?",
        message: `«${video.title || "Без названия"}» (${authorName(video)}) будет удалён вместе с файлами в хранилище. Вернуть его из админки нельзя. Чтобы просто убрать ролик из ленты, снимите его с публикации.`,
        confirmLabel: "Удалить",
        danger: true,
      });
      if (!ok) return;
      try {
        await removeModerated(video.id);
      } catch (error) {
        showToast(messageOf(error, "Не удалось удалить ролик"), "error");
        return;
      }
      setVideos((prev) => prev.filter((item) => item.id !== video.id));
      setFound((prev) => Math.max(0, prev - 1));
      showToast("Ролик удалён");
      refreshSoon();
    },
    [confirm, refreshSoon, showToast],
  );

  const ready = view === "ready";
  const empty = TAB_EMPTY[query.tab];
  const hasMore = ready && videos.length > 0 && videos.length < found;

  return (
    <>
      <div className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          {/* Вкладки — это разные выборки одной коллекции, а не разные экраны.
              «Ждут решения» первой и по умолчанию: это работа, остальное
              справка. */}
          {/* На телефоне полоса едет по горизонтали, как статусы в товарах:
              четыре вкладки в 320px не помещаются, а `<main>` режет всё, что
              шире экрана, — последней вкладки просто не было бы. */}
          <div className="flex w-full items-center gap-1 overflow-x-auto rounded-xl bg-[#f0f2f4] p-1 md:w-auto">
            {TAB_ORDER.map((tab) => {
              const on = query.tab === tab;
              return (
                <button
                  key={tab}
                  type="button"
                  aria-pressed={on}
                  onClick={() => patchQuery({ tab })}
                  className={`flex h-10 shrink-0 items-center gap-2 whitespace-nowrap rounded-lg px-3 text-sm transition-colors duration-fast ease-out md:h-9 ${
                    on
                      ? "bg-white font-semibold text-primary shadow-sm"
                      : "font-medium text-gray-600 hover:text-gray-900"
                  }`}
                >
                  {TAB_LABELS[tab]}
                  {/* Число стоит только у очереди и только когда оно есть:
                      нарисованный ноль читался бы как «всё разобрано», а
                      непосчитанное число ничем от него не отличалось бы. */}
                  {tab === "pending" && pending ? (
                    <span className="rounded-full bg-amber-500 px-1.5 text-[10px] font-bold leading-4 text-white">
                      {pending > 99 ? "99+" : formatNumber(pending)}
                    </span>
                  ) : null}
                </button>
              );
            })}
          </div>

          <div className="flex w-full items-center gap-2 md:w-auto">
            {/* Очередь общая: пока вы её читаете, соседний модератор мог
                разобрать половину. Опрос сам по себе этого не покажет, он идёт
                только пока в списке есть незакончившийся транскод.
                На телефоне — значком: подпись вместе со ссылкой рядом в 320px
                не помещается, а смысл значка «обновить» читается и без неё. */}
            <button
              type="button"
              onClick={() => void runSearch(queryRef.current)}
              aria-label="Обновить"
              title="Обновить"
              className="inline-flex size-11 shrink-0 items-center justify-center gap-2 rounded-lg border border-gray-200 text-sm font-semibold text-neutral-text-secondary transition-colors hover:bg-gray-50 md:h-10 md:w-auto md:px-4"
            >
              <span className="material-symbols-outlined text-lg">refresh</span>
              <span className="hidden md:inline">Обновить</span>
            </button>
            <Link prefetch={false}
              href="/admin/videos"
              className="inline-flex h-11 flex-1 items-center justify-center gap-2 rounded-lg border border-gray-200 px-4 text-sm font-semibold text-neutral-text-secondary transition-colors hover:bg-gray-50 md:h-10 md:flex-none"
            >
              <span className="material-symbols-outlined text-lg">video_library</span>
              Видео редакции
            </Link>
          </div>
        </div>

        {/* Что именно делает решение, по кнопке не видно: флага два, и второй
            модератору не принадлежит. Без этой оговорки «одобрил, а в ленте
            нет» превращается в сообщение об ошибке. */}
        {/* Свёрнуто: пять строк справки занимали первый экран телефона вместе
            с вкладками и поиском, а читают их один раз. */}
        <details className="rounded-xl border border-blue-100 bg-blue-50/60 px-4 py-3 text-sm text-[#3f5c7a]">
          <summary className="cursor-pointer list-none font-semibold">Как работает очередь</summary>
          <div className="mt-2 flex items-start gap-2">
          <span className="material-symbols-outlined shrink-0 text-lg text-primary">
            info
          </span>
          <p className="leading-snug">
            Здесь ролики компаний и специалистов. Одобрение снимает только запрет
            модерации: показом распоряжается автор. Если он скрыл ролик, в ленте его
            не будет и после одобрения, и такие ролики помечены «Скрыто автором».
            Снятие с публикации обратимо и файлов не трогает. Удаление сносит ролик
            из хранилища безвозвратно: это крайняя мера, а не способ убрать его из
            ленты.
          </p>
          </div>
        </details>

        <div className="flex flex-wrap items-center gap-3">
          {/* На телефоне поиск во всю ширину: `min-w` в 240px при доступных
              ~250 вылезал за экран и уезжал под обрез `<main>`. */}
          <div className="relative min-w-0 grow basis-full md:min-w-[240px] md:basis-0">
            <div className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3">
              <span className="material-symbols-outlined text-xl text-gray-400">search</span>
            </div>
            <input
              type="search"
              value={searchText}
              onChange={(event) => setSearchText(event.target.value)}
              aria-label="Поиск по роликам"
              placeholder="Поиск по названию, описанию и автору"
              className="block h-11 w-full rounded-xl border-none bg-[#f0f2f4] pl-10 pr-3 text-sm text-gray-900 placeholder:text-gray-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-primary"
            />
          </div>
          {ready && videos.length > 0 ? (
            <span className="text-xs font-semibold text-neutral-text-secondary">
              {formatNumber(found)} {pluralVideos(found)}
            </span>
          ) : null}
        </div>

        {view === "loading" ? (
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {[0, 1, 2].map((index) => (
              <div
                key={index}
                className="overflow-hidden rounded-xl border border-gray-100 bg-white shadow-sm"
              >
                <div className="aspect-video w-full animate-pulse bg-gray-200" />
                <div className="flex flex-col gap-3 p-4">
                  <div className="h-4 w-3/4 animate-pulse rounded bg-gray-200" />
                  <div className="h-3 w-1/2 animate-pulse rounded bg-gray-100" />
                  <div className="h-9 animate-pulse rounded-lg bg-gray-100" />
                </div>
              </div>
            ))}
          </div>
        ) : null}

        {ready && videos.length === 0 ? (
          <div className="flex flex-col items-center justify-center gap-4 rounded-xl border border-gray-100 bg-white py-16 text-center shadow-sm">
            <span className="material-symbols-outlined text-[52px] text-gray-300">
              {query.search ? "search_off" : "inbox"}
            </span>
            <div className="flex flex-col gap-1">
              <p className="font-semibold text-neutral-text">
                {query.search ? "Ничего не найдено" : empty.title}
              </p>
              <p className="max-w-md text-sm text-neutral-text-secondary">
                {query.search
                  ? "Попробуйте изменить запрос или выбрать другую вкладку."
                  : empty.text}
              </p>
            </div>
          </div>
        ) : null}

        {view === "error" ? (
          <div className="flex flex-col items-center justify-center gap-4 rounded-xl border border-gray-100 bg-white py-16 text-center shadow-sm">
            <span className="material-symbols-outlined text-5xl text-red-400">cloud_off</span>
            <div className="flex flex-col gap-1">
              <p className="font-semibold text-neutral-text">Не удалось загрузить ролики</p>
              <p className="text-sm text-neutral-text-secondary">
                Проверьте соединение и попробуйте снова.
              </p>
            </div>
            <button
              type="button"
              onClick={() => void runSearch(query)}
              className="flex items-center gap-2 text-sm font-semibold text-primary transition-colors hover:text-primary-dark"
            >
              <span className="material-symbols-outlined text-lg">refresh</span>
              Повторить
            </button>
          </div>
        ) : null}

        {ready && videos.length > 0 ? (
          <>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
              {videos.map((video) => (
                <ModerationCard
                  key={video.id}
                  video={video}
                  onPlay={setPlaying}
                  onDecide={(item, approve) => void decide(item, approve)}
                  onEdit={setEditing}
                  onDelete={(item) => void remove(item)}
                  selectable={query.tab === "pending"}
                  selected={selection.has(video.id)}
                  onToggleSelect={() => selection.toggle(video.id)}
                />
              ))}
            </div>

            <SelectionBar
              count={selection.selected.size}
              words={["ролик", "ролика", "роликов"]}
              busy={bulkBusy}
              onClear={selection.clear}
              onSelectAll={() =>
                selection.selectAll(
                  videos.filter((item) => item.status === "ready" && !item.is_verified).map((item) => item.id),
                )
              }
            >
              <SelectionAction icon="check" label="Одобрить" primary disabled={bulkBusy} onClick={() => void approveSelected()} />
            </SelectionBar>

            {hasMore ? (
              <div className="flex justify-center pb-4">
                <button
                  type="button"
                  disabled={loadingMore}
                  onClick={() => {
                    pageRef.current += 1;
                    void runSearch({ ...urlQuery, page: pageRef.current });
                  }}
                  className="inline-flex h-10 items-center justify-center gap-2 rounded-lg border border-gray-200 bg-white px-5 text-sm font-semibold text-neutral-text-secondary transition-colors hover:bg-gray-50 disabled:opacity-50"
                >
                  <span className="material-symbols-outlined text-lg">
                    keyboard_arrow_down
                  </span>
                  {loadingMore
                    ? "Загружаем"
                    : `Показать ещё ${Math.min(PAGE_SIZE, found - videos.length)}`}
                </button>
              </div>
            ) : null}
          </>
        ) : null}
      </div>

      {/* Решение принимается прямо из плеера: модератор смотрит ролик и тут же
          размечает его, не закрывая окно и не разыскивая карточку в сетке. */}
      <PlayerModal
        video={playing}
        onClose={() => setPlaying(null)}
        subtitle={playing ? authorName(playing) : undefined}
        actions={
          playing ? (
            <div className="flex items-center justify-end gap-2">
              {playing.is_verified ? (
                <button
                  type="button"
                  onClick={async () => {
                    if (await decide(playing, false)) setPlaying(null);
                  }}
                  className="inline-flex h-10 items-center justify-center gap-2 rounded-lg border border-white/20 px-4 text-sm font-bold text-white/80 transition-colors hover:bg-white/10"
                >
                  <span className="material-symbols-outlined text-lg">block</span>
                  Снять с публикации
                </button>
              ) : (
                <button
                  type="button"
                  onClick={async () => {
                    if (await decide(playing, true)) setPlaying(null);
                  }}
                  className="inline-flex h-10 items-center justify-center gap-2 rounded-lg bg-primary px-5 text-sm font-bold text-white transition-colors hover:bg-primary-dark"
                >
                  <span className="material-symbols-outlined text-lg">check</span>
                  Одобрить
                </button>
              )}
            </div>
          ) : null
        }
      />

      {/* Та же форма, что правит свои ролики в кабинете: другая ручка и подпись
          автора над полями, всё остальное совпадает. */}
      <EditSheet
        video={editing}
        onClose={() => setEditing(null)}
        persist={updateModerated}
        note={editing ? `Автор: ${authorName(editing)}` : undefined}
        onSaved={(id, patch) => {
          setVideos((prev) =>
            prev.map((item) => (item.id === id ? { ...item, ...patch } : item)),
          );
          showToast("Карточка обновлена");
          refreshSoon();
        }}
      />
    </>
  );
}

function messageOf(error: unknown, fallback: string): string {
  return error instanceof Error && error.message ? error.message : fallback;
}
