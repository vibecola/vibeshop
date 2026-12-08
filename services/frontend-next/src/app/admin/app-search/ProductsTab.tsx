"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { FilterField, FiltersButton, FiltersSheet } from "@/components/admin/FiltersSheet";
import { SegmentedControl } from "@/components/analytics/SegmentedControl";
import { usePhone } from "@/components/cabinet/usePhone";
import { Icon } from "@/components/icons";
import {
  SEARCH_PER_PAGE,
  SEARCH_SORTS,
  searchProducts,
  type Facet,
  type SearchBody,
  type SearchProduct,
  type SearchSort,
} from "@/lib/app-search";
import { DASH, num } from "@/lib/format";

import { RequestLog } from "./RequestLog";

const COLOR_FIELD = "f_tsvet";
const WIDTH_FIELD = "fn_shirina";
const SOFA_TYPE_FIELD = "f_tip_divana";
const WIDTH_CATEGORY_IDS = new Map([
  ["Диваны", 412],
  ["Рулонные обои", 572],
]);
const MILLIMETERS_PER_CENTIMETER = 10;

type WidthRange = { min?: number; max?: number };
type WidthSelection = WidthRange & { categoryId: number };
type AttributeSelection = { scope: string; width: WidthSelection | null; types: string[] };
const EMPTY_ATTRIBUTE_FILTERS = { width: null, types: [] };

/**
 * Вкладка «Товары» экрана /admin/app-search. Запрос и город приходят сверху,
 * из `AppSearchClient`: они общие для всех вкладок, как в приложении.
 *
 * Листает товарную ветку `POST /api/search` так, как это делает приложение
 * (`docs/mobile-products-search-api.md`): первая страница с фасетами,
 * следующие без них, конец — пустая страница или `page × per_page ≥ found`.
 * Короткая страница концом не считается: товар, снятый с публикации между
 * страницами, просто выпадает.
 *
 * Показывает то, что в JSON глазами не ловится: как чередуются компании
 * (подпись «k из n подряд» на карточке) и не повторился ли товар на следующей
 * странице (красная рамка). Любое изменение запроса, фильтра, сортировки или
 * размера страницы начинает поиск заново, а ответы на прежние запросы
 * отменяются (`generation` и `AbortController`).
 *
 */

type IsCustom = "any" | "yes" | "no";

const IS_CUSTOM_OPTIONS: { value: IsCustom; label: string }[] = [
  { value: "any", label: "Все" },
  { value: "yes", label: "Только на заказ" },
  { value: "no", label: "Кроме товаров на заказ" },
];

type Card = { product: SearchProduct; dupe: boolean; position: number };

type LogRow = { n: number; page: number; status: number | null; ms: number; items: number; found: string };

type Failure = { status: number | null; detail: string };

type Results = {
  cards: Card[];
  page: number;
  found: number | null;
  /** Пустая страница — конец выдачи, даже если `found` обещал больше. */
  exhausted: boolean;
  dupes: number;
};

const EMPTY: Results = { cards: [], page: 0, found: null, exhausted: false, dupes: 0 };

const CONTROL =
  "h-10 rounded-lg border border-neutral-border bg-white px-3 text-sm text-neutral-text shadow-sm";

/** «1, 2, 3» → [1, 2, 3]; мусор отбрасывается, чтобы не ловить 422 на опечатке. */
function parseIds(text: string): number[] {
  return [
    ...new Set(
      text
        .split(/[\s,;]+/)
        .map((part) => Number(part))
        .filter((value) => Number.isInteger(value) && value >= 1),
    ),
  ];
}

function parsePrice(text: string): number | undefined {
  const value = Number(text.replace(/\s/g, ""));
  return text.trim() && Number.isFinite(value) && value >= 0 ? Math.floor(value) : undefined;
}

function widthInMillimeters(text: string): number | undefined {
  return text === "" ? undefined : Number(text) * MILLIMETERS_PER_CENTIMETER;
}

export function ProductsTab({ q, cityId }: { q: string; cityId: string }) {
  const [sort, setSort] = useState<SearchSort>("relevance");
  const [perPage, setPerPage] = useState<number>(20);
  const [discount, setDiscount] = useState(false);
  const [isCustom, setIsCustom] = useState<IsCustom>("any");
  const [minPriceDraft, setMinPriceDraft] = useState("");
  const [maxPriceDraft, setMaxPriceDraft] = useState("");
  const [minPrice, setMinPrice] = useState<number | undefined>();
  const [maxPrice, setMaxPrice] = useState<number | undefined>();
  const [categoryIdsDraft, setCategoryIdsDraft] = useState("");
  const [categoryIds, setCategoryIds] = useState<number[]>([]);
  const [categories, setCategories] = useState<string[]>([]);
  const [brands, setBrands] = useState<string[]>([]);
  const [colors, setColors] = useState<string[]>([]);
  const [auto, setAuto] = useState(true);

  const attributeScope = JSON.stringify([q, cityId, categoryIds.length ? categoryIds : categories]);
  const [attributeSelection, setAttributeSelection] = useState<AttributeSelection>({
    scope: attributeScope,
    ...EMPTY_ATTRIBUTE_FILTERS,
  });
  if (attributeSelection.scope !== attributeScope) setAttributeSelection({ scope: attributeScope, ...EMPTY_ATTRIBUTE_FILTERS });
  const { width, types: sofaTypes } =
    attributeSelection.scope === attributeScope ? attributeSelection : EMPTY_ATTRIBUTE_FILTERS;

  const [results, setResults] = useState<Results>(EMPTY);
  const [facets, setFacets] = useState<Facet[] | null>(null);
  const [failure, setFailure] = useState<Failure | null>(null);
  const [loading, setLoading] = useState(false);
  const [log, setLog] = useState<LogRow[]>([]);
  const [lastBody, setLastBody] = useState<SearchBody | null>(null);
  const phone = usePhone();
  const [filtersOpen, setFiltersOpen] = useState(false);

  const resultsRef = useRef<Results>(results);
  const busy = useRef(false);
  const generation = useRef(0);
  const requestNo = useRef(0);
  const controller = useRef<AbortController | null>(null);
  const sentinel = useRef<HTMLDivElement>(null);

  // Тело без страницы и фасетов: от него зависит, новый ли это поиск.
  const query = useMemo(() => {
    const body: Omit<SearchBody, "page" | "facets"> = { sort, per_page: perPage };
    if (q) body.q = q;
    if (cityId) body.city_id = Number(cityId);
    if (width) body.category_ids = [width.categoryId];
    else if (categoryIds.length) body.category_ids = categoryIds;
    // Сервер игнорирует имена, если есть id. Не отправляем их вовсе, чтобы тело
    // в журнале не обещало фильтр, которого нет.
    else if (categories.length) body.category_names = categories;
    if (brands.length) body.brands = brands;
    if (colors.length) body.attributes = [{ field: COLOR_FIELD, values: colors }];
    if (width) (body.attributes ??= []).push({ field: WIDTH_FIELD, min: width.min, max: width.max });
    if (sofaTypes.length) (body.attributes ??= []).push({ field: SOFA_TYPE_FIELD, values: sofaTypes });
    if (minPrice !== undefined) body.min_price = minPrice;
    if (maxPrice !== undefined) body.max_price = maxPrice;
    if (discount) body.discount = true;
    if (isCustom !== "any") body.is_custom = isCustom === "yes";
    return body;
  }, [q, cityId, categoryIds, categories, brands, colors, width, sofaTypes, minPrice, maxPrice, discount, isCustom, sort, perPage]);

  const commit = (next: Results) => {
    resultsRef.current = next;
    setResults(next);
  };

  const load = useCallback(
    async (fresh: boolean) => {
      const current = resultsRef.current;
      if (fresh) {
        generation.current += 1;
        controller.current?.abort();
        requestNo.current = 0;
        commit(EMPTY);
        setFacets(null);
        setLog([]);
      } else {
        const ended =
          current.exhausted ||
          (current.found !== null && current.page * query.per_page >= current.found);
        if (busy.current || current.page === 0 || ended) return;
      }
      const gen = generation.current;
      const base = fresh ? EMPTY : current;
      const page = base.page + 1;
      const body: SearchBody = { ...query, page, facets: page === 1 };
      if (body.facets) body.facet_attributes = [COLOR_FIELD, WIDTH_FIELD, SOFA_TYPE_FIELD];
      const abort = new AbortController();
      controller.current = abort;

      setFailure(null);
      setLastBody(body);
      busy.current = true;
      setLoading(true);
      const started = performance.now();
      const n = ++requestNo.current;

      let result;
      try {
        result = await searchProducts(body, abort.signal);
      } catch {
        // Отменили сами: новый поиск уже начат и сам снимет флаги.
        return;
      }
      if (gen !== generation.current) return;
      busy.current = false;
      setLoading(false);
      const ms = Math.round(performance.now() - started);

      if (!result.ok) {
        // Страницу не двигаем: «Показать ещё» повторит ту же.
        setLog((prev) => [{ n, page, status: result.status, ms, items: 0, found: DASH }, ...prev]);
        setFailure({ status: result.status, detail: result.detail });
        return;
      }

      const seen = new Set(base.cards.map((card) => card.product.id));
      const cards = [...base.cards];
      let dupes = base.dupes;
      for (const product of result.page.products) {
        const dupe = seen.has(product.id);
        if (dupe) dupes += 1;
        else seen.add(product.id);
        cards.push({ product, dupe, position: cards.length + 1 });
      }
      commit({
        cards,
        page,
        found: result.page.found,
        exhausted: result.page.products.length === 0,
        dupes,
      });
      if (page === 1) setFacets(result.page.facets);
      setLog((prev) => [
        {
          n,
          page,
          status: result.status,
          ms,
          items: result.page.products.length,
          found: num(result.page.found),
        },
        ...prev,
      ]);
    },
    [query],
  );

  useEffect(() => {
    void load(true);
  }, [load]);

  useEffect(() => () => controller.current?.abort(), []);

  // Наблюдатель заводится один раз, а зовёт всегда свежие load и auto.
  const loadRef = useRef(load);
  const autoRef = useRef(auto);
  useEffect(() => {
    loadRef.current = load;
    autoRef.current = auto;
  }, [load, auto]);

  useEffect(() => {
    const node = sentinel.current;
    if (!node) return;
    // Прокручивается <main> кабинета, а не окно: корнем берём его.
    const observer = new IntersectionObserver(
      (entries) => {
        if (autoRef.current && entries.some((entry) => entry.isIntersecting)) {
          void loadRef.current(false);
        }
      },
      { root: node.closest("main"), rootMargin: "400px" },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  const applyPrices = () => {
    const min = parsePrice(minPriceDraft);
    const max = parsePrice(maxPriceDraft);
    if (min !== minPrice) setMinPrice(min);
    if (max !== maxPrice) setMaxPrice(max);
  };

  const applyCategoryIds = () => {
    const next = parseIds(categoryIdsDraft);
    if (next.join(",") !== categoryIds.join(",")) setCategoryIds(next);
  };

  const toggle = (list: string[], value: string) =>
    list.includes(value) ? list.filter((item) => item !== value) : [...list, value];

  const runs = useMemo(() => companyRuns(results.cards), [results.cards]);
  const companies = useMemo(
    () => new Set(results.cards.map((card) => card.product.company_id ?? card.product.company_name)).size,
    [results.cards],
  );
  const longestRun = runs.reduce((max, run) => Math.max(max, run.length), 0);

  const hasMore =
    results.page > 0 &&
    !results.exhausted &&
    results.found !== null &&
    results.page * perPage < results.found;
  const done = results.page > 0 && !hasMore && !failure;

  const categoryFacet = facets?.find((facet) => facet.field_name === "category_name") ?? null;
  const brandFacet = facets?.find((facet) => facet.field_name === "brand") ?? null;
  const colorFacet = facets?.find((facet) => facet.field_name === COLOR_FIELD) ?? null;
  const sofaTypeFacet = facets?.find((facet) => facet.field_name === SOFA_TYPE_FIELD) ?? null;
  const widthStats = facets?.find((facet) => facet.field_name === WIDTH_FIELD)?.stats;
  const onlyCategory = categoryFacet?.counts.length === 1 ? categoryFacet.counts[0].value : undefined;
  const onlySofas = onlyCategory === "Диваны";
  const widthCategoryId = width?.categoryId ?? (onlyCategory ? WIDTH_CATEGORY_IDS.get(onlyCategory) : undefined);

  // Число на кнопке «Фильтры»: закрытая шторка не должна прятать, что выдача
  // сужена ценой или страницей в 51 товар. Фасеты в счёт не идут — они видны
  // чипами снаружи; «Догружать» — не фильтр.
  const filtersCount = [
    minPrice !== undefined || maxPrice !== undefined,
    isCustom !== "any",
    discount,
    categoryIds.length > 0,
    perPage !== 20,
  ].filter(Boolean).length;

  const resetFilters = () => {
    setMinPriceDraft("");
    setMaxPriceDraft("");
    setMinPrice(undefined);
    setMaxPrice(undefined);
    setIsCustom("any");
    setDiscount(false);
    setCategoryIdsDraft("");
    setCategoryIds([]);
    setPerPage(20);
  };

  // Контролы одни на оба дерева: на широком экране они стоят двумя строками
  // под сортировкой, на телефоне те же самые лежат в шторке. Второй набор
  // полей означал бы два поля ввода на одно значение.
  const priceField = (draft: string, onDraft: (value: string) => void, placeholder: string) => (
    <input
      value={draft}
      onChange={(event) => onDraft(event.target.value)}
      onBlur={applyPrices}
      onKeyDown={(event) => {
        if (event.key === "Enter") applyPrices();
      }}
      inputMode="numeric"
      placeholder={placeholder}
      className={`${CONTROL} ${phone ? "h-11 w-full min-w-0" : "w-24"}`}
    />
  );
  const priceControl = phone ? (
    <FilterField label="Цена, ₽">
      <div className="grid grid-cols-2 gap-2">
        {priceField(minPriceDraft, setMinPriceDraft, "от")}
        {priceField(maxPriceDraft, setMaxPriceDraft, "до")}
      </div>
    </FilterField>
  ) : (
    <label className="flex items-center gap-2 text-sm text-neutral-text-secondary">
      Цена, ₽
      {priceField(minPriceDraft, setMinPriceDraft, "от")}
      {priceField(maxPriceDraft, setMaxPriceDraft, "до")}
    </label>
  );
  const isCustomControl = (
    <Field phone={phone} label="Изготовление">
      <select
        value={isCustom}
        onChange={(event) => setIsCustom(event.target.value as IsCustom)}
        className={`${CONTROL} ${phone ? "h-11 w-full" : ""}`}
      >
        {IS_CUSTOM_OPTIONS.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </Field>
  );
  const discountControl = (
    <Toggle phone={phone} checked={discount} onChange={setDiscount} label="Со скидкой" />
  );
  const categoryIdsControl = (
    <Field phone={phone} label="Категории (id)" code="category_ids">
      <input
        value={categoryIdsDraft}
        onChange={(event) => setCategoryIdsDraft(event.target.value)}
        onBlur={applyCategoryIds}
        onKeyDown={(event) => {
          if (event.key === "Enter") applyCategoryIds();
        }}
        placeholder="id через запятую"
        className={`${CONTROL} ${phone ? "h-11 w-full" : "w-48"} min-w-0`}
      />
    </Field>
  );
  const perPageControl = (
    <Field phone={phone} label="На странице">
      <select
        value={perPage}
        onChange={(event) => setPerPage(Number(event.target.value))}
        className={`${CONTROL} ${phone ? "h-11 w-full" : ""}`}
      >
        {SEARCH_PER_PAGE.map((value) => (
          <option key={value} value={value}>
            {value}
          </option>
        ))}
      </select>
    </Field>
  );
  const autoControl = (
    <Toggle phone={phone} checked={auto} onChange={setAuto} label="Догружать при прокрутке" />
  );

  return (
    <>
      <div className="flex flex-col gap-3">
        <SegmentedControl
          options={SEARCH_SORTS}
          value={sort}
          onChange={setSort}
          ariaLabel="Сортировка"
          stretch
        />

        {phone ? (
          // Снаружи остаются сортировка, «Фильтры» и повтор поиска значком:
          // семь строк полей отодвигали первую карточку за экран.
          <div className="flex gap-2">
            <FiltersButton
              count={filtersCount}
              onClick={() => setFiltersOpen(true)}
              className="min-w-0 flex-1 justify-center"
            />
            <button
              type="button"
              onClick={() => void load(true)}
              aria-label="Искать заново"
              title="Искать заново"
              className="flex size-11 shrink-0 items-center justify-center rounded-lg border border-neutral-border bg-white text-neutral-text shadow-sm transition-colors hover:bg-gray-50"
            >
              <Icon name="refresh" className="text-xl" />
            </button>
          </div>
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-3">
              {priceControl}
              {isCustomControl}
              {discountControl}
            </div>

            <div className="flex flex-wrap items-center gap-3">
              {categoryIdsControl}
              {perPageControl}
              <button
                type="button"
                onClick={() => void load(true)}
                className="inline-flex h-10 items-center gap-2 rounded-lg border border-neutral-border bg-white px-4 text-sm font-bold text-neutral-text shadow-sm transition-colors hover:bg-gray-50"
              >
                <Icon name="refresh" className="text-lg" />
                Искать заново
              </button>
              {autoControl}
            </div>
          </>
        )}

        <FacetChips
          title="Категории"
          facet={categoryFacet}
          selected={categories}
          disabled={categoryIds.length > 0}
          disabledNote="Заданы category_ids: сервер берёт их, а категории по имени не смотрит."
          onToggle={(value) => setCategories((prev) => toggle(prev, value))}
        />
        <FacetChips
          title="Бренды"
          facet={brandFacet}
          selected={brands}
          onToggle={(value) => setBrands((prev) => toggle(prev, value))}
        />
        <FacetChips
          title="Цвет"
          facet={colorFacet}
          selected={colors}
          onToggle={(value) => setColors((prev) => toggle(prev, value))}
        />
        {(onlySofas || sofaTypes.length > 0) && (
          <FacetChips
            title="Тип дивана"
            facet={sofaTypeFacet}
            selected={sofaTypes}
            onToggle={(value) => setAttributeSelection((prev) => ({ ...prev, types: toggle(prev.types, value) }))}
          />
        )}
        {widthCategoryId !== undefined && (width || widthStats?.min !== undefined) && (
          <WidthFilter
            key={attributeScope}
            value={width}
            stats={widthStats}
            onChange={(range) => setAttributeSelection((prev) => ({
              ...prev,
              width: range && { ...range, categoryId: widthCategoryId },
            }))}
          />
        )}
      </div>

      {phone ? (
        <FiltersSheet
          open={filtersOpen}
          onClose={() => setFiltersOpen(false)}
          count={filtersCount}
          onReset={resetFilters}
        >
          {priceControl}
          {isCustomControl}
          {categoryIdsControl}
          {perPageControl}
          <div className="flex flex-col divide-y divide-neutral-border/60 border-t border-neutral-border/60">
            {discountControl}
            {autoControl}
          </div>
        </FiltersSheet>
      ) : null}

      <div className="flex flex-wrap gap-x-5 gap-y-1 text-[13px] text-neutral-text-secondary">
        <Meta label="Найдено" value={results.found === null ? null : num(results.found)} />
        <Meta label="Страниц" value={String(results.page)} />
        <Meta label="Карточек" value={String(results.cards.length)} />
        <Meta label="Компаний" value={results.cards.length ? String(companies) : null} />
        <Meta label="Самая длинная серия" value={longestRun ? String(longestRun) : null} />
        {results.dupes > 0 ? (
          <span className="font-bold text-red-600">Повторов: {results.dupes}</span>
        ) : null}
      </div>

      {failure ? (
        <div className="flex flex-wrap items-center gap-3 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          <span className="font-bold">{failure.status ?? "Сеть"}</span>
          <span className="min-w-0 break-words">
            {failure.detail}
            {failure.status === 429 ? " Подождите несколько секунд и повторите." : ""}
          </span>
          <button
            type="button"
            onClick={() => void load(results.page === 0)}
            className="ml-auto inline-flex h-9 items-center rounded-lg border border-red-200 bg-white px-3 font-bold text-red-700 hover:bg-red-100"
          >
            Повторить
          </button>
        </div>
      ) : null}

      {results.cards.length > 0 ? (
        <div className="grid grid-cols-[minmax(0,1fr)] gap-3 sm:grid-cols-[repeat(auto-fill,minmax(220px,1fr))]">
          {results.cards.map((card, index) => (
            <ProductCard key={`${card.product.id}-${index}`} card={card} run={runs[index]} />
          ))}
        </div>
      ) : null}

      {results.cards.length > 0 ? (
        <p className="text-sm text-neutral-text-secondary">
          «k из n подряд»: товар стоит k-м в серии из n товаров одной компании. При «Рекомендуем»
          серия не длиннее 5, у компании со звездой не длиннее 8. Длиннее бывает, когда
          остальные компании на этом уровне совпадения кончились.
        </p>
      ) : null}

      {results.dupes > 0 ? (
        <p className="text-sm text-red-600">
          Красная рамка: этот товар уже был выше. Страницы одного поиска не должны пересекаться.
        </p>
      ) : null}

      <div className="text-sm text-neutral-text-secondary">
        {loading ? (
          "Ищем…"
        ) : hasMore && !failure ? (
          <button
            type="button"
            onClick={() => void load(false)}
            className="inline-flex h-11 items-center gap-2 rounded-lg border border-neutral-border bg-white px-5 text-sm font-bold text-neutral-text shadow-sm transition-colors hover:bg-gray-50"
          >
            Показать ещё
          </button>
        ) : done ? (
          results.cards.length > 0 ? (
            "Выдача кончилась."
          ) : (
            "Ничего не нашлось. Запрос выполнен, подходящих товаров нет."
          )
        ) : null}
      </div>
      <div ref={sentinel} className="h-px" />

      <RequestLog
        rows={log.map((row) => ({
          ...row,
          status: String(row.status ?? "сеть"),
          ok: row.status === 200,
        }))}
      />

      {lastBody ? (
        <details className="text-xs text-neutral-text-secondary">
          <summary className="cursor-pointer font-semibold">Последний запрос</summary>
          <pre className="mt-2 max-h-80 overflow-auto rounded-lg bg-gray-900 p-2.5 text-[11px] text-gray-200">
            {`POST /api/v1/search\n${JSON.stringify({ searches: [{ collection: "products", ...lastBody }] }, null, 2)}`}
          </pre>
        </details>
      ) : null}

      <p className="max-w-3xl text-[13px] leading-relaxed text-neutral-text-secondary">
        Сервер держит порядок выдачи 10 минут, поэтому страницы одного поиска не пересекаются.
        Страница может прийти короче заказанной и не быть последней: снятый с публикации товар
        просто выпадает. Размер 51 в списке нужен, чтобы увидеть ответ 422.
      </p>
    </>
  );
}

function WidthFilter({
  value,
  stats,
  onChange,
}: {
  value: WidthRange | null;
  stats: Facet["stats"];
  onChange: (range: WidthRange | null) => void;
}) {
  const [minDraft, setMinDraft] = useState("");
  const [maxDraft, setMaxDraft] = useState("");
  const min = widthInMillimeters(minDraft);
  const max = widthInMillimeters(maxDraft);
  const inverted = min !== undefined && max !== undefined && min > max;
  const dirty = min !== value?.min || max !== value?.max;
  const placeholder = (label: string, bound?: number) =>
    bound === undefined ? label : `${label} ${String(bound / MILLIMETERS_PER_CENTIMETER).replace(".", ",")}`;

  return (
    <form
      className="flex flex-wrap items-center gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (dirty && !inverted) onChange(min === undefined && max === undefined ? null : { min, max });
      }}
    >
      <span className="text-sm text-neutral-text-secondary">Ширина, см</span>
      <input
        aria-label="Ширина от, см"
        type="number"
        inputMode="decimal"
        min={0}
        max={100_000_000}
        step="any"
        value={minDraft}
        onChange={(event) => setMinDraft(event.target.value)}
        placeholder={placeholder("от", stats?.min)}
        className={`${CONTROL} w-24 max-sm:min-h-11 max-sm:text-base`}
      />
      <input
        aria-label="Ширина до, см"
        type="number"
        inputMode="decimal"
        min={0}
        max={100_000_000}
        step="any"
        value={maxDraft}
        onChange={(event) => setMaxDraft(event.target.value)}
        placeholder={placeholder("до", stats?.max)}
        className={`${CONTROL} w-24 max-sm:min-h-11 max-sm:text-base`}
      />
      <button
        type="submit"
        className={`${CONTROL} max-sm:min-h-11 disabled:opacity-50`}
        disabled={!dirty || inverted}
      >
        Применить ширину
      </button>
      {value && (
        <button
          type="button"
          className={`${CONTROL} max-sm:min-h-11`}
          onClick={() => {
            setMinDraft("");
            setMaxDraft("");
            onChange(null);
          }}
        >
          Сбросить ширину
        </button>
      )}
      {inverted && <span className="text-sm text-neutral-text-secondary">«До» должно быть не меньше «от»</span>}
    </form>
  );
}

type Run = { index: number; length: number };

/** Номер товара в серии подряд идущих товаров одной компании и длина серии. */
function companyRuns(cards: Card[]): Run[] {
  const runs: Run[] = [];
  let start = 0;
  for (let i = 1; i <= cards.length; i += 1) {
    const same =
      i < cards.length && companyKey(cards[i].product) === companyKey(cards[start].product);
    if (same) continue;
    for (let j = start; j < i; j += 1) runs.push({ index: j - start + 1, length: i - start });
    start = i;
  }
  return runs;
}

function companyKey(product: SearchProduct): string {
  return String(product.company_id ?? product.company_name ?? "");
}

/**
 * Подпись поля: на широком экране слева от контрола, в шторке — над ним
 * (`FilterField`). `code` — сырое имя параметра, как его называет ручка; на
 * широком экране оно и стоит подписью, в шторке контрол шире и подпись
 * по-русски читается быстрее.
 */
function Field({
  phone,
  label,
  code,
  children,
}: {
  phone: boolean;
  label: string;
  code?: string;
  children: React.ReactNode;
}) {
  if (phone) return <FilterField label={label}>{children}</FilterField>;
  return (
    <label className="flex min-w-0 items-center gap-2 text-sm text-neutral-text-secondary">
      {code ?? label}
      {children}
    </label>
  );
}

/** Флажок; в шторке он стоит справа, а строка целиком — цель нажатия. */
function Toggle({
  phone,
  checked,
  onChange,
  label,
}: {
  phone: boolean;
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: string;
}) {
  return (
    <label
      className={
        phone
          ? "flex min-h-11 flex-row-reverse items-center justify-between gap-3 text-sm font-bold text-neutral-text"
          : "flex items-center gap-2 text-sm text-neutral-text-secondary"
      }
    >
      <input
        type="checkbox"
        checked={checked}
        onChange={(event) => onChange(event.target.checked)}
        className={phone ? "size-5 shrink-0 accent-primary" : ""}
      />
      {label}
    </label>
  );
}

function Meta({ label, value }: { label: string; value: string | null }) {
  return (
    <span>
      {label} <b className="font-semibold text-neutral-text tabular-nums">{value || DASH}</b>
    </span>
  );
}

const CHIPS_SHOWN = 24;

/**
 * Значения фасета кнопками, как фильтр в приложении. Выбранное остаётся на
 * экране, даже если в свежих фасетах его нет: иначе снять фильтр было бы нечем.
 */
function FacetChips({
  title,
  facet,
  selected,
  disabled = false,
  disabledNote,
  onToggle,
}: {
  title: string;
  facet: Facet | null;
  selected: string[];
  disabled?: boolean;
  disabledNote?: string;
  onToggle: (value: string) => void;
}) {
  const phone = usePhone();
  const [all, setAll] = useState(false);
  const counts = (facet?.counts ?? []).filter((row) => row.value);
  const missing = selected.filter((value) => !counts.some((row) => row.value === value));
  const rows = [...missing.map((value) => ({ value, count: null })), ...counts];
  if (rows.length === 0) return null;
  // На телефоне полоса прокручивается и держит все значения в одной строке:
  // два десятка чипов в перенос — это экран прокрутки до товаров. «Все N»
  // раскладывает их рядами, когда нужно охватить список глазами.
  const collapsed = rows.filter((row, index) => index < CHIPS_SHOWN || selected.includes(row.value));
  const shown = all || phone ? rows : collapsed;
  const hiddenCount = rows.length - collapsed.length;
  const expandable = phone ? rows.length > 3 : hiddenCount > 0;
  const expand = expandable ? (
    <button
      type="button"
      onClick={() => setAll((value) => !value)}
      className="h-9 shrink-0 rounded-full px-3 text-[13px] font-semibold text-primary hover:bg-blue-50 md:h-8"
    >
      {all ? "Свернуть" : phone ? `Все ${rows.length}` : `Ещё ${hiddenCount}`}
    </button>
  ) : null;

  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-sm font-semibold text-neutral-text">{title}</span>
      {disabled && disabledNote ? (
        <span className="text-[13px] text-neutral-text-secondary">{disabledNote}</span>
      ) : null}
      <div className={phone && !all ? "flex gap-1.5 overflow-x-auto" : "flex flex-wrap gap-1.5"}>
        {phone ? expand : null}
        {shown.map((row) => {
          const active = selected.includes(row.value);
          return (
            <button
              key={row.value}
              type="button"
              disabled={disabled}
              aria-pressed={active}
              onClick={() => onToggle(row.value)}
              className={`inline-flex h-9 shrink-0 items-center gap-1.5 rounded-full border px-3 text-[13px] transition-colors disabled:opacity-40 md:h-8 ${
                active
                  ? "border-primary bg-primary text-white"
                  : "border-neutral-border bg-white text-neutral-text hover:bg-gray-50"
              }`}
            >
              {row.value}
              <span className={active ? "text-white/80" : "text-neutral-text-secondary"}>
                {row.count === null ? DASH : num(row.count)}
              </span>
            </button>
          );
        })}
        {phone ? null : expand}
      </div>
    </div>
  );
}

function rubles(value: number): string {
  return `${value.toLocaleString("ru-RU", { maximumFractionDigits: 2 })} ₽`;
}

function stockLabel(product: SearchProduct): string {
  if (product.quantity === undefined) return "Под заказ";
  return product.in_stock ? "В наличии" : "Нет в наличии";
}

function ProductCard({ card, run }: { card: Card; run: Run | undefined }) {
  const { product, dupe, position } = card;
  const [raw, setRaw] = useState(false);
  const priority = product.company_priority_rank !== undefined;

  return (
    <article
      className={`flex flex-col overflow-hidden rounded-xl border bg-white shadow-sm ${
        dupe ? "border-red-500 ring-1 ring-red-500" : "border-neutral-border"
      }`}
    >
      <div className="relative aspect-square max-w-full bg-gray-100">
        {product.image_thumbnail ? (
          // Обычный img, а не next/image: файлы лежат в Object Storage, чей
          // хост в remotePatterns не заведён.
          <img
            src={product.image_thumbnail}
            alt=""
            loading="lazy"
            className="h-full w-full object-cover"
          />
        ) : (
          <span className="absolute inset-0 grid place-items-center text-xs text-neutral-text-secondary">
            Нет фото
          </span>
        )}
        <span className="absolute left-2 top-2 rounded-md bg-black/75 px-1.5 py-0.5 text-[11px] font-semibold text-white tabular-nums">
          #{position}
        </span>
        {product.has_discount ? (
          <span className="absolute right-2 top-2 rounded-md bg-red-600 px-1.5 py-0.5 text-[11px] font-semibold text-white">
            Скидка
          </span>
        ) : null}
      </div>

      <div className="flex flex-1 flex-col gap-2 p-3">
        <p className="line-clamp-3 font-semibold leading-snug text-neutral-text">
          {product.name}
          {dupe ? <span className="ml-1 text-red-600">повтор</span> : null}
        </p>

        <div className="flex flex-wrap items-baseline gap-2">
          <span className="font-semibold text-neutral-text">
            {product.price > 0 ? rubles(product.price) : "Цена не указана"}
          </span>
          {product.unit ? (
            <span className="text-[12px] text-neutral-text-secondary">/ {product.unit}</span>
          ) : null}
          {product.has_discount && product.old_price !== undefined ? (
            <span className="text-[12px] text-neutral-text-secondary line-through">
              {rubles(product.old_price)}
            </span>
          ) : null}
        </div>

        <p className="text-[13px] text-neutral-text-secondary">
          {stockLabel(product)}
          {product.is_custom ? " · на заказ" : ""}
          {product.brand ? ` · ${product.brand}` : ""}
        </p>
        <p className="truncate text-[13px] text-neutral-text-secondary">
          {product.category_name || "Без категории"}
        </p>

        <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-[13px]">
          <span className="min-w-0 truncate font-semibold text-neutral-text">
            {priority ? <span title="Компания из списка приоритетов">★ </span> : null}
            {product.company_name || `Компания ${product.company_id ?? DASH}`}
          </span>
          {run ? (
            <span className="shrink-0 rounded-md bg-gray-100 px-1.5 py-0.5 text-[11px] text-neutral-text-secondary tabular-nums">
              {run.index} из {run.length} подряд
            </span>
          ) : null}
        </div>

        <div className="mt-auto flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-neutral-text-secondary">
          <span>id {product.id}</span>
          {product.company_id !== undefined ? <span>company {product.company_id}</span> : null}
          {priority ? <span>rank {product.company_priority_rank}</span> : null}
          <button
            type="button"
            onClick={() => setRaw((value) => !value)}
            className="ml-auto inline-flex h-9 items-center rounded-md border border-neutral-border px-2.5 hover:bg-gray-50 md:h-auto md:px-2 md:py-0.5"
          >
            JSON
          </button>
        </div>
      </div>

      {raw ? (
        <pre className="mx-3 mb-3 max-h-80 overflow-auto rounded-lg bg-gray-900 p-2.5 text-[11px] text-gray-200">
          {JSON.stringify(product, null, 2)}
        </pre>
      ) : null}
    </article>
  );
}
