"use client";

import { useEffect, useRef, useState } from "react";
import {
  countActiveFilters,
  formatNumber,
  formatPrice,
  labelForField,
  MAX_FACET_VALUES_COLLAPSED,
  type ProductsQuery,
} from "@/lib/products";
import type { FacetCount } from "@/lib/typesense";
import { useSheetDrag } from "@/components/cabinet/useSheetDrag";
import { useDialogFocus } from "@/components/cabinet/useDialogFocus";

/**
 * Фильтры — порт renderDrawer и его секций из products.js.
 *
 * Фасеты приходят из того же ответа Typesense, что и карточки: счётчики рядом
 * со значениями обязаны соответствовать текущей выборке, а отдельный запрос за
 * ними неизбежно отставал бы на один шаг.
 *
 * На телефоне выезжает снизу, на широком экране — справа, как было. Снизу — не
 * для разнообразия: у панели, приехавшей сбоку на всю ширину телефона, нет
 * видимого края, за который её убирают, и единственный способ закрыть — найти
 * крестик в углу. Радиус 20px, ручка 36×4 и кривая (.32,.72,0,1) взяты у ящика
 * «Ещё» в нижней панели, а жест утягивания — общий с ним хук: одна и та же
 * поверхность в одном кабинете не может открываться двумя способами.
 */

type Props = {
  open: boolean;
  onClose: () => void;
  query: ProductsQuery;
  onChange: (patch: Partial<ProductsQuery>) => void;
  onReset: () => void;
  facetCounts: FacetCount[];
  attrLabels: Record<string, string>;
  found: number;
  priceStats: { min: number; max: number } | null;
};

export function FiltersDrawer({
  open,
  onClose,
  query,
  onChange,
  onReset,
  facetCounts,
  attrLabels,
  found,
  priceStats,
}: Props) {
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const panelRef = useRef<HTMLElement>(null);
  const scrimRef = useRef<HTMLDivElement>(null);
  const bodyRef = useRef<HTMLDivElement>(null);

  const dragHandlers = useSheetDrag({
    open,
    onDismiss: onClose,
    panelRef,
    scrimRef,
    scrollRef: bodyRef,
  });

  useDialogFocus(open, panelRef);

  useEffect(() => {
    if (!open) return;
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    document.addEventListener("keydown", onKeyDown);
    // Прокрутка страницы под открытым дровером — то же, что делал openDrawer.
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.body.style.overflow = "";
    };
  }, [open, onClose]);

  const activeCount = countActiveFilters(query);

  function toggleFacetValue(field: string, value: string) {
    const current = query.facets[field] ?? [];
    const next = current.includes(value)
      ? current.filter((v) => v !== value)
      : [...current, value];
    const facets = { ...query.facets };
    if (next.length) facets[field] = next;
    else delete facets[field];
    onChange({ facets, page: 1 });
  }

  // Пустое значение — товары без категории, у них своя вкладка «Ждут
  // категории», и в списке категорий пустая строка ничего не значит.
  const categoryFacetRaw = facetCounts.find((f) => f.field_name === "category_name");
  const categoryFacet = categoryFacetRaw?.counts
    ? { ...categoryFacetRaw, counts: categoryFacetRaw.counts.filter((c) => c.value !== "") }
    : categoryFacetRaw;
  const brandFacet = facetCounts.find((f) => f.field_name === "brand");
  const attrFacets = facetCounts
    .filter((f) => f.field_name.startsWith("attr_") && f.counts?.length)
    .sort((a, b) =>
      labelForField(a.field_name, attrLabels).localeCompare(
        labelForField(b.field_name, attrLabels),
        "ru",
      ),
    );

  const discountFacet = facetCounts.find((f) => f.field_name === "has_discount");
  const discountCount =
    discountFacet?.counts?.find((c) => c.value === "true")?.count ?? 0;

  return (
    <>
      <div
        ref={scrimRef}
        className={`fixed inset-x-0 top-0 bottom-[var(--vv-bottom)] z-40 bg-black/40 backdrop-blur-sm transition-opacity duration-slow ${
          open ? "opacity-100" : "pointer-events-none opacity-0"
        }`}
        onClick={onClose}
        aria-hidden="true"
      />

      {/* Низ — `var(--vv-bottom)`, поправка из `useViewportBottom`: в браузере на
         iPhone `fixed bottom: 0` попадает не в низ экрана, а в низ layout viewport,
         замеренного при видимых панелях браузера. Шторка обязана брать ту же
         поправку, что нижняя панель, иначе она встаёт на её место, а не на своё.
         Высота — в `svh` (малый viewport): `dvh` на iPhone ведёт себя как большой и
         обратно не сжимается, и шторка оказалась бы выше видимой области. */}
      {/* Снизу на телефоне, справа на широком экране. Закрытое положение
          задаётся разными осями, поэтому в обоих состояниях перечислены обе:
          иначе на первом же переходе через breakpoint осталось бы смещение по
          той оси, о которой соседнее состояние ничего не сказало. */}
      <aside
        ref={panelRef}
        className={`fixed inset-x-0 bottom-[var(--vv-bottom)] z-50 flex max-h-[86svh] flex-col rounded-t-[20px] bg-white shadow-2xl transition-transform duration-slow ease-sheet will-change-transform data-[drag]:transition-none sm:inset-y-0 sm:left-auto sm:right-0 sm:max-h-none sm:w-[400px] sm:rounded-none dark:bg-[#0f1822] ${
          open
            ? "translate-x-0 translate-y-0"
            : "translate-y-full sm:translate-x-full sm:translate-y-0"
        }`}
        aria-hidden={!open}
        inert={!open}
        role="dialog"
        aria-modal="true"
        tabIndex={-1}
        aria-label="Фильтры товаров"
      >
        {/* За ручку и шапку шторку утягивают вниз. Обработчики висят на них, а
            не на всей шторке: ниже прокручивается список значений, и жест
            пришлось бы делить с ним. */}
        <div {...dragHandlers} className="shrink-0 touch-none select-none sm:touch-auto">
          <div className="mx-auto mb-1 mt-2 h-1 w-9 rounded-full bg-gray-300 sm:hidden" />

          <header className="flex items-center justify-between gap-3 border-b border-gray-100 px-4 pb-3 pt-1 sm:px-6 sm:py-5 dark:border-gray-800">
            <div>
              <h2 className="text-[17px] font-bold leading-tight text-neutral-text sm:text-lg dark:text-white">
                Фильтры
              </h2>
              <p className="mt-0.5 text-xs text-gray-500 dark:text-gray-400">
                {activeCount > 0
                  ? `Активно фильтров: ${activeCount}`
                  : "Уточните выборку товаров"}
              </p>
            </div>
            <button
              type="button"
              onClick={onClose}
              aria-label="Закрыть фильтры"
              className="flex size-9 items-center justify-center rounded-lg text-gray-400 transition-colors hover:bg-gray-100 hover:text-gray-700 dark:hover:bg-gray-800 dark:hover:text-white"
            >
              <span className="material-symbols-outlined text-[22px]">close</span>
            </button>
          </header>
        </div>

        {/* Стоит в начале — жест вниз уводит саму шторку: `scrollRef`. */}
        <div
          ref={bodyRef}
          className="custom-scrollbar flex-1 space-y-1 overflow-y-auto overscroll-contain px-4 py-4 sm:px-6 sm:py-5"
        >
          <PriceSection query={query} onChange={onChange} stats={priceStats} />

          <section className="border-b border-gray-100 py-4 dark:border-gray-800">
            <div className="flex items-center justify-between gap-3">
              <div className="flex flex-col gap-0.5">
                <span className="text-sm font-bold tracking-tight text-gray-900 dark:text-white">
                  Только со скидкой
                </span>
                {discountCount > 0 ? (
                  <span className="text-[11px] text-gray-500 dark:text-gray-400">
                    Доступно: {discountCount}
                  </span>
                ) : null}
              </div>
              <button
                type="button"
                role="switch"
                aria-checked={query.hasDiscount}
                aria-label="Только со скидкой"
                onClick={() =>
                  onChange({ hasDiscount: !query.hasDiscount, page: 1 })
                }
                className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors ${
                  query.hasDiscount ? "bg-primary" : "bg-gray-300 dark:bg-gray-700"
                }`}
              >
                <span
                  className={`inline-block size-5 transform rounded-full bg-white shadow-sm transition-transform ${
                    query.hasDiscount ? "translate-x-[22px]" : "translate-x-[2px]"
                  }`}
                />
              </button>
            </div>
          </section>
          <section className="border-b border-gray-100 py-4 dark:border-gray-800">
            <div className="flex items-center justify-between gap-3">
              <div className="flex flex-col gap-0.5">
                <span className="text-sm font-bold tracking-tight text-gray-900 dark:text-white">
                  Нет в наличии
                </span>
                <span className="text-[11px] text-gray-500 dark:text-gray-400">
                  Только товары с нулевым остатком
                </span>
              </div>
              <button
                type="button"
                role="switch"
                aria-checked={query.outOfStock}
                aria-label="Нет в наличии"
                onClick={() => onChange({ outOfStock: !query.outOfStock, page: 1 })}
                className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors ${
                  query.outOfStock ? "bg-primary" : "bg-gray-300 dark:bg-gray-700"
                }`}
              >
                <span
                  className={`inline-block size-5 transform rounded-full bg-white shadow-sm transition-transform ${
                    query.outOfStock ? "translate-x-[22px]" : "translate-x-[2px]"
                  }`}
                />
              </button>
            </div>
          </section>

          {categoryFacet?.counts?.length ? (
            <FacetSection
              field="category_name"
              title="Категория"
              facet={categoryFacet}
              selected={query.facets.category_name ?? []}
              collapsed={!!collapsed.category_name}
              expanded={!!expanded.category_name}
              onToggleSection={() =>
                setCollapsed((prev) => ({
                  ...prev,
                  category_name: !prev.category_name,
                }))
              }
              onToggleExpand={(value) =>
                setExpanded((prev) => ({ ...prev, category_name: value }))
              }
              onToggleValue={toggleFacetValue}
              onClearFacet={() => {
                const facets = { ...query.facets };
                delete facets.category_name;
                onChange({ facets, page: 1 });
              }}
            />
          ) : null}

          {brandFacet?.counts?.length ? (
            <FacetSection
              field="brand"
              title="Бренд"
              facet={brandFacet}
              selected={query.facets.brand ?? []}
              collapsed={!!collapsed.brand}
              expanded={!!expanded.brand}
              onToggleSection={() =>
                setCollapsed((prev) => ({ ...prev, brand: !prev.brand }))
              }
              onToggleExpand={(value) =>
                setExpanded((prev) => ({ ...prev, brand: value }))
              }
              onToggleValue={toggleFacetValue}
              onClearFacet={() => {
                const facets = { ...query.facets };
                delete facets.brand;
                onChange({ facets, page: 1 });
              }}
            />
          ) : null}

          {attrFacets.map((facet) => (
            <FacetSection
              key={facet.field_name}
              field={facet.field_name}
              title={labelForField(facet.field_name, attrLabels)}
              facet={facet}
              selected={query.facets[facet.field_name] ?? []}
              collapsed={!!collapsed[facet.field_name]}
              expanded={!!expanded[facet.field_name]}
              onToggleSection={() =>
                setCollapsed((prev) => ({
                  ...prev,
                  [facet.field_name]: !prev[facet.field_name],
                }))
              }
              onToggleExpand={(value) =>
                setExpanded((prev) => ({ ...prev, [facet.field_name]: value }))
              }
              onToggleValue={toggleFacetValue}
              onClearFacet={() => {
                const facets = { ...query.facets };
                delete facets[facet.field_name];
                onChange({ facets, page: 1 });
              }}
            />
          ))}
        </div>

        {/* Нижний отступ — `var(--safe-bottom)`, та же безопасная зона, что
            у нижней панели: шторка доходит до самого низа экрана. В браузере
            это высота убранной панели браузера, в установленном приложении
            ноль — см. объявление в `globals.css`. */}
        <footer className="flex shrink-0 items-center gap-3 border-t border-gray-100 bg-white px-4 pb-[calc(1rem+var(--safe-bottom))] pt-3 sm:px-6 sm:py-4 dark:border-gray-800 dark:bg-[#0f1822]">
          <button
            type="button"
            onClick={onReset}
            className="px-4 py-2.5 text-sm font-semibold text-gray-600 transition-colors hover:text-gray-900 dark:text-gray-300 dark:hover:text-white"
          >
            Сбросить
          </button>
          <button
            type="button"
            onClick={onClose}
            className="flex h-11 flex-1 items-center justify-center gap-2 rounded-lg bg-primary px-5 text-sm font-bold text-white shadow-sm transition-all hover:bg-primary-dark active:scale-[0.98]"
          >
            <span>Показать</span>
            <span className="inline-flex items-center rounded-md bg-white/20 px-2 py-0.5 text-xs font-bold tabular-nums">
              {formatNumber(found)}
            </span>
          </button>
        </footer>
      </aside>
    </>
  );
}

/**
 * Цена вводится с задержкой: без неё каждая цифра уходила бы отдельным запросом
 * в Typesense, и «45000» стоило бы пяти. Поля держат свой текст локально, иначе
 * промежуточное значение перезатиралось бы состоянием родителя на полпути.
 */
function PriceSection({
  query,
  onChange,
  stats,
}: {
  query: ProductsQuery;
  onChange: (patch: Partial<ProductsQuery>) => void;
  stats: { min: number; max: number } | null;
}) {
  const [minText, setMinText] = useState(query.priceMin?.toString() ?? "");
  const [maxText, setMaxText] = useState(query.priceMax?.toString() ?? "");
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Сброс фильтров снаружи должен очищать и эти поля.
  useEffect(() => {
    if (query.priceMin === null) setMinText("");
    if (query.priceMax === null) setMaxText("");
  }, [query.priceMin, query.priceMax]);

  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);

  function schedule(patch: Partial<ProductsQuery>) {
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => onChange({ ...patch, page: 1 }), 320);
  }

  function parse(text: string): number | null {
    if (text.trim() === "") return null;
    const value = Number(text);
    return Number.isNaN(value) || value < 0 ? null : value;
  }

  return (
    <section className="border-b border-gray-100 py-4 dark:border-gray-800">
      <div className="mb-3 flex items-center justify-between">
        <h3 className="text-sm font-bold tracking-tight text-gray-900 dark:text-white">
          Цена
        </h3>
        {query.priceMin !== null || query.priceMax !== null ? (
          <button
            type="button"
            onClick={() => {
              setMinText("");
              setMaxText("");
              onChange({ priceMin: null, priceMax: null, page: 1 });
            }}
            className="text-xs font-semibold text-primary transition-colors hover:text-primary-dark"
          >
            Сбросить
          </button>
        ) : null}
      </div>
      <div className="grid grid-cols-2 gap-2">
        <div className="relative">
          <span className="absolute left-3 top-1/2 -translate-y-1/2 text-xs font-semibold text-gray-400">
            ₽
          </span>
          <input
            type="number"
            min={0}
            inputMode="numeric"
            value={minText}
            placeholder={stats ? formatNumber(stats.min) : "от"}
            aria-label="Цена от"
            onChange={(event) => {
              setMinText(event.target.value);
              schedule({ priceMin: parse(event.target.value) });
            }}
            className="w-full rounded-lg border border-transparent bg-[#f6f7f9] py-2.5 pl-7 pr-3 text-sm font-medium text-gray-900 transition-all placeholder:text-gray-400 focus:border-primary focus:bg-white focus:ring-2 focus:ring-primary/20 dark:bg-gray-800 dark:text-white dark:focus:bg-gray-900"
          />
        </div>
        <div className="relative">
          <span className="absolute left-3 top-1/2 -translate-y-1/2 text-xs font-semibold text-gray-400">
            ₽
          </span>
          <input
            type="number"
            min={0}
            inputMode="numeric"
            value={maxText}
            placeholder={stats ? formatNumber(stats.max) : "до"}
            aria-label="Цена до"
            onChange={(event) => {
              setMaxText(event.target.value);
              schedule({ priceMax: parse(event.target.value) });
            }}
            className="w-full rounded-lg border border-transparent bg-[#f6f7f9] py-2.5 pl-7 pr-3 text-sm font-medium text-gray-900 transition-all placeholder:text-gray-400 focus:border-primary focus:bg-white focus:ring-2 focus:ring-primary/20 dark:bg-gray-800 dark:text-white dark:focus:bg-gray-900"
          />
        </div>
      </div>
      {stats ? (
        <p className="mt-2 text-[11px] text-gray-500 dark:text-gray-400">
          Диапазон: {formatPrice(stats.min)} — {formatPrice(stats.max)}
        </p>
      ) : null}
    </section>
  );
}

function FacetSection({
  field,
  title,
  facet,
  selected,
  collapsed,
  expanded,
  onToggleSection,
  onToggleExpand,
  onToggleValue,
  onClearFacet,
}: {
  field: string;
  title: string;
  facet: FacetCount;
  selected: string[];
  collapsed: boolean;
  expanded: boolean;
  onToggleSection: () => void;
  onToggleExpand: (value: boolean) => void;
  onToggleValue: (field: string, value: string) => void;
  onClearFacet: () => void;
}) {
  const counts = facet.counts ?? [];
  // Выбранные значения — наверх: иначе отметив редкое значение, человек теряет
  // его из виду при следующем ответе сервера, где счётчик стал меньше.
  const sorted = [...counts].sort((a, b) => {
    const aSel = selected.includes(a.value) ? 1 : 0;
    const bSel = selected.includes(b.value) ? 1 : 0;
    if (aSel !== bSel) return bSel - aSel;
    return b.count - a.count;
  });
  const displayed = expanded ? sorted : sorted.slice(0, MAX_FACET_VALUES_COLLAPSED);
  const hiddenCount = sorted.length - displayed.length;

  return (
    <section className="border-b border-gray-100 py-4 dark:border-gray-800">
      <button
        type="button"
        onClick={onToggleSection}
        className="group mb-2 flex w-full items-center justify-between"
      >
        <div className="flex items-center gap-2">
          <h3 className="text-sm font-bold tracking-tight text-gray-900 dark:text-white">
            {title}
          </h3>
          {selected.length > 0 ? (
            <span className="inline-flex h-5 min-w-[20px] items-center justify-center rounded-full bg-primary px-1.5 text-[10px] font-bold text-white">
              {selected.length}
            </span>
          ) : null}
        </div>
        <span
          className={`material-symbols-outlined text-lg text-gray-400 transition-all group-hover:text-gray-700 dark:group-hover:text-white ${
            collapsed ? "" : "rotate-180"
          }`}
        >
          expand_more
        </span>
      </button>

      {collapsed ? null : (
        <>
          <div className="flex flex-col gap-0.5">
            {displayed.length === 0 ? (
              <p className="py-2 text-xs italic text-gray-400">
                Нет доступных значений
              </p>
            ) : (
              displayed.map((item) => (
                <label
                  key={item.value}
                  className="group flex cursor-pointer items-center gap-3 rounded-md px-1 py-1.5 transition-colors hover:bg-gray-50 dark:hover:bg-gray-800/50"
                >
                  <span className="relative inline-flex shrink-0">
                    <input
                      type="checkbox"
                      checked={selected.includes(item.value)}
                      onChange={() => onToggleValue(field, item.value)}
                      className="peer size-[18px] cursor-pointer appearance-none rounded-[5px] border-[1.5px] border-gray-300 transition-colors checked:border-primary checked:bg-primary hover:border-primary/60 dark:border-gray-600"
                    />
                    <span className="material-symbols-outlined pointer-events-none absolute inset-0 flex items-center justify-center text-sm text-white opacity-0 transition-opacity peer-checked:opacity-100">
                      check
                    </span>
                  </span>
                  <span className="flex-1 truncate text-sm text-gray-800 group-hover:text-gray-900 dark:text-gray-200 dark:group-hover:text-white">
                    {item.value}
                  </span>
                  <span className="text-[11px] font-semibold tabular-nums text-gray-400 dark:text-gray-500">
                    {item.count}
                  </span>
                </label>
              ))
            )}
          </div>

          {hiddenCount > 0 ? (
            <button
              type="button"
              onClick={() => onToggleExpand(true)}
              className="mt-2 flex items-center gap-1 text-xs font-semibold text-primary transition-colors hover:text-primary-dark"
            >
              <span className="material-symbols-outlined text-sm">add</span>
              Ещё {hiddenCount}
            </button>
          ) : null}

          {expanded && sorted.length > MAX_FACET_VALUES_COLLAPSED ? (
            <button
              type="button"
              onClick={() => onToggleExpand(false)}
              className="mt-2 flex items-center gap-1 text-xs font-semibold text-gray-500 transition-colors hover:text-gray-700 dark:hover:text-gray-300"
            >
              <span className="material-symbols-outlined text-sm">remove</span>
              Свернуть
            </button>
          ) : null}

          {selected.length > 0 ? (
            <button
              type="button"
              onClick={onClearFacet}
              className="mt-2 text-xs font-semibold text-gray-500 transition-colors hover:text-primary"
            >
              Очистить выбор
            </button>
          ) : null}
        </>
      )}
    </section>
  );
}
