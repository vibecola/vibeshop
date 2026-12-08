"use client";

import { useEffect, useRef, useState } from "react";
import { BTN_LINE, BTN_LINK, BTN_PRIMARY } from "./field";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { SearchField } from "@/components/expert-procurement/ui";
import { Icon } from "@/components/icons";
import { Checkbox } from "@/components/ui/Checkbox";
import { money, num } from "@/lib/format";
import { indexPriceKopecks } from "@/lib/procurement-company-logic";
import { typesenseSearch } from "@/lib/typesense";

/** Товар в форме предложения: то, что нужно строке, без похода за карточкой. */
export type OfferLine = {
  product_id: number;
  name: string;
  image_url: string | null;
  price_kopecks: number | null;
  /** «арт. BG-08 · в наличии 3 шт»; у товара из прежнего предложения `null`. */
  meta: string | null;
  /** Товар сняли с продажи после ответа: сервер его больше не примет. */
  gone?: boolean;
};

type Doc = {
  id: string | number;
  name?: string;
  sku?: string;
  image_thumbnail?: string;
  price?: number | null;
  in_stock?: boolean;
  quantity?: number;
  unit?: string;
};

const SEARCH_DELAY_MS = 250;
const PER_PAGE = 50;

/** Предложить можно только опубликованный товар с категорией: остальные сервер вернёт с 422. */
const FILTER = "is_published:=true && category_id:>0";

function stockText(doc: Doc): string {
  if (doc.in_stock === false) return "нет в наличии";
  if (typeof doc.quantity === "number" && doc.quantity > 0) {
    return `в наличии ${num(doc.quantity)} ${doc.unit || "шт"}`;
  }
  return "под заказ";
}

function lineOf(doc: Doc): OfferLine {
  const id = Number(doc.id);
  return {
    product_id: id,
    name: doc.name ?? `Товар #${id}`,
    image_url: doc.image_thumbnail ?? null,
    // В индексе цена в рублях, предложение считает в копейках.
    price_kopecks: indexPriceKopecks(doc.price),
    meta: [doc.sku ? `арт. ${doc.sku}` : null, stockText(doc)].filter(Boolean).join(" · "),
  };
}

/**
 * Выбор товаров из каталога компании для предложения. «Готово» возвращает весь выбранный набор.
 */
export function ProductPickerSheet({
  open,
  onClose,
  target,
  selected,
  limit,
  onDone,
  onCustom,
}: {
  open: boolean;
  onClose: () => void;
  /** Короткий текст заявки для подзаголовка. */
  target: string | null;
  selected: OfferLine[];
  /** Сколько товаров ещё влезает вместе с уже отмеченными здесь. */
  limit: number;
  onDone: (lines: OfferLine[]) => void;
  /** Открыть форму своего товара. */
  onCustom: () => void;
}) {
  const [picked, setPicked] = useState<OfferLine[]>(selected);
  const [query, setQuery] = useState("");
  const [rows, setRows] = useState<OfferLine[]>([]);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const requestId = useRef(0);

  // Каждое открытие начинает с того, что сейчас в форме, и с пустого поиска.
  const [wasOpen, setWasOpen] = useState(open);
  if (wasOpen !== open) {
    setWasOpen(open);
    if (open) {
      setPicked(selected);
      setQuery("");
    }
  }

  useEffect(() => {
    if (!open) return;
    const id = (requestId.current += 1);
    setState("loading");
    const timer = window.setTimeout(() => {
      typesenseSearch<Doc>({
        collection: "products",
        q: query.trim() || "*",
        query_by: "name,sku",
        query_by_weights: "4,2",
        per_page: PER_PAGE,
        filter_by: FILTER,
      })
        .then((main) => {
          if (id !== requestId.current) return;
          if (main.error) throw new Error(main.error);
          setRows((main.hits ?? []).map((hit) => lineOf(hit.document)));
          setState("ready");
        })
        .catch(() => {
          if (id !== requestId.current) return;
          setRows([]);
          setState("error");
        });
    }, SEARCH_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [open, query]);

  const pickedIds = new Set(picked.map((line) => line.product_id));
  const full = picked.length >= limit;

  const toggle = (line: OfferLine) => {
    if (pickedIds.has(line.product_id)) {
      setPicked(picked.filter((item) => item.product_id !== line.product_id));
    } else if (!full) {
      setPicked([...picked, line]);
    }
  };

  const trimmed = query.trim();
  const empty = trimmed
    ? `Ничего не нашлось по запросу «${trimmed}». Проверьте название или артикул.`
    : "В каталоге пока нет опубликованных товаров.";
  // Очистка выбора тоже сохраняется.
  const changed =
    picked.length !== selected.length ||
    picked.some((line, index) => line.product_id !== selected[index]?.product_id);

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      wide
      title="Товары из каталога"
      subtitle={target ?? undefined}
      toolbar={
        <div className="flex flex-col gap-2.5">
          <SearchField
            value={query}
            onChange={setQuery}
            label="Поиск по каталогу"
            placeholder="Название или артикул"
          />
          <button type="button" onClick={onCustom} className={`${BTN_LINK} self-start`}>
            Товара нет в каталоге
          </button>
        </div>
      }
      footer={
        <div className="flex flex-wrap items-center gap-3">
          <p className="min-w-0 flex-1 text-sm font-bold text-neutral-text">
            Выбрано {picked.length}
            {full ? (
              <span className="ml-2 font-normal text-neutral-text-secondary">
                Больше не поместится
              </span>
            ) : null}
          </p>
          <button type="button" onClick={onClose} className={`${BTN_LINE} max-md:hidden`}>
            Отмена
          </button>
          <button
            type="button"
            disabled={!changed}
            onClick={() => onDone(picked)}
            className={`${BTN_PRIMARY} max-md:w-full`}
          >
            Готово
          </button>
        </div>
      }
    >
      <div className="-mx-4 -my-4 md:-mx-6 md:-my-5">
        {state === "error" ? (
          <p className="m-0 p-4 text-sm text-red-600 md:px-6" role="alert">
            Поиск не ответил. Попробуйте ещё раз.
          </p>
        ) : state === "loading" && rows.length === 0 ? (
          <p className="m-0 p-4 text-sm text-neutral-text-secondary md:px-6" role="status">
            Ищем…
          </p>
        ) : state === "ready" && rows.length === 0 ? (
          <p className="m-0 p-4 text-sm text-neutral-text-secondary md:px-6" role="status">
            {empty}
          </p>
        ) : null}

        {rows.length > 0 && state !== "error" ? (
          <ul
            aria-label="Товары каталога"
            aria-busy={state === "loading"}
            className={`m-0 list-none p-0 transition-opacity duration-fast ${state === "loading" ? "opacity-60" : ""}`}
          >
            {rows.map((row) => {
              const on = pickedIds.has(row.product_id);
              const locked = !on && full;
              return (
                <li key={row.product_id} className="border-b border-gray-100 last:border-b-0">
                  <label
                    title={locked ? "Больше не поместится" : undefined}
                    className={`flex min-h-[72px] items-center gap-3 px-4 py-2.5 transition-colors duration-fast md:px-6 ${
                      on ? "bg-primary/5" : ""
                    } ${locked ? "cursor-not-allowed opacity-60" : "cursor-pointer md:hover:bg-gray-50"}`}
                  >
                    <Checkbox checked={on} disabled={locked} onChange={() => toggle(row)} />
                    <Thumb url={row.image_url} />
                    <span className="min-w-0 flex-1">
                      <span className="line-clamp-2 text-sm font-bold leading-snug text-neutral-text">
                        {row.name}
                      </span>
                      {row.meta ? (
                        <span className="mt-0.5 block text-[13px] text-neutral-text-secondary">
                          {row.meta}
                        </span>
                      ) : null}
                    </span>
                    <span className="shrink-0 whitespace-nowrap text-sm font-bold tabular-nums text-neutral-text">
                      {row.price_kopecks !== null ? money(row.price_kopecks) : "Цена по запросу"}
                    </span>
                  </label>
                </li>
              );
            })}
          </ul>
        ) : null}
        {state === "ready" && rows.length >= PER_PAGE ? (
          <p className="m-0 border-t border-gray-100 px-4 py-2.5 text-[13px] text-neutral-text-secondary md:px-6">
            Показаны первые {PER_PAGE}. Уточните поиском.
          </p>
        ) : null}
      </div>
    </BottomSheet>
  );
}

export function Thumb({ url, dim = false, size = "regular" }: { url: string | null; dim?: boolean; size?: "compact" | "regular" }) {
  const [broken, setBroken] = useState(false);
  return (
    <span className={`block shrink-0 overflow-hidden rounded-lg bg-proc-neutral ${size === "compact" ? "size-11" : "size-12 md:size-14"}`}>
      {url && !broken ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={url}
          alt=""
          loading="lazy"
          onError={() => setBroken(true)}
          className={`size-full object-cover ${dim ? "opacity-50" : ""}`}
        />
      ) : (
        <span className="flex size-full items-center justify-center text-neutral-text-secondary">
          <Icon name="image" className="text-xl" />
        </span>
      )}
    </span>
  );
}
