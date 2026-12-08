"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import { AdminPage } from "@/components/admin/AdminPage";
import { SegmentedControl } from "@/components/analytics/SegmentedControl";
import { Icon } from "@/components/icons";
import { searchAll, type BranchResult, type SearchBranch } from "@/lib/app-search";
import { loadCities, type City } from "@/lib/cities";
import { num } from "@/lib/format";

import { productsBranch, secondaryBranch, type SecondaryKind } from "./branches";
import { MiniProductCard, SecondaryCard } from "./cards";
import { ProductsTab } from "./ProductsTab";
import { SecondaryTab } from "./SecondaryTab";
import { SEARCH_DEBOUNCE_MS as DEBOUNCE_MS } from "@/lib/search-debounce";

/**
 * Поиск в приложении — /admin/app-search.
 *
 * Экран поиска приложения глазами админа: общая строка запроса и город, под
 * ними вкладки «Все», «Товары», «Компании», «Специалисты», «Проекты». Ходит в
 * ту же ручку, что приложение, — `POST /api/search`: вкладка шлёт свою ветку,
 * «Все» — четыре сразу.
 *
 * На каждое изменение запроса или города уходит один обзорный запрос с
 * четырьмя ветками: он даёт счётчики на вкладках и содержимое «Все» — ровно
 * как первый запрос экрана в приложении. Открытая вкладка листает свою ветку
 * сама.
 *
 * Запрос уходит с задержкой после ввода: у ручек лимит 120 запросов в минуту
 * с адреса, и поиск на каждую букву в него упирается.
 */

const OVERVIEW_PER_PAGE = 8;

type Tab = "all" | "products" | SecondaryKind;

const TAB_TITLES: Record<Tab, string> = {
  all: "Все",
  products: "Товары",
  companies: "Компании",
  specialists: "Специалисты",
  projects: "Проекты",
};

/** Порядок веток обзорного запроса — и порядок секций вкладки «Все». */
const OVERVIEW_ORDER = ["products", "companies", "specialists", "projects"] as const;

type Overview = {
  branches: SearchBranch[];
  results: BranchResult[] | null;
  failure: { status: number | null; detail: string } | null;
  ms: number | null;
};

const CONTROL =
  "h-10 rounded-lg border border-neutral-border bg-white px-3 text-sm text-neutral-text shadow-sm";

export function AppSearchClient() {
  const [qDraft, setQDraft] = useState("");
  const [q, setQ] = useState("");
  const [cities, setCities] = useState<City[]>([]);
  const [cityId, setCityId] = useState("");
  const [tab, setTab] = useState<Tab>("all");
  const [overview, setOverview] = useState<Overview | null>(null);
  const controller = useRef<AbortController | null>(null);

  useEffect(() => {
    void loadCities().then(setCities);
  }, []);

  useEffect(() => {
    const timer = setTimeout(() => setQ(qDraft.trim()), DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [qDraft]);

  useEffect(() => {
    controller.current?.abort();
    const abort = new AbortController();
    controller.current = abort;
    const branches: SearchBranch[] = OVERVIEW_ORDER.map((kind) =>
      kind === "products"
        ? productsBranch(q, cityId, OVERVIEW_PER_PAGE)
        : secondaryBranch(kind, q, { cityId, page: 1, perPage: OVERVIEW_PER_PAGE }),
    );
    const started = performance.now();
    searchAll(branches, abort.signal)
      .then((result) => {
        if (abort.signal.aborted) return;
        const ms = Math.round(performance.now() - started);
        setOverview(
          result.ok
            ? { branches, results: result.results, failure: null, ms }
            : { branches, results: null, failure: { status: result.status, detail: result.detail }, ms },
        );
      })
      // Отменили сами: следующий запрос уже в пути.
      .catch(() => undefined);
    return () => abort.abort();
  }, [q, cityId]);

  const tabOptions = useMemo(
    () =>
      (["all", ...OVERVIEW_ORDER] as Tab[]).map((value) => {
        const index = OVERVIEW_ORDER.indexOf(value as (typeof OVERVIEW_ORDER)[number]);
        const result = index >= 0 ? overview?.results?.[index] : undefined;
        const count = result ? (result.ok ? num(result.found) : "!") : null;
        return { value, label: count === null ? TAB_TITLES[value] : `${TAB_TITLES[value]} · ${count}` };
      }),
    [overview],
  );

  return (
    <AdminPage
      title="Поиск в приложении"
      description="Что приложение покажет на этот запрос: товары, компании, специалисты и проекты."
    >
      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <span className="relative min-w-0 flex-1 basis-72">
            <Icon
              name="search"
              className="pointer-events-none absolute inset-y-0 left-3 my-auto text-[20px] text-gray-400"
            />
            <input
              type="search"
              value={qDraft}
              onChange={(event) => setQDraft(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") setQ(qDraft.trim());
              }}
              placeholder="Что ищет покупатель. Пусто значит всё подряд."
              autoComplete="off"
              maxLength={512}
              className={`${CONTROL} h-11 w-full pl-10 md:h-10`}
            />
          </span>
          {/* На телефоне город — строкой под поиском во всю ширину: рядом с
              поиском он не помещался и уезжал вправо от подписи. */}
          <label className="flex w-full items-center gap-2 text-sm text-neutral-text-secondary md:w-auto">
            Город
            <select
              value={cityId}
              onChange={(event) => setCityId(event.target.value)}
              className={`${CONTROL} h-11 min-w-0 flex-1 md:h-10 md:max-w-56 md:flex-none`}
            >
              <option value="">Все города</option>
              {cities.map((city) => (
                <option key={city.id} value={city.id}>
                  {city.name}
                </option>
              ))}
            </select>
          </label>
        </div>

        <SegmentedControl options={tabOptions} value={tab} onChange={setTab} ariaLabel="Вкладка поиска" stretch />
      </div>

      {tab === "all" ? (
        <AllTab overview={overview} onOpen={setTab} />
      ) : tab === "products" ? (
        <ProductsTab q={q} cityId={cityId} />
      ) : (
        // key: у каждой вкладки своя выдача и свой журнал, а не общий на троих.
        <SecondaryTab key={tab} kind={tab} q={q} cityId={cityId} />
      )}
    </AdminPage>
  );
}

function AllTab({ overview, onOpen }: { overview: Overview | null; onOpen: (tab: Tab) => void }) {
  if (!overview) return <p className="text-sm text-neutral-text-secondary">Ищем…</p>;

  return (
    <>
      {overview.failure ? (
        <div className="flex flex-wrap items-center gap-3 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          <span className="font-bold">{overview.failure.status ?? "Сеть"}</span>
          <span className="min-w-0 break-words">
            {overview.failure.detail}
            {overview.failure.status === 429 ? " Подождите несколько секунд и измените запрос." : ""}
          </span>
        </div>
      ) : null}

      {overview.results
        ? OVERVIEW_ORDER.map((kind, index) => (
            <Section key={kind} kind={kind} result={overview.results?.[index]} onOpen={() => onOpen(kind)} />
          ))
        : null}

      <details className="text-xs text-neutral-text-secondary">
        <summary className="cursor-pointer font-semibold">
          Обзорный запрос{overview.ms !== null ? `, ${overview.ms} мс` : ""}
        </summary>
        <pre className="mt-2 max-h-80 overflow-auto rounded-lg bg-gray-900 p-2.5 text-[11px] text-gray-200">
          {`POST /api/v1/search\n${JSON.stringify({ searches: overview.branches }, null, 2)}`}
        </pre>
      </details>

      <p className="max-w-3xl text-[13px] leading-relaxed text-neutral-text-secondary">
        Один запрос с четырьмя ветками, как первый запрос экрана поиска в приложении. Ветки сервер
        исполняет одновременно; если одна не удалась, остальные приходят как обычно, а на её месте
        лежит код 503. Подсказки и популярные запросы приложение берёт из Typesense, здесь их нет.
      </p>
    </>
  );
}

function Section({
  kind,
  result,
  onOpen,
}: {
  kind: (typeof OVERVIEW_ORDER)[number];
  result: BranchResult | undefined;
  onOpen: () => void;
}) {
  return (
    <section className="flex flex-col gap-2">
      <div className="flex items-baseline gap-3">
        <h2 className="text-lg font-bold text-neutral-text">{TAB_TITLES[kind]}</h2>
        {result?.ok ? (
          <span className="text-sm text-neutral-text-secondary tabular-nums">{num(result.found)}</span>
        ) : null}
        {result?.ok && result.found > result.hits.length ? (
          <button type="button" onClick={onOpen} className="ml-auto text-sm font-semibold text-primary hover:underline">
            Все {num(result.found)}
          </button>
        ) : null}
      </div>
      {!result ? (
        <p className="text-sm text-red-600">Сервер не вернул эту ветку.</p>
      ) : !result.ok ? (
        <p className="text-sm text-red-600">
          Ветка не удалась: {result.code} {result.error}
        </p>
      ) : result.hits.length === 0 ? (
        <p className="text-sm text-neutral-text-secondary">Ничего не нашлось.</p>
      ) : (
        <div className="grid grid-cols-[minmax(0,1fr)] gap-3 sm:grid-cols-[repeat(auto-fill,minmax(280px,1fr))]">
          {result.hits.map((hit, index) =>
            kind === "products" ? (
              <MiniProductCard key={`${String(hit.document.id)}-${index}`} hit={hit} />
            ) : (
              <SecondaryCard key={`${String(hit.document.id)}-${index}`} kind={kind} hit={hit} position={index + 1} />
            ),
          )}
        </div>
      )}
    </section>
  );
}
