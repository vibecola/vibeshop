"use client";

import { useEffect, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { SaveBar } from "@/components/cabinet/SaveBar";
import { useHoldDrag } from "@/components/cabinet/useHoldDrag";
import { usePhone } from "@/components/cabinet/usePhone";
import { useUnsavedGuard } from "@/components/cabinet/useUnsavedGuard";
import { useToast } from "@/components/ui/Toast";
import {
  loadPriority,
  sameOrder,
  savePriority,
  searchCandidates,
  type PriorityCard,
  type PriorityScope,
} from "@/lib/admin-priority";

/**
 * Очередь приоритета: слева порядок выдачи, справа поиск того, кого добавить.
 *
 * Один экран на специалистов и на компании: чем они различаются, написано в
 * `lib/admin-priority.ts`. Здесь — только поведение, и оно у них было
 * одинаковым уже в оригинале, вплоть до задержки поиска в 280 мс.
 *
 * Отличия от ванильной версии:
 *
 *  • **перенос — `useHoldDrag`, а не `draggable="true"`.** Событий HTML5-переноса
 *    на телефоне нет вовсе: карточка там не двигалась, и оставались стрелки.
 *    Хук общий с порядком характеристик товара и фотографий проекта, второй
 *    реализации жеста в сервисе быть не должно. Мышью берут за ручку, пальцем —
 *    за карточку с удержанием;
 *  • **панель кандидатов не перезапрашивается на каждое добавление.** Уже
 *    выбранные отсеиваются из показа на месте: оригинал ради этого ходил в
 *    Typesense после каждого нажатия, хотя ответ уже лежал в памяти;
 *  • **у поиска есть номер запроса**, и применяется только последний ответ.
 *
 * Что оставлено как было: отметка «не сохранено» — это сравнение порядка со
 * снимком, а не флаг (флаг разъезжается с правдой, стоит человеку вернуть
 * карточку на место руками), и уход со страницы с несохранённым порядком
 * спрашивает `useUnsavedGuard`.
 *
 * На телефоне (`usePhone`) дерево другое, а поведение то же:
 *
 *  • панель кандидатов — шторка за кнопкой «Добавить» над очередью: рядом с
 *    очередью ей места нет, а под очередью до неё было не долистать;
 *  • «Сохранить»/«Отменить» — липкая `SaveBar` внизу, как у формы профиля:
 *    кнопки в шапке секции уезжали за первый экран вместе с «Не сохранено»;
 *  • три кнопки строки — одно меню «⋯» в шторке: на 320px они оставляли
 *    названию двадцать пикселей. Перенос удержанием остаётся как был.
 */

const SEARCH_DEBOUNCE_MS = 280;
/** Запасной шаг переноса: карточек меньше двух — мерить нечего. */
const FALLBACK_STEP = 76;

type ListState = "loading" | "list" | "empty" | "error";
type CandidateState = "loading" | "results" | "empty" | "error";

export type BoardStatus = { count: number; dirty: boolean; loading: boolean };

export function PriorityBoard<TDoc>({
  scope,
  active = true,
  onStatus,
}: {
  scope: PriorityScope<TDoc>;
  /**
   * Виден ли экран сейчас. У специалистов их два, по роли, и кандидатов
   * невидимой половины не ищут: очередь ей нужна ради счётчика на вкладке, а
   * поиск — только когда на него смотрят.
   */
  active?: boolean;
  onStatus?: (status: BoardStatus) => void;
}) {
  const toast = useToast();
  const { copy } = scope;

  const [items, setItems] = useState<PriorityCard[]>([]);
  const [saved, setSaved] = useState<PriorityCard[]>([]);
  const [listState, setListState] = useState<ListState>("loading");
  const [saving, setSaving] = useState(false);

  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [candidates, setCandidates] = useState<PriorityCard[]>([]);
  const [candidateState, setCandidateState] = useState<CandidateState>("loading");

  const [announcement, setAnnouncement] = useState("");
  const [reload, setReload] = useState(0);

  const phone = usePhone();
  const [addOpen, setAddOpen] = useState(false);
  /** Строка, чьё меню «⋯» открыто; `null` — закрыто. */
  const [menuIndex, setMenuIndex] = useState<number | null>(null);
  // Пока шторка меню уезжает, индекса уже нет — держим последнюю карточку,
  // иначе из-под пальца уезжала бы пустая рамка.
  const menuShown = useRef<{ card: PriorityCard; index: number } | null>(null);
  const menuCard = menuIndex !== null ? items[menuIndex] : undefined;
  if (menuCard && menuIndex !== null) menuShown.current = { card: menuCard, index: menuIndex };
  const menu = menuShown.current;

  const dirty = !sameOrder(items, saved);
  const selected = new Set(items.map((item) => item.id));
  const shown = candidates.filter((candidate) => !selected.has(candidate.id));

  useEffect(() => {
    let alive = true;
    setListState("loading");
    void (async () => {
      try {
        const loaded = await loadPriority(scope);
        if (!alive) return;
        setItems(loaded);
        setSaved(loaded);
        setListState(loaded.length ? "list" : "empty");
      } catch {
        if (alive) setListState("error");
      }
    })();
    return () => {
      alive = false;
    };
    // `scope` — константа модуля или объект, собранный один раз на монтировании
    // страницы: в зависимостях достаточно его адреса сохранения.
  }, [scope, reload]);

  useEffect(() => {
    const timer = setTimeout(() => setDebouncedQuery(query.trim()), SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [query]);

  useEffect(() => {
    if (!active) return;
    let alive = true;
    setCandidateState("loading");
    void (async () => {
      try {
        const found = await searchCandidates(scope, debouncedQuery);
        if (!alive) return;
        setCandidates(found);
        setCandidateState("results");
      } catch {
        if (alive) setCandidateState("error");
      }
    })();
    return () => {
      alive = false;
    };
  }, [scope, debouncedQuery, active, reload]);

  useEffect(() => {
    onStatus?.({ count: items.length, dirty, loading: listState === "loading" });
  }, [onStatus, items.length, dirty, listState]);

  // Уход с несохранённым порядком спрашивает общая защита. Досок на экране
  // специалистов две, и спрашивает из них одна: это хук разводит сам.
  useUnsavedGuard(dirty);

  function announce(message: string) {
    // Пустая строка между сообщениями: два одинаковых подряд читалка иначе
    // произносит один раз.
    setAnnouncement("");
    requestAnimationFrame(() => setAnnouncement(message));
  }

  function move(from: number, to: number) {
    if (from === to || from < 0 || to < 0 || from >= items.length || to >= items.length) {
      return;
    }
    const next = [...items];
    const [moved] = next.splice(from, 1);
    next.splice(to, 0, moved);
    setItems(next);
    announce(`${moved.title} теперь на позиции ${to + 1}`);
  }

  function remove(index: number) {
    const removed = items[index];
    if (!removed) return;
    setItems(items.filter((_, i) => i !== index));
    announce(`${removed.title} ${copy.removedWord} из приоритета`);
  }

  function add(card: PriorityCard) {
    if (selected.has(card.id)) return;
    setItems([...items, card]);
    announce(`${card.title} ${copy.addedWord} на позицию ${items.length + 1}`);
  }

  async function save() {
    if (!dirty || saving) return;
    setSaving(true);
    try {
      const error = await savePriority(
        scope,
        items.map((item) => item.id),
      );
      if (error) {
        toast(error, "error");
        return;
      }
      setSaved(items);
      toast(copy.savedToast, "success");
      announce("Порядок сохранён");
    } finally {
      setSaving(false);
    }
  }

  function cancel() {
    if (!dirty || saving) return;
    setItems(saved);
    announce("Восстановлен сохранённый порядок");
  }

  // ─── Перенос ───────────────────────────────────────────────────────────
  const rowRefs = useRef<(HTMLElement | null)[]>([]);
  const stepRef = useRef(FALLBACK_STEP);
  const [drop, setDrop] = useState<{ to: number; dy: number }>({ to: -1, dy: 0 });

  const { dragIndex, begin } = useHoldDrag({
    onLift: () => {
      const first = rowRefs.current[0];
      const second = rowRefs.current[1];
      stepRef.current =
        first && second
          ? Math.abs(second.offsetTop - first.offsetTop) || FALLBACK_STEP
          : (first?.offsetHeight ?? FALLBACK_STEP);
      setDrop({ to: -1, dy: 0 });
    },
    onMove: (from, delta) => {
      const step = stepRef.current || FALLBACK_STEP;
      const to = Math.min(items.length - 1, Math.max(0, from + Math.round(delta.y / step)));
      setDrop((prev) => (prev.to === to && prev.dy === delta.y ? prev : { to, dy: delta.y }));
    },
    onDrop: (from) => {
      if (drop.to >= 0) move(from, drop.to);
      setDrop({ to: -1, dy: 0 });
    },
    onCancel: () => setDrop({ to: -1, dy: 0 }),
  });

  const dragging = dragIndex >= 0;

  // Поиск и список кандидатов описаны один раз: на широком экране они стоят в
  // панели справа, на телефоне — в шторке за кнопкой «Добавить».
  const searchField = (
    <label className="relative block">
      <span className="sr-only">{copy.searchLabel}</span>
      <span className="pointer-events-none absolute inset-y-0 left-3 flex items-center text-gray-400">
        <span className="material-symbols-outlined text-xl">search</span>
      </span>
      <input
        type="search"
        autoComplete="off"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        placeholder={copy.searchPlaceholder}
        className="w-full rounded-xl border-0 bg-[#f2f4f6] py-3 pl-10 pr-10 text-sm text-gray-900 outline-none transition-all placeholder:text-gray-400 focus:bg-white focus:ring-2 focus:ring-primary"
      />
      {candidateState === "loading" ? (
        <span className="absolute inset-y-0 right-3 flex items-center text-primary">
          <span className="material-symbols-outlined animate-spin text-lg">progress_activity</span>
        </span>
      ) : null}
    </label>
  );

  const candidateList = (
    <>
      {candidateState === "loading" ? (
        <div className="space-y-2 p-1">
          {Array.from({ length: 4 }, (_, index) => (
            <div key={index} className="flex animate-pulse items-center gap-3 rounded-xl p-3">
              <div
                className={`size-10 bg-gray-200 ${copy.round ? "rounded-full" : "rounded-xl"}`}
              />
              <div className="flex-1 space-y-2">
                <div className="h-3 w-1/2 rounded bg-gray-200" />
                <div className="h-2.5 w-3/4 rounded bg-gray-100" />
              </div>
            </div>
          ))}
        </div>
      ) : null}

      {candidateState === "error" ? (
        <div className="px-5 py-10 text-center">
          <span className="material-symbols-outlined text-3xl text-red-400">error_outline</span>
          <p className="mt-2 text-sm font-semibold text-neutral-text">Не удалось выполнить поиск</p>
          <button
            type="button"
            onClick={() => setReload((value) => value + 1)}
            className="mt-2 text-xs font-bold text-primary"
          >
            Повторить
          </button>
        </div>
      ) : null}

      {candidateState === "results" && shown.length === 0 ? (
        <div className="px-5 py-12 text-center">
          <span className="material-symbols-outlined text-[34px] text-gray-300">
            {copy.candidateEmptyIcon}
          </span>
          <p className="mt-2 text-sm font-semibold text-neutral-text">{copy.candidateEmptyTitle}</p>
          <p className="mt-1 text-xs leading-5 text-gray-400">Попробуйте изменить запрос.</p>
        </div>
      ) : null}

      {candidateState === "results" && shown.length > 0 ? (
        <div className="space-y-1" aria-live="polite">
          {shown.map((candidate) => (
            <button
              key={candidate.id}
              type="button"
              onClick={() => add(candidate)}
              className={`group flex w-full items-center gap-3 rounded-xl p-2.5 text-left transition-colors focus:outline-none focus:ring-2 focus:ring-primary ${copy.hoverClass}`}
            >
              <Thumb card={candidate} round={copy.round} icon={copy.placeholderIcon} small />
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-semibold text-gray-800 transition-colors group-hover:text-primary">
                  {candidate.title}
                </span>
                <span className="mt-0.5 block truncate text-xs text-neutral-text-secondary">
                  {candidate.subtitle}
                </span>
              </span>
              <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-gray-100 text-gray-500 transition-colors group-hover:bg-primary group-hover:text-white">
                <span className="material-symbols-outlined text-lg">add</span>
              </span>
            </button>
          ))}
        </div>
      ) : null}
    </>
  );

  return (
    <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_360px]">
      {phone ? (
        <button
          type="button"
          onClick={() => setAddOpen(true)}
          className="flex h-11 w-full items-center justify-center gap-2 rounded-xl bg-primary text-sm font-bold text-white shadow-sm transition-[background-color,scale] duration-fast ease-settle active:scale-95"
        >
          <span className="material-symbols-outlined text-xl">{copy.addIcon}</span>
          {copy.addTitle}
        </button>
      ) : null}
      <section className="min-w-0 overflow-hidden rounded-2xl border border-gray-200 bg-white shadow-sm">
        <header className="flex flex-col gap-4 border-b border-gray-100 px-4 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-6 sm:py-5">
          <div>
            <div className="flex items-center gap-2">
              <p className={`text-xs font-bold uppercase tracking-[.16em] ${copy.kickerClass}`}>
                {copy.kicker}
              </p>
              {dirty ? (
                <span className="rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-700">
                  Не сохранено
                </span>
              ) : null}
            </div>
            <h2 className="mt-1 text-xl font-bold text-neutral-text">Порядок в выдаче</h2>
            <p className="mt-1 text-sm text-neutral-text-secondary">
              {phone
                ? "Удерживайте карточку, чтобы перетащить, или откройте меню «⋯»."
                : "Перетащите карточку или используйте стрелки."}
            </p>
          </div>
          {/* На телефоне сохранение — липкая полоса внизу, см. шапку файла. */}
          {phone ? null : (
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={cancel}
                disabled={!dirty || saving}
                className="inline-flex h-10 items-center justify-center rounded-xl border border-gray-200 px-3.5 text-sm font-semibold text-gray-600 transition-colors hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-40"
              >
                Отменить
              </button>
              <button
                type="button"
                onClick={save}
                disabled={!dirty || saving || listState === "loading"}
                className="inline-flex h-10 items-center justify-center gap-2 rounded-xl bg-primary px-4 text-sm font-semibold text-white shadow-sm transition-colors hover:bg-primary-dark disabled:cursor-not-allowed disabled:bg-gray-300 disabled:shadow-none"
              >
                <span
                  className={`material-symbols-outlined text-lg ${saving ? "animate-spin" : ""}`}
                >
                  {saving ? "progress_activity" : "save"}
                </span>
                {saving ? "Сохраняем..." : copy.saveLabel}
              </button>
            </div>
          )}
        </header>

        <div className="px-4 py-4 sm:px-6 sm:py-5">
          <div className="mb-4 flex items-center justify-between gap-3">
            <p className="text-sm text-neutral-text-secondary">
              В приоритете: <span className="font-bold text-neutral-text">{items.length}</span>
            </p>
            <p className="hidden items-center gap-1.5 text-xs text-gray-400 sm:flex">
              <span className="material-symbols-outlined text-base">drag_indicator</span>
              Первые показываются выше
            </p>
          </div>

          {listState === "loading" ? (
            <div className="space-y-3" aria-label="Загрузка очереди">
              {Array.from({ length: 4 }, (_, index) => (
                <div
                  key={index}
                  className="flex animate-pulse items-center gap-3 rounded-xl border border-gray-100 p-3.5"
                >
                  <div className="size-8 rounded-lg bg-gray-100" />
                  <div
                    className={`size-11 bg-gray-200 ${copy.round ? "rounded-full" : "rounded-xl"}`}
                  />
                  <div className="flex-1 space-y-2">
                    <div className="h-3 w-1/3 rounded bg-gray-200" />
                    <div className="h-3 w-1/2 rounded bg-gray-100" />
                  </div>
                </div>
              ))}
            </div>
          ) : null}

          {listState === "error" ? (
            <div className="rounded-2xl border border-red-100 bg-red-50 px-5 py-10 text-center">
              <span className="material-symbols-outlined text-3xl text-red-500">cloud_off</span>
              <p className="mt-2 font-semibold text-red-900">Не удалось загрузить очередь</p>
              <button
                type="button"
                onClick={() => setReload((value) => value + 1)}
                className="mt-3 text-sm font-bold text-red-700 transition-colors hover:text-red-900"
              >
                Попробовать снова
              </button>
            </div>
          ) : null}

          {listState !== "loading" && listState !== "error" && items.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-gray-200 bg-gray-50/70 px-6 py-14 text-center">
              <div className="mx-auto flex size-14 items-center justify-center rounded-2xl bg-white text-gray-400 shadow-sm ring-1 ring-gray-100">
                <span className="material-symbols-outlined text-[28px]">{copy.emptyIcon}</span>
              </div>
              <h3 className="mt-4 font-bold text-neutral-text">{copy.emptyTitle}</h3>
              <p className="mx-auto mt-1 max-w-sm text-sm leading-6 text-neutral-text-secondary">
                {copy.emptyText}
              </p>
            </div>
          ) : null}

          {listState !== "loading" && listState !== "error" && items.length > 0 ? (
            // `touch-action` включается только на время переноса: поставленный
            // заранее, он убил бы прокрутку списка целиком.
            <div
              className="relative space-y-2.5"
              aria-live="polite"
              style={dragging ? { touchAction: "none", userSelect: "none" } : undefined}
            >
              {items.map((item, index) => {
                const lifted = dragIndex === index;
                const badges = item.badges.length
                  ? item.badges.map((badge) => (
                      <span
                        key={badge.label}
                        className={`inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[10px] font-semibold ${badge.className}`}
                      >
                        <span className="material-symbols-outlined text-[12px]">{badge.icon}</span>
                        {badge.label}
                      </span>
                    ))
                  : null;
                let shift = 0;
                if (dragging && !lifted && drop.to >= 0) {
                  if (dragIndex < drop.to && index > dragIndex && index <= drop.to) shift = -1;
                  if (dragIndex > drop.to && index < dragIndex && index >= drop.to) shift = 1;
                }

                return (
                  <article
                    key={item.id}
                    ref={(node) => {
                      rowRefs.current[index] = node;
                    }}
                    onPointerDown={(event) => {
                      const fromHandle = !!(event.target as HTMLElement | null)?.closest?.(
                        "[data-drag-handle]",
                      );
                      // Мышью — только за ручку: захват всей карточки отнял бы
                      // у кнопок нажатие. Пальцем — за карточку целиком, там
                      // захват отделён от касания удержанием.
                      if (event.pointerType === "mouse" && !fromHandle) return;
                      if ((event.target as HTMLElement | null)?.closest?.("button[data-action]")) {
                        return;
                      }
                      begin(event, index, fromHandle);
                    }}
                    style={
                      lifted
                        ? { transform: `translateY(${drop.dy}px) scale(1.02)`, zIndex: 20 }
                        : {
                            transform: `translateY(${shift * stepRef.current}px)`,
                            transition: "transform var(--duration-base) var(--ease-settle)",
                          }
                    }
                    className={`relative flex items-center gap-2.5 rounded-xl border bg-white p-2.5 sm:gap-3.5 sm:p-3 ${
                      lifted
                        ? "border-primary shadow-[0_12px_28px_rgba(17,20,24,.2)]"
                        : "border-gray-200 hover:border-gray-300 hover:shadow-sm"
                    }`}
                  >
                    <button
                      type="button"
                      data-drag-handle=""
                      tabIndex={-1}
                      aria-label={`Перетащить: ${item.title}`}
                      title="Тяните, чтобы переставить"
                      className={`hidden size-7 shrink-0 cursor-grab touch-none items-center justify-center rounded-lg transition-colors hover:bg-gray-100 active:cursor-grabbing sm:flex ${
                        lifted ? "text-primary" : "text-gray-300 hover:text-gray-500"
                      }`}
                    >
                      <span className="material-symbols-outlined text-xl">drag_indicator</span>
                    </button>

                    {/* На телефоне номер сидит на углу превью, а не отдельной
                        колонкой: в строке 320px каждая колонка отнимает у
                        названия по 30px, и с отдельным номером ему оставалось
                        около 100. */}
                    <span
                      className={`hidden size-8 shrink-0 items-center justify-center rounded-lg text-sm font-bold sm:flex ${copy.rankClass}`}
                    >
                      {index + 1}
                    </span>

                    <span className="relative shrink-0">
                      <Thumb card={item} round={copy.round} icon={copy.placeholderIcon} />
                      <span
                        className={`absolute -left-1.5 -top-1.5 flex size-5 items-center justify-center rounded-md text-[11px] font-bold ring-2 ring-white sm:hidden ${copy.rankClass}`}
                      >
                        {index + 1}
                      </span>
                    </span>

                    <span className="min-w-0 flex-1">
                      <span className="flex min-w-0 items-center gap-2">
                        {/* На телефоне название переносится на вторую строку:
                          места на одну у него там нет. */}
                        <span
                          className={`text-sm font-bold text-neutral-text ${
                            phone ? "line-clamp-2" : "truncate"
                          }`}
                        >
                          {item.title}
                        </span>
                        {badges && !phone ? (
                          <span className="flex shrink-0 items-center gap-1">{badges}</span>
                        ) : null}
                      </span>
                      <span className="mt-0.5 block truncate text-xs text-neutral-text-secondary">
                        {item.subtitle}
                      </span>
                      {badges && phone ? (
                        <span className="mt-1 flex flex-wrap items-center gap-1">{badges}</span>
                      ) : null}
                    </span>

                    {phone ? (
                      <button
                        type="button"
                        data-action="menu"
                        onClick={() => setMenuIndex(index)}
                        aria-label={`Действия: ${item.title}`}
                        className="-mr-1.5 flex size-10 shrink-0 items-center justify-center rounded-lg text-gray-500 transition-colors active:bg-gray-100"
                      >
                        <span className="material-symbols-outlined text-[22px]">more_horiz</span>
                      </button>
                    ) : (
                      <span className="flex shrink-0 items-center gap-0.5">
                        <button
                          type="button"
                          data-action="up"
                          disabled={index === 0}
                          onClick={() => move(index, index - 1)}
                          aria-label="Переместить выше"
                          className="flex size-8 items-center justify-center rounded-lg text-gray-400 transition-colors hover:bg-gray-100 hover:text-gray-700 disabled:opacity-25"
                        >
                          <span className="material-symbols-outlined text-[19px]">
                            keyboard_arrow_up
                          </span>
                        </button>
                        <button
                          type="button"
                          data-action="down"
                          disabled={index === items.length - 1}
                          onClick={() => move(index, index + 1)}
                          aria-label="Переместить ниже"
                          className="flex size-8 items-center justify-center rounded-lg text-gray-400 transition-colors hover:bg-gray-100 hover:text-gray-700 disabled:opacity-25"
                        >
                          <span className="material-symbols-outlined text-[19px]">
                            keyboard_arrow_down
                          </span>
                        </button>
                        <button
                          type="button"
                          data-action="remove"
                          onClick={() => remove(index)}
                          aria-label="Убрать из приоритета"
                          className="flex size-8 items-center justify-center rounded-lg text-gray-400 transition-colors hover:bg-red-50 hover:text-red-600"
                        >
                          <span className="material-symbols-outlined text-lg">close</span>
                        </button>
                      </span>
                    )}
                  </article>
                );
              })}
            </div>
          ) : null}
        </div>
      </section>

      {phone ? null : (
        <aside className="overflow-hidden rounded-2xl border border-gray-200 bg-white shadow-sm xl:sticky xl:top-6">
          <header className="border-b border-gray-100 px-5 py-5">
            <div className="mb-4 flex items-center gap-3">
              <span
                className={`flex size-10 items-center justify-center rounded-xl ${copy.addIconClass}`}
              >
                <span className="material-symbols-outlined text-[21px]">{copy.addIcon}</span>
              </span>
              <div>
                <h2 className="font-bold text-neutral-text">{copy.addTitle}</h2>
                <p className="text-xs text-neutral-text-secondary">{copy.addCaption}</p>
              </div>
            </div>
            {searchField}
          </header>

          <div className="max-h-[560px] overflow-y-auto p-3">{candidateList}</div>
        </aside>
      )}

      {phone ? (
        <>
          <SaveBar dirty={dirty} saving={saving} onSave={save} onCancel={cancel} />

          {/* Шторка не закрывается после добавления: кандидатов обычно берут
            несколько подряд, а выбранный и так пропадает из списка. */}
          <BottomSheet
            open={addOpen}
            onClose={() => setAddOpen(false)}
            title={copy.addTitle}
            subtitle={copy.addCaption}
            toolbar={searchField}
          >
            {candidateList}
          </BottomSheet>

          <BottomSheet
            open={menuIndex !== null}
            onClose={() => setMenuIndex(null)}
            title={menu?.card.title ?? ""}
            subtitle={menu ? `Позиция ${menu.index + 1} из ${items.length}` : undefined}
          >
            <ul className="-mx-1 flex flex-col">
              {[
                {
                  key: "up",
                  label: "Выше",
                  icon: "keyboard_arrow_up",
                  disabled: !menu || menu.index === 0,
                  run: () => menu && move(menu.index, menu.index - 1),
                },
                {
                  key: "down",
                  label: "Ниже",
                  icon: "keyboard_arrow_down",
                  disabled: !menu || menu.index >= items.length - 1,
                  run: () => menu && move(menu.index, menu.index + 1),
                },
                {
                  key: "remove",
                  label: "Убрать из приоритета",
                  icon: "close",
                  danger: true,
                  disabled: !menu,
                  run: () => menu && remove(menu.index),
                },
              ].map((action) => (
                <li key={action.key}>
                  <button
                    type="button"
                    disabled={action.disabled}
                    onClick={() => {
                      setMenuIndex(null);
                      action.run();
                    }}
                    className={`flex min-h-[52px] w-full items-center gap-3 rounded-xl px-3 py-2 text-left text-[15px] font-semibold transition-colors active:bg-gray-100 disabled:opacity-40 ${
                      action.danger ? "text-red-600" : "text-neutral-text"
                    }`}
                  >
                    <span
                      className={`material-symbols-outlined text-[22px] ${
                        action.danger ? "text-red-500" : "text-neutral-text-secondary"
                      }`}
                    >
                      {action.icon}
                    </span>
                    {action.label}
                  </button>
                </li>
              ))}
            </ul>
          </BottomSheet>
        </>
      ) : null}

      <p className="sr-only" aria-live="polite">
        {announcement}
      </p>
    </div>
  );
}

function Thumb({
  card,
  round,
  icon,
  small = false,
}: {
  card: PriorityCard;
  round: boolean;
  icon: string;
  small?: boolean;
}) {
  const size = small ? "size-10" : "size-11";
  const shape = round ? "rounded-full" : "rounded-xl";
  if (card.image) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img
        src={card.image}
        alt=""
        className={`${size} ${shape} shrink-0 border border-gray-100 bg-white ${
          round ? "object-cover" : "object-contain p-1"
        }`}
      />
    );
  }
  return (
    <span
      className={`${size} ${shape} flex shrink-0 items-center justify-center bg-gray-100 text-gray-400`}
    >
      <span className="material-symbols-outlined text-[22px]">{icon}</span>
    </span>
  );
}
