"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import { tablistKeyDown } from "@/components/cabinet/tablist";
import {
  coveredBy,
  productNote,
  sectionOf,
  separatePicks,
  type PickedProduct,
} from "@/lib/company-discount-logic";
import type { ProductScope } from "@/lib/product-scope";
import { formatPrice, searchProductsForVariant, type ProductDoc } from "@/lib/products";

import { FIELD, PANE, PANE_HEAD, PANE_HINT, PANE_LIST, PANE_TITLE } from "./ui";

/**
 * Панель «Отдельные товары»: поиск по своим товарам, отбор по разделу и
 * вкладки «Все | Выбранные · N».
 *
 * Ищет тем же поиском, что окно «добавить вариант» в редакторе товара
 * (`searchProductsForVariant`): кабинет — ключом компании, уже суженным до
 * своих товаров, админка — своим ключом с фильтром по компании. Второй поиск
 * по товарам компании разошёлся бы с первым в том, что считать «своим».
 * Отбор по разделу — `category_ids` документа: раздел вместе с подразделами.
 *
 * «Выбранные» — список отмеченного поштучно из памяти формы, без запроса;
 * поиск и раздел там сужают этот список, а не уводят на «Все». У
 * товаров, пришедших с сервера в составе скидки, там только название, артикул
 * и признак своей акции: цены и миниатюры сервер в наборе не отдаёт.
 *
 * Товар здесь — конкретный вариант, а не группа: отмеченный цвет получает
 * промокод, соседние нет. Так его и считает сервер.
 */

/** Своя акция у документа Typesense: так же её понимает сервер (`old_price` выше цены). */
function onSale(doc: ProductDoc): boolean {
  if (doc.has_discount === false) return false;
  return (
    typeof doc.old_price === "number" && typeof doc.price === "number" && doc.old_price > doc.price
  );
}

function pickOf(doc: ProductDoc, categoryName: string | null): PickedProduct {
  const id = Number(doc.id);
  return {
    id,
    name: doc.name ?? `Товар #${id}`,
    sku: doc.sku ?? null,
    on_sale: onSale(doc),
    category_ids: doc.category_ids ?? (doc.category_id ? [doc.category_id] : []),
    category_name: categoryName,
    image_thumbnail: doc.image_thumbnail ?? null,
    price: typeof doc.price === "number" ? doc.price : null,
    old_price: typeof doc.old_price === "number" ? doc.old_price : null,
  };
}

const SEARCH_DELAY_MS = 250;
/** Сколько товаров показать за раз. Остальные находятся поиском и разделом. */
const PER_PAGE = 50;

type Tab = "all" | "picked";

/** Отбор внутри «Выбранных»: по названию и артикулу, по разделу — где он известен. */
function matchesPick(pick: PickedProduct, text: string, category: number | null): boolean {
  if (category !== null && !(pick.category_ids ?? []).includes(category)) return false;
  if (!text) return true;
  const needle = text.toLowerCase();
  return (
    pick.name.toLowerCase().includes(needle) || (pick.sku ?? "").toLowerCase().includes(needle)
  );
}

export function ProductPicker({
  scope,
  forCompany,
  products,
  categoryIds,
  categories,
  excludeOnSale,
  onChange,
}: {
  scope: ProductScope;
  /** Кабинет компании, а не админка: от этого зависят слова. */
  forCompany: boolean;
  products: PickedProduct[];
  categoryIds: number[];
  /** Разделы для списка отбора, по порядку дерева и с глубиной. */
  categories: { id: number; name: string; depth: number }[];
  excludeOnSale: boolean;
  onChange: (next: PickedProduct[]) => void;
}) {
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState<number | null>(null);
  const [tab, setTab] = useState<Tab>("all");
  const [results, setResults] = useState<ProductDoc[]>([]);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  // Ответ на прошлую букву, придя последним, перезаписал бы выдачу по текущей.
  const requestId = useRef(0);

  useEffect(() => {
    if (tab !== "all") return;
    const id = (requestId.current += 1);
    setState("loading");
    const timer = window.setTimeout(() => {
      searchProductsForVariant(query.trim(), scope, {
        categoryId: category,
        perPage: PER_PAGE,
        // Товар без раздела не выходит на витрину: купить его нельзя, и сервер
        // такой в промокод не примет.
        categorizedOnly: true,
      })
        .then((docs) => {
          if (id !== requestId.current) return;
          setResults(docs);
          setState("ready");
        })
        .catch(() => {
          if (id !== requestId.current) return;
          setResults([]);
          setState("error");
        });
    }, SEARCH_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [query, category, scope, tab]);

  const names = useMemo(() => new Map(categories.map((c) => [c.id, c.name])), [categories]);
  const pickedIds = new Set(products.map((product) => product.id));
  const separate = separatePicks({ products, categoryIds, excludeOnSale });

  const trimmed = query.trim();
  const rows: PickedProduct[] =
    tab === "picked"
      ? separate.filter((pick) => matchesPick(pick, trimmed, category))
      : results.map((doc) =>
          pickOf(
            doc,
            doc.category_name ?? (doc.category_id ? (names.get(doc.category_id) ?? null) : null),
          ),
        );

  const toggle = (row: PickedProduct) => {
    if (pickedIds.has(row.id)) onChange(products.filter((product) => product.id !== row.id));
    else onChange([...products, row]);
  };

  const nothingFound = trimmed
    ? `Ничего не нашлось по запросу «${trimmed}». Проверьте название или артикул.`
    : category !== null
      ? "В этом разделе нет товаров."
      : forCompany
        ? "У вас пока нет товаров."
        : "У компании пока нет товаров.";
  let empty: string | null = null;
  if (tab === "picked" && separate.length === 0) {
    empty = "Отдельно товары пока не выбраны. Отметьте их на вкладке «Все».";
  } else if (tab === "picked" && rows.length === 0) {
    empty = nothingFound;
  } else if (tab === "all" && state === "ready" && results.length === 0) {
    empty = nothingFound;
  }
  const truncated = tab === "all" && state === "ready" && results.length >= PER_PAGE;

  const tabClass = (on: boolean) =>
    `-mb-px h-11 cursor-pointer border-0 border-b-2 bg-transparent px-3 transition-[scale,color,border-color] duration-fast ease-settle active:scale-[0.97] ${
      on ? "border-primary-dark font-bold text-primary-dark" : "border-transparent text-[#4a5866]"
    }`;

  return (
    <div className={PANE}>
      <div className={PANE_HEAD}>
        <h3 className={PANE_TITLE}>Отдельные товары</h3>
        <p className={PANE_HINT}>Например, пара диванов без всего раздела</p>
        <div className="mt-2.5 flex flex-wrap gap-2">
          <div className="flex h-11 min-w-0 flex-[1_1_200px] items-center gap-2 rounded-lg border border-neutral-border bg-white px-3 text-neutral-text-secondary focus-within:border-primary focus-within:shadow-[0_0_0_3px_#d4e7fd]">
            <svg
              width="18"
              height="18"
              viewBox="0 0 18 18"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
              aria-hidden="true"
              className="shrink-0"
            >
              <circle cx="8" cy="8" r="5.5" />
              <path d="m12.2 12.2 3.8 3.8" />
            </svg>
            <label htmlFor="promo-q" className="sr-only">
              Найти товар по названию или артикулу
            </label>
            <input
              id="promo-q"
              type="search"
              placeholder="Название или артикул"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              className="h-full min-w-0 flex-1 border-0 bg-transparent p-0 text-[15px] text-neutral-text outline-none focus:ring-0"
            />
          </div>
          <label htmlFor="promo-cat" className="sr-only">
            Раздел
          </label>
          <select
            id="promo-cat"
            className={`${FIELD} min-w-0 flex-[1_1_100%] pr-8 @min-[700px]:flex-[0_1_180px]`}
            value={category ?? ""}
            onChange={(event) =>
              setCategory(event.target.value ? Number(event.target.value) : null)
            }
          >
            <option value="">Все разделы</option>
            {categories.map((option) => (
              <option key={option.id} value={option.id}>
                {"  ".repeat(option.depth)}
                {option.name}
              </option>
            ))}
          </select>
        </div>
        <div
          role="tablist"
          aria-label="Какие товары показать"
          onKeyDown={tablistKeyDown}
          className="-mb-3 mt-2.5 flex gap-1 border-b border-neutral-border"
        >
          <button
            type="button"
            role="tab"
            id="promo-tab-all"
            aria-controls="promo-tabpanel"
            aria-selected={tab === "all"}
            tabIndex={tab === "all" ? 0 : -1}
            onClick={() => setTab("all")}
            className={tabClass(tab === "all")}
          >
            Все
          </button>
          <button
            type="button"
            role="tab"
            id="promo-tab-picked"
            aria-controls="promo-tabpanel"
            aria-selected={tab === "picked"}
            tabIndex={tab === "picked" ? 0 : -1}
            onClick={() => {
              setTab("picked");
              setQuery("");
              setCategory(null);
            }}
            className={tabClass(tab === "picked")}
          >
            Выбранные · {separate.length}
          </button>
        </div>
      </div>

      <div
        id="promo-tabpanel"
        role="tabpanel"
        aria-labelledby={tab === "all" ? "promo-tab-all" : "promo-tab-picked"}
      >
        {tab === "all" && state === "error" ? (
          <p className="m-0 p-4 text-error-text" role="alert">
            Поиск не ответил. Попробуйте ещё раз.
          </p>
        ) : tab === "all" && state === "loading" && results.length === 0 ? (
          <p className="m-0 p-4 text-neutral-text-secondary" role="status">
            Ищем…
          </p>
        ) : empty ? (
          <p className="m-0 p-4 text-neutral-text-secondary" role="status">
            {empty}
          </p>
        ) : null}

        {rows.length > 0 && !(tab === "all" && state === "error") ? (
          <ul
            className={`${PANE_LIST} transition-opacity duration-fast ${
              tab === "all" && state === "loading" ? "opacity-60" : ""
            }`}
            aria-label="Товары компании"
            aria-busy={tab === "all" && state === "loading"}
          >
            {rows.map((row) => {
              // Раздел, где лежит товар, и раздел, который сам даёт ему
              // скидку, расходятся у акционного под флажком: его можно
              // отметить поштучно, и отметка главнее флажка.
              const section = sectionOf(row, categoryIds);
              const cover = coveredBy(row, categoryIds, excludeOnSale);
              const picked = pickedIds.has(row.id);
              const note = productNote({
                onSale: row.on_sale,
                picked,
                sectionName: section === null ? null : (names.get(section) ?? "отмеченный"),
                excludeOnSale,
              });
              const meta = [row.sku ? `Арт. ${row.sku}` : null, row.category_name || null]
                .filter(Boolean)
                .join(" · ");
              const hasOld =
                typeof row.old_price === "number" &&
                typeof row.price === "number" &&
                row.old_price > row.price;
              return (
                <li key={row.id}>
                  <label className="flex cursor-pointer items-center gap-3 px-4 py-2 transition-colors duration-fast active:bg-[#eaf1fb] pointer-hover:bg-[#f6f8fa]">
                    <input
                      type="checkbox"
                      className="promo-check"
                      checked={cover !== null || picked}
                      disabled={cover !== null}
                      onChange={() => toggle(row)}
                    />
                    {row.image_thumbnail ? (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img
                        src={row.image_thumbnail}
                        alt=""
                        width={48}
                        height={48}
                        loading="lazy"
                        className="size-12 shrink-0 rounded-md bg-[#eef1f4] object-cover"
                      />
                    ) : (
                      <span
                        className="grid size-12 shrink-0 place-items-center rounded-md bg-[#eef1f4] text-[#8a98a6]"
                        aria-hidden="true"
                      >
                        <svg
                          width="20"
                          height="20"
                          viewBox="0 0 20 20"
                          fill="none"
                          stroke="currentColor"
                          strokeWidth="1.5"
                          strokeLinejoin="round"
                        >
                          <rect x="2.5" y="4" width="15" height="12" rx="2" />
                          <circle cx="7.5" cy="8.5" r="1.5" />
                          <path d="m3 15 4.5-4.5 3 3 2.5-2.5L17 15" />
                        </svg>
                      </span>
                    )}
                    <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                      <span className="line-clamp-2">{row.name}</span>
                      {meta ? (
                        <span className="text-[13px] text-neutral-text-secondary">{meta}</span>
                      ) : null}
                      {note ? (
                        <span
                          className={
                            note.warn
                              ? "self-start rounded bg-[#fff1d6] px-1.5 py-px text-[13px] text-[#7a4500]"
                              : "text-[13px] text-neutral-text-secondary"
                          }
                        >
                          {note.text}
                        </span>
                      ) : null}
                    </span>
                    {typeof row.price === "number" ? (
                      <span className="flex flex-col items-end whitespace-nowrap tabular-nums">
                        <span>{formatPrice(row.price)}</span>
                        {hasOld ? (
                          <span className="text-[13px] text-neutral-text-secondary line-through">
                            {formatPrice(row.old_price as number)}
                          </span>
                        ) : null}
                      </span>
                    ) : null}
                  </label>
                </li>
              );
            })}
          </ul>
        ) : null}
        {truncated ? (
          <p className="m-0 border-t border-neutral-border px-4 py-2.5 text-sm text-neutral-text-secondary">
            Показаны первые {PER_PAGE}. Уточните поиском или разделом.
          </p>
        ) : null}
      </div>
    </div>
  );
}
