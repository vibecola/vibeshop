"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { CategorySheet } from "@/components/catalog-import/CategorySheet";
import { Icon } from "@/components/icons/Icon";
import { useToast } from "@/components/ui/Toast";
import type { ImportScope } from "@/lib/catalog-import-scope";
import {
  buildCategoryTree,
  fetchCatalogCategories,
  splitSourcePath,
  type CatalogCategory,
} from "@/lib/category-mappings";
import {
  fetchPlacement,
  followFolder,
  placeGroups,
  type PlacementCard,
  type PlacementOverview,
  type PlacementSuggestion,
} from "@/lib/category-placement";
import {
  followedToast,
  leafName,
  matchedHint,
  num,
  placeButtonLabel,
  placedToast,
  products,
  progress,
  remainingLabel,
  unsuggestedTitle,
} from "@/lib/category-placement-logic";

/**
 * Разложить по полкам: товары папки, которую положили в общий раздел.
 *
 * Отдельная страница, а не шторка: это рабочая сессия на десятки товаров, её
 * прерывают и к ней возвращаются. Один экран на кабинет и админку, различие —
 * `ImportScope`.
 *
 * Человек всегда знает три вещи: сколько уже на полках (полоса сверху), что
 * сделает кнопка (в ней полка и число) и что случилось (уведомление и строка с
 * «Отменить» на месте карточки). После каждой записи обзор перечитывается с
 * сервера: счётчики не собираются из локальных догадок.
 *
 * Экран объясняет себя сам, до первой карточки: откуда взялась задача (папка
 * положена в раздел целиком), чем это плохо (покупатели ищут на полках) и что
 * делать (подтвердить подобранные полки, выбрать остальные). Сюда приходят по
 * жёлтой карточке с пульта, не читая инструкцию, и слова «раздел» и «полка»
 * человек видит впервые здесь.
 */

type Props = {
  scope: ImportScope;
  /** Нормализованный ключ папки, как в очереди (`source_path_norm`). */
  folder: string;
  breadcrumbs?: React.ReactNode;
};

type Done = { key: string; groupIds: number[]; path: string; count: number };

/** Сколько «Отменить» висит на месте разложенной карточки. */
const UNDO_MS = 10_000;
/**
 * Сколько строк карточки видно без раскрытия. Названия показываем сразу, а не
 * рядом миниатюр: у выгрузок картинки часто нет, и ряд серых квадратов ничего
 * не говорил о том, что именно ляжет на полку.
 */
const ROWS = 4;

export function PlacementBoard({ scope, folder, breadcrumbs }: Props) {
  const toast = useToast();
  const [overview, setOverview] = useState<PlacementOverview | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<Done[]>([]);
  const [flat, setFlat] = useState<CatalogCategory[]>([]);
  const [picking, setPicking] = useState<PlacementCard | null>(null);
  const timers = useRef(new Map<string, ReturnType<typeof setTimeout>>());

  const load = useCallback(async () => {
    try {
      setOverview(await fetchPlacement(scope, folder));
      setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось получить товары папки.");
    }
  }, [scope, folder]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    let stopped = false;
    void fetchCatalogCategories()
      .then((list) => {
        if (!stopped) setFlat(list);
      })
      .catch(() => {
        if (!stopped) setFlat([]);
      });
    return () => {
      stopped = true;
    };
  }, []);

  useEffect(() => {
    const pending = timers.current;
    return () => {
      for (const timer of pending.values()) clearTimeout(timer);
    };
  }, []);

  const tree = useMemo(() => buildCategoryTree(flat), [flat]);

  async function place(groupIds: number[], categoryId: number, key: string) {
    setBusy(true);
    try {
      const result = await placeGroups(scope.placementEndpoint, groupIds, categoryId);
      const path = result.category?.path ?? "";
      toast(placedToast(result.moved, path));
      setDone((prev) => [...prev.filter((item) => item.key !== key), { key, groupIds, path, count: result.moved }]);
      clearTimeout(timers.current.get(key));
      timers.current.set(
        key,
        setTimeout(() => {
          setDone((prev) => prev.filter((item) => item.key !== key));
          timers.current.delete(key);
        }, UNDO_MS),
      );
      await load();
    } catch (e) {
      toast(e instanceof Error ? e.message : "Не удалось разложить. Товары остались в разделе.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function undo(entry: Done) {
    setBusy(true);
    try {
      const result = await followFolder(scope.placementEndpoint, entry.groupIds);
      clearTimeout(timers.current.get(entry.key));
      timers.current.delete(entry.key);
      setDone((prev) => prev.filter((item) => item.key !== entry.key));
      toast(followedToast(result.moved));
      await load();
    } catch (e) {
      toast(e instanceof Error ? e.message : "Не удалось отменить. Товары остались на полке.", "error");
    } finally {
      setBusy(false);
    }
  }

  const sourceParts = overview ? splitSourcePath(overview.folder.source_path_raw) : [];
  const sectionName = overview?.section ? leafName(overview.section.path) : "";
  const working = Boolean(overview?.section && !overview.section.is_leaf);

  return (
    <div className="mx-auto flex w-full max-w-5xl flex-col gap-6 px-4 py-6 sm:py-8">
      {breadcrumbs}

      <header className="min-w-0">
        <a
          href={scope.mappingHref}
          className="mb-3 inline-flex items-center gap-1.5 text-sm font-bold text-primary hover:underline"
        >
          <Icon name="arrow_back" className="text-lg" />
          К папкам выгрузки
        </a>
        <h1 className="text-2xl font-bold leading-tight text-neutral-text sm:text-3xl">Разложить по полкам</h1>
        {working && overview ? (
          <p className="mt-2 max-w-2xl text-[15px] leading-relaxed text-neutral-text-secondary">
            Папка положена в раздел «{sectionName}» целиком, а раздел общий. Покупатели ищут товары на
            полках внутри него. Укажите полку для каждого товара, и его станет видно.
          </p>
        ) : null}
        {overview ? (
          <div className="mt-4 flex flex-wrap items-stretch gap-2">
            <Chip label="Папка выгрузки" icon="folder" value={sourceParts.join(" › ")} />
            <span className="hidden items-center text-gray-300 sm:flex">
              <Icon name="arrow_forward" className="text-xl" />
            </span>
            <Chip
              label={working ? "Раздел каталога" : "Категория каталога"}
              icon={working ? "section" : "shelf"}
              value={overview.section?.path ?? overview.folder.target?.path ?? "не выбрана"}
            />
          </div>
        ) : null}
      </header>

      {error ? (
        <p className="flex items-start gap-2 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900">
          <Icon name="warning" className="mt-0.5 shrink-0 text-base" />
          {error}
        </p>
      ) : null}

      {!overview ? (
        error ? null : <Skeleton />
      ) : !working ? (
        <NothingToPlace overview={overview} mappingHref={scope.mappingHref} />
      ) : (
        <>
          <Progress overview={overview} />

          {done.map((entry) => (
            <div
              key={entry.key}
              className="flex flex-wrap items-center gap-3 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3"
            >
              <Icon name="task_alt" className="shrink-0 text-xl text-emerald-600" />
              <span className="min-w-0 flex-1 text-sm font-semibold text-emerald-900">
                {products(entry.count)} на полке «{leafName(entry.path)}»
              </span>
              <button
                type="button"
                onClick={() => void undo(entry)}
                disabled={busy}
                className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-emerald-300 bg-white px-3 text-sm font-bold text-emerald-800 hover:bg-emerald-100 disabled:opacity-40"
              >
                <Icon name="undo" className="text-base" />
                Отменить
              </button>
            </div>
          ))}

          {overview.totals.waiting === 0 ? (
            <AllPlaced mappingHref={scope.mappingHref} />
          ) : (
            <>
              {overview.suggestions.length > 0 ? (
                <section className="flex flex-col gap-3">
                  <Eyebrow
                    step={1}
                    title="Мы подобрали полку"
                    text="Проверьте список и подтвердите. Товар, который сюда не подходит, снимите с флажка: он подождёт."
                  />
                  {overview.suggestions.map((suggestion) => (
                    <SuggestionCard
                      key={suggestion.category.id}
                      suggestion={suggestion}
                      busy={busy}
                      onPlace={(groupIds) =>
                        void place(groupIds, suggestion.category.id, `leaf-${suggestion.category.id}`)
                      }
                    />
                  ))}
                </section>
              ) : null}

              {overview.unsuggested.length > 0 ? (
                <section className="flex flex-col gap-3">
                  <Eyebrow
                    step={overview.suggestions.length > 0 ? 2 : 1}
                    title="Подсказки нет"
                    text="По названию мы не поняли, где место этим товарам. Выберите полку для каждого сами."
                  />
                  <Unsuggested cards={overview.unsuggested} sectionName={sectionName} busy={busy} onChoose={setPicking} />
                </section>
              ) : null}
            </>
          )}

          {overview.placed.length > 0 ? <Placed placed={overview.placed} /> : null}
        </>
      )}

      <CategorySheet
        open={picking !== null}
        onClose={() => setPicking(null)}
        sourceParts={picking ? [picking.name] : []}
        previews={[]}
        tree={tree}
        flat={flat}
        currentId={null}
        saving={busy}
        onPick={(categoryId) => {
          const card = picking;
          setPicking(null);
          if (card) void place([card.group_id], categoryId, `one-${card.group_id}`);
        }}
        onUnmap={() => undefined}
      />
    </div>
  );
}

/**
 * Подписанная плашка «что это»: папка выгрузки, раздел каталога.
 *
 * Имя значка выбирается литералом прямо в `<Icon>`: генератор карты иконок
 * читает только такие записи, и имя, пришедшее пропом, в карту не попало бы.
 */
function Chip({ label, icon, value }: { label: string; icon: "folder" | "section" | "shelf"; value: string }) {
  return (
    <div className="flex min-w-0 max-w-full items-center gap-2.5 rounded-xl border border-neutral-border bg-white py-2 pl-3 pr-4">
      {icon === "folder" ? (
        <Icon name="folder" className="shrink-0 text-xl text-neutral-text-secondary" />
      ) : icon === "section" ? (
        <Icon name="category" className="shrink-0 text-xl text-neutral-text-secondary" />
      ) : (
        <Icon name="shelves" className="shrink-0 text-xl text-neutral-text-secondary" />
      )}
      <div className="min-w-0">
        <p className="text-[11px] font-semibold uppercase tracking-wide text-neutral-text-secondary">{label}</p>
        <p className="truncate text-sm font-bold text-neutral-text">{value}</p>
      </div>
    </div>
  );
}

/** Заголовок шага над группой карточек: номер, название, одна строка о том, что делать. */
function Eyebrow({ step, title, text }: { step: number; title: string; text: string }) {
  return (
    <div className="flex items-start gap-3 px-1">
      <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-primary text-[13px] font-extrabold text-white">
        {step}
      </span>
      <div className="min-w-0">
        <h2 className="text-base font-bold leading-7 text-neutral-text">{title}</h2>
        <p className="text-sm leading-relaxed text-neutral-text-secondary">{text}</p>
      </div>
    </div>
  );
}

function Progress({ overview }: { overview: PlacementOverview }) {
  const { placed, total, percent } = progress(overview.totals);
  return (
    <section className="rounded-2xl border border-neutral-border bg-white p-4 sm:p-5">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <p className="text-base font-bold text-neutral-text">
          На полках {num(placed)} из {products(total)}
        </p>
        <p className="text-sm font-semibold text-amber-700">{remainingLabel(overview.totals.waiting)}</p>
      </div>
      <div
        className="mt-3 h-2.5 overflow-hidden rounded-full bg-gray-100"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
      >
        <div className="h-full rounded-full bg-emerald-500" style={{ width: `${percent}%` }} />
      </div>
      <p className="mt-3 flex items-start gap-1.5 text-[13px] leading-relaxed text-neutral-text-secondary">
        <Icon name="lock" className="mt-0.5 shrink-0 text-base" />
        Что вы разложили сами, следующий импорт не сдвинет.
      </p>
    </section>
  );
}

function SuggestionCard({
  suggestion,
  busy,
  onPlace,
}: {
  suggestion: PlacementSuggestion;
  busy: boolean;
  onPlace: (groupIds: number[]) => void;
}) {
  const [open, setOpen] = useState(false);
  const [unchecked, setUnchecked] = useState<Set<number>>(new Set());
  const chosen = suggestion.groups.filter((card) => !unchecked.has(card.group_id));
  const hint = matchedHint(suggestion.groups);
  const hidden = suggestion.groups.length - ROWS;
  const visible = open || hidden <= 1 ? suggestion.groups : suggestion.groups.slice(0, ROWS);

  function toggle(groupId: number) {
    setUnchecked((prev) => {
      const next = new Set(prev);
      if (next.has(groupId)) next.delete(groupId);
      else next.add(groupId);
      return next;
    });
  }

  return (
    <section className="rounded-2xl border border-neutral-border bg-white p-4 sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div className="min-w-0 flex-1">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-neutral-text-secondary">Полка</p>
          <p className="text-lg font-bold leading-tight text-neutral-text">{leafName(suggestion.category.path)}</p>
          <p className="mt-0.5 text-[13px] text-neutral-text-secondary">{suggestion.category.path}</p>
        </div>
        <span className="shrink-0 rounded-full bg-gray-100 px-3 py-1 text-[13px] font-bold text-neutral-text">
          {products(suggestion.groups.length)}
        </span>
      </div>

      {hint ? (
        <p className="mt-3 flex items-start gap-1.5 rounded-lg bg-amber-50 px-3 py-2 text-[13px] leading-relaxed text-amber-900">
          <Icon name="lightbulb" className="mt-0.5 shrink-0 text-base text-amber-500" />
          {hint}
        </p>
      ) : null}

      <ul className="mt-4 flex flex-col divide-y divide-neutral-border rounded-xl border border-neutral-border">
        {visible.map((card) => {
          const on = !unchecked.has(card.group_id);
          return (
            <li key={card.group_id}>
              <button
                type="button"
                role="checkbox"
                aria-checked={on}
                onClick={() => toggle(card.group_id)}
                className="flex w-full items-center gap-3 px-3 py-2.5 text-left hover:bg-gray-50"
              >
                <Icon
                  name={on ? "check_box" : "check_box_outline_blank"}
                  className={`shrink-0 text-[22px] ${on ? "text-primary" : "text-gray-400"}`}
                />
                <Thumb card={card} dimmed={!on} small />
                <span
                  className={`min-w-0 flex-1 text-sm leading-snug ${on ? "text-neutral-text" : "text-neutral-text-secondary line-through"}`}
                >
                  {card.name}
                </span>
              </button>
            </li>
          );
        })}
      </ul>

      {hidden > 1 ? (
        <button
          type="button"
          onClick={() => setOpen((value) => !value)}
          className="mt-2.5 inline-flex items-center gap-1 text-sm font-bold text-primary hover:underline"
        >
          <Icon name={open ? "keyboard_arrow_up" : "keyboard_arrow_down"} className="text-lg" />
          {open ? "Свернуть список" : `Показать ещё ${num(hidden)}`}
        </button>
      ) : null}

      <div className="mt-4 flex flex-col gap-2 border-t border-neutral-border pt-4 sm:flex-row sm:items-center sm:justify-between">
        <p className="text-[13px] leading-relaxed text-neutral-text-secondary">
          {unchecked.size > 0
            ? `Без флажка: ${products(unchecked.size)}. Они останутся в разделе, полку выберете позже.`
            : "Кнопка положит на полку все товары из списка."}
        </p>
        <button
          type="button"
          onClick={() => onPlace(chosen.map((card) => card.group_id))}
          disabled={busy || chosen.length === 0}
          className="inline-flex h-11 shrink-0 items-center justify-center gap-2 rounded-lg bg-primary px-5 text-sm font-bold text-white hover:bg-primary/90 disabled:opacity-40"
        >
          <Icon name="playlist_add_check" className="text-lg" />
          {placeButtonLabel(chosen.length, suggestion.category.path)}
        </button>
      </div>
    </section>
  );
}

function Unsuggested({
  cards,
  sectionName,
  busy,
  onChoose,
}: {
  cards: PlacementCard[];
  sectionName: string;
  busy: boolean;
  onChoose: (card: PlacementCard) => void;
}) {
  return (
    <section className="rounded-2xl border border-neutral-border bg-white p-4 sm:p-5">
      <p className="text-lg font-bold leading-tight text-neutral-text">{unsuggestedTitle(cards.length)}</p>
      <ul className="mt-4 flex flex-col divide-y divide-neutral-border rounded-xl border border-neutral-border">
        {cards.map((card) => (
          <li key={card.group_id} className="flex items-center gap-3 px-3 py-2.5">
            <Thumb card={card} dimmed={false} small />
            <span className="min-w-0 flex-1 text-sm leading-snug text-neutral-text">{card.name}</span>
            <button
              type="button"
              onClick={() => onChoose(card)}
              disabled={busy}
              className="inline-flex h-10 shrink-0 items-center gap-1.5 rounded-lg border border-primary/30 bg-white px-3 text-sm font-bold text-primary hover:bg-primary/5 disabled:opacity-40"
            >
              Выбрать полку
              <Icon name="chevron_right" className="text-lg" />
            </button>
          </li>
        ))}
      </ul>
      <p className="mt-3 flex items-start gap-1.5 text-[13px] leading-relaxed text-neutral-text-secondary">
        <Icon name="info" className="mt-0.5 shrink-0 text-base" />
        Можно и оставить как есть. Тогда покупатели увидят эти товары только в разделе «{sectionName}», без полки.
      </p>
    </section>
  );
}

function Placed({ placed }: { placed: PlacementOverview["placed"] }) {
  const total = placed.reduce((sum, item) => sum + item.groups, 0);
  return (
    <details className="group rounded-2xl border border-neutral-border bg-white p-4 sm:p-5">
      <summary className="flex cursor-pointer list-none items-center gap-2 text-base font-bold text-neutral-text [&::-webkit-details-marker]:hidden">
        <Icon name="task_alt" className="text-xl text-emerald-600" />
        <span className="flex-1">Уже на полках: {products(total)}</span>
        <Icon name="keyboard_arrow_down" className="text-xl text-neutral-text-secondary transition-transform group-open:rotate-180" />
      </summary>
      <ul className="mt-4 flex flex-col divide-y divide-neutral-border rounded-xl border border-neutral-border">
        {placed.map((item) => (
          <li key={item.category.id} className="flex items-center justify-between gap-3 px-3 py-2.5 text-sm">
            <span className="min-w-0 text-neutral-text">{item.category.path}</span>
            <span className="shrink-0 font-semibold text-neutral-text-secondary">{products(item.groups)}</span>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-[13px] leading-relaxed text-neutral-text-secondary">
        Ошиблись полкой? Откройте товар в разделе «Товары» и выберите другую категорию.
      </p>
    </details>
  );
}

function AllPlaced({ mappingHref }: { mappingHref: string }) {
  return (
    <div className="flex flex-col items-center gap-3 rounded-2xl border border-neutral-border bg-white px-6 py-12 text-center">
      <span className="flex size-16 items-center justify-center rounded-2xl bg-emerald-50 text-emerald-600">
        <Icon name="task_alt" className="text-4xl" />
      </span>
      <p className="text-lg font-bold text-neutral-text">Все товары папки на полках</p>
      <p className="max-w-md text-sm leading-relaxed text-neutral-text-secondary">
        Новые товары этой папки лягут в раздел. Они появятся здесь с подсказками.
      </p>
      <a href={mappingHref} className="text-sm font-bold text-primary hover:underline">
        К папкам выгрузки
      </a>
    </div>
  );
}

function NothingToPlace({ overview, mappingHref }: { overview: PlacementOverview; mappingHref: string }) {
  const target = overview.folder.target;
  return (
    <div className="flex flex-col items-start gap-2 rounded-2xl border border-neutral-border bg-white p-4 text-sm leading-relaxed text-neutral-text sm:p-5">
      <p className="font-bold">
        {target ? `Папка лежит на полке «${leafName(target.path)}». Раскладывать нечего.` : "Папка ещё не сопоставлена."}
      </p>
      <a href={mappingHref} className="font-bold text-primary hover:underline">
        К папкам выгрузки
      </a>
    </div>
  );
}

function Thumb({ card, dimmed, small }: { card: PlacementCard; dimmed: boolean; small?: boolean }) {
  return (
    <div
      className={`shrink-0 overflow-hidden rounded-lg bg-gray-100 ${small ? "size-11" : "size-16"} ${dimmed ? "opacity-40" : ""}`}
    >
      {card.thumbnail ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={card.thumbnail} alt={card.name} loading="lazy" className="size-full object-cover" />
      ) : (
        <span className="flex size-full items-center justify-center text-gray-300">
          <Icon name="inventory_2" className={small ? "text-xl" : "text-2xl"} />
        </span>
      )}
    </div>
  );
}

function Skeleton() {
  return (
    <div className="flex flex-col gap-3">
      {[0, 1, 2].map((index) => (
        <div key={index} className="h-40 animate-pulse rounded-2xl border border-neutral-border bg-white" />
      ))}
    </div>
  );
}
