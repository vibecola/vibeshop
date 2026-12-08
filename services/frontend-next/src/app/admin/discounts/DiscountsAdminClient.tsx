"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { AdminPage } from "@/components/admin/AdminPage";
import { AdminEmpty, AdminError, AdminSkeleton } from "@/components/admin/States";
import { oneOf, useUrlQuery } from "@/components/admin/useUrlQuery";
import { SegmentedControl } from "@/components/analytics/SegmentedControl";
import { Icon } from "@/components/icons";
import { useToast } from "@/components/ui/Toast";
import {
  ADMIN_DISCOUNTS_PAGE,
  fetchAdminDiscounts,
  type AdminDiscountRow,
} from "@/lib/company-discount";
import { END_REASON_TITLES, SCOPE_TITLES, untilLabel } from "@/lib/company-discount-logic";
import { money, plural } from "@/lib/format";

/**
 * Сводка промокодов БЛАГО: у кого какой, на что и что он дал за 30 дней.
 *
 * Отбор живёт в адресе (`status`, `q`), как у остальных списков админки:
 * вернувшись из карточки компании, админ находит список там же. «Действующие»
 * стоят по умолчанию и в адрес не пишутся.
 *
 * Строка — ссылка на экран скидки компании: здесь только смотрят, правят там.
 */

const FILTERS = [
  { value: "active", label: "Действующие" },
  { value: "all", label: "Вся история" },
] as const;

type Status = (typeof FILTERS)[number]["value"];
type Query = { status: Status; q: string };

const CODEC = {
  parse: (params: URLSearchParams): Query => ({
    status: oneOf(params, "status", ["active", "all"] as const),
    q: params.get("q") ?? "",
  }),
  serialize: (state: Query) => ({
    status: state.status === "active" ? null : state.status,
    q: state.q,
  }),
};

const SEARCH_DELAY_MS = 300;

const MSK_DATE = new Intl.DateTimeFormat("ru-RU", {
  timeZone: "Europe/Moscow",
  day: "numeric",
  month: "short",
  year: "numeric",
});

function dateLabel(iso: string): string {
  const ms = Date.parse(iso);
  return Number.isFinite(ms) ? MSK_DATE.format(new Date(ms)) : "";
}

/** Сервер отдаёт рубли `Decimal`-ом, то есть строкой; `money` ждёт копейки. */
function rubles(value: number | string): string {
  const amount = Number(value);
  return money(Number.isFinite(amount) ? Math.round(amount * 100) : null);
}

function scopeLine(row: AdminDiscountRow): string {
  if (row.discount.scope !== "selected") return SCOPE_TITLES.all;
  const parts: string[] = [];
  if (row.categories_count) {
    parts.push(plural(row.categories_count, "категория", "категории", "категорий"));
  }
  if (row.products_count) parts.push(plural(row.products_count, "товар", "товара", "товаров"));
  return parts.length ? parts.join(", ") : SCOPE_TITLES.selected;
}

type State = "loading" | "ready" | "error";

export function DiscountsAdminClient() {
  const toast = useToast();
  const [query, setQuery] = useUrlQuery(CODEC);
  const [text, setText] = useState(query.q);
  const [items, setItems] = useState<AdminDiscountRow[]>([]);
  const [total, setTotal] = useState(0);
  const [state, setState] = useState<State>("loading");
  const [error, setError] = useState("");
  const [loadingMore, setLoadingMore] = useState(false);
  // Отбор переключают быстрее сети: ответ на прошлый, придя вторым, затёр бы текущий.
  const requestId = useRef(0);

  // Поиск пишется в адрес с задержкой: каждая буква иначе стоила бы запроса.
  useEffect(() => {
    if (text === query.q) return;
    const timer = window.setTimeout(() => setQuery((prev) => ({ ...prev, q: text })), SEARCH_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [text, query.q, setQuery]);

  const load = useCallback(async (next: Query) => {
    const id = (requestId.current += 1);
    setState("loading");
    const result = await fetchAdminDiscounts({ status: next.status, q: next.q, offset: 0 });
    if (id !== requestId.current) return;
    if (!result.ok) {
      setError(result.error);
      setState("error");
      return;
    }
    setItems(result.data.items);
    setTotal(result.data.total);
    setState("ready");
  }, []);

  useEffect(() => {
    void load(query);
  }, [query, load]);

  const loadMore = async () => {
    const id = requestId.current;
    setLoadingMore(true);
    const result = await fetchAdminDiscounts({
      status: query.status,
      q: query.q,
      offset: items.length,
    });
    setLoadingMore(false);
    if (id !== requestId.current) return;
    if (!result.ok) {
      toast(result.error, "error");
      return;
    }
    // Склейка по id скидки: между страницами могли поставить новую, и строка
    // приехала бы второй раз со сдвинутым offset.
    setItems((prev) => {
      const seen = new Set(prev.map((row) => row.discount.id));
      return [...prev, ...result.data.items.filter((row) => !seen.has(row.discount.id))];
    });
    setTotal(result.data.total);
  };

  return (
    <AdminPage
      title="Промокод БЛАГО"
      description="У кого из компаний какой промокод. Покупатели видят его только в корзине приложения."
    >
      <div className="flex flex-col gap-3 md:flex-row md:items-center">
        <SegmentedControl
          options={FILTERS}
          value={query.status}
          onChange={(status) => setQuery((prev) => ({ ...prev, status }))}
          ariaLabel="Какие промокоды показать"
          stretch
        />
        <label className="relative min-w-0 flex-1">
          <Icon
            name="search"
            className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-lg text-neutral-text-secondary"
          />
          <input
            type="search"
            value={text}
            onChange={(event) => setText(event.target.value)}
            maxLength={100}
            placeholder="Название компании"
            aria-label="Поиск по компании"
            className="h-10 w-full rounded-lg border border-neutral-border bg-white pl-10 pr-3 text-sm text-neutral-text outline-none focus:border-primary"
          />
        </label>
        {state === "ready" ? (
          <p className="shrink-0 text-sm text-neutral-text-secondary">
            {plural(total, "промокод", "промокода", "промокодов")}
          </p>
        ) : null}
      </div>

      {state === "loading" ? <AdminSkeleton rows={5} height="h-20" /> : null}

      {state === "error" ? <AdminError text={error} onRetry={() => void load(query)} /> : null}

      {state === "ready" && items.length === 0 ? (
        <AdminEmpty
          icon="sell"
          title={query.q ? "Ничего не нашлось" : "Промокодов нет"}
          text={
            query.status === "active"
              ? "Ни одна компания сейчас не даёт промокод БЛАГО."
              : "Промокод БЛАГО ещё никто не ставил."
          }
        />
      ) : null}

      {state === "ready" && items.length > 0 ? (
        <div className="flex flex-col gap-3">
          <ul className="flex flex-col gap-2.5">
            {items.map((row) => (
              <DiscountRow key={row.discount.id} row={row} />
            ))}
          </ul>
          {items.length < total ? (
            <button
              type="button"
              onClick={() => void loadMore()}
              disabled={loadingMore}
              className="mx-auto inline-flex h-11 items-center gap-2 rounded-lg border border-neutral-border bg-white px-5 text-sm font-bold text-neutral-text shadow-sm transition-colors hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-40"
            >
              {loadingMore
                ? "Загружаем…"
                : `Показать ещё ${Math.min(ADMIN_DISCOUNTS_PAGE, total - items.length)}`}
            </button>
          ) : null}
        </div>
      ) : null}
    </AdminPage>
  );
}

function DiscountRow({ row }: { row: AdminDiscountRow }) {
  const { discount } = row;
  const ended = discount.ended_at !== null;
  return (
    <li>
      <a
        href={`/admin/companies/${row.company_id}/discount`}
        className="grid gap-x-6 gap-y-2 rounded-xl border border-neutral-border bg-white px-4 py-3.5 shadow-xs transition-colors hover:border-primary/40 md:grid-cols-[minmax(0,2fr)_minmax(0,2fr)_minmax(0,1fr)] md:items-center"
      >
        <div className="flex min-w-0 items-baseline gap-3">
          <span
            className={`shrink-0 text-xl font-bold tracking-[-0.02em] ${
              ended ? "text-neutral-text-secondary" : "text-neutral-text"
            }`}
          >
            −{discount.percent}%
          </span>
          <span className="min-w-0">
            <span className="block truncate text-sm font-bold text-neutral-text">{row.company_name}</span>
            <span className="block text-xs text-neutral-text-secondary">
              {row.created_by_kind === "admin" ? "Поставил админ" : "Поставила компания"},{" "}
              {dateLabel(discount.created_at)}
            </span>
          </span>
        </div>

        <div className="min-w-0 text-sm text-neutral-text">
          <span className="block">
            {scopeLine(row)}
            {discount.exclude_on_sale ? ", без акционных" : ""}
          </span>
          <span className="block text-xs text-neutral-text-secondary">
            {ended
              ? `${END_REASON_TITLES[discount.end_reason ?? ""] ?? "Завершена"} ${dateLabel(discount.ended_at!)}`
              : (untilLabel(discount.ends_at, "long") ?? "Без срока")}
          </span>
        </div>

        <div className="text-sm text-neutral-text md:text-right">
          <span className="block">
            {plural(row.orders_30d, "заказ", "заказа", "заказов")} за 30 дней
          </span>
          <span className="block text-xs text-neutral-text-secondary">
            скидка {rubles(row.promo_discount_30d)}
          </span>
        </div>
      </a>
    </li>
  );
}
