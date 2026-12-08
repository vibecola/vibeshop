"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { FilterField, FiltersButton, FiltersSheet } from "@/components/admin/FiltersSheet";
import { SegmentedControl } from "@/components/analytics/SegmentedControl";
import { Pagination } from "@/components/cabinet/Pagination";
import { StickyListBar } from "@/components/cabinet/StickyListBar";
import { usePhone } from "@/components/cabinet/usePhone";
import { Icon } from "@/components/icons";
import { oneOf, pageParam, useUrlQuery } from "@/components/admin/useUrlQuery";

import {
  EMPTY_QUERY,
  formatDocDate,
  pluralCities,
  searchCompanies,
  type CompaniesQuery,
  type CompanyDoc,
  type SortOrder,
  type StatusFilter,
} from "@/lib/admin-companies";
import { SEARCH_DEBOUNCE_MS } from "@/lib/search-debounce";

/**
 * Список компаний — порт клиентской части admin-companies.js.
 *
 * Отличие от оригинала, важное для поведения: у каждого запроса есть номер, и
 * ответ применяется только если он последний. Ванильная версия этого не делала,
 * и при быстром вводе в поиск выдача от более раннего запроса могла прийти
 * позже и перезаписать актуальную. Ровно та же поправка сделана на /products.
 *
 * Скелетон показывается только на первой загрузке: подменять сетку
 * пульсирующими прямоугольниками на каждое переключение фильтра значит мигать
 * экраном там, где данные приедут за сотню миллисекунд.
 *
 * На телефоне дерево другое (`usePhone`): поиск во всю ширину, под ним липкая
 * полоса с «Фильтры · N» (как у товаров), а статус и порядок уезжают в шторку
 * и остаются на экране чипами. Три пилюли статуса на 320px не помещались в
 * карточку и обрезались по правому краю, а поиск уезжал с первой прокруткой.
 * На широком экране остаётся прежняя карточка с поиском и сегментами.
 */


type ViewState = "loading" | "grid" | "empty-initial" | "empty-filter" | "error";

const STATUS_TABS: { value: StatusFilter; label: string }[] = [
  { value: "all", label: "Все" },
  { value: "verified", label: "Верифицированы" },
  { value: "unverified", label: "На верификацию" },
  { value: "no-products", label: "Без товаров" },
];

const SORT_BUTTONS: { value: SortOrder; label: string; icon: string }[] = [
  { value: "newest", label: "Новые", icon: "arrow_downward" },
  { value: "oldest", label: "Старые", icon: "arrow_upward" },
];

/**
 * Отбор в адресе: `q`, `status`, `sort`, `page`. Значение по умолчанию в адрес
 * не пишется, чтобы «без фильтров» и «/admin/companies» были одним адресом.
 */
const CODEC = {
  parse: (params: URLSearchParams): CompaniesQuery => ({
    search: params.get("q") ?? "",
    status: oneOf(params, "status", ["all", "verified", "unverified", "no-products"] as const),
    sort: oneOf(params, "sort", ["newest", "oldest"] as const),
    page: pageParam(params),
  }),
  serialize: (state: CompaniesQuery) => ({
    q: state.search,
    status: state.status === "all" ? null : state.status,
    sort: state.sort === "newest" ? null : state.sort,
    page: state.page > 1 ? state.page : null,
  }),
};

export function CompaniesClient() {
  const [query, setQuery] = useUrlQuery(CODEC);
  const [searchText, setSearchText] = useState(query.search);
  // Что мы сами отправили в адрес: пришедший оттуда другой поиск (кнопка
  // «Назад») переписывает поле, а свой же, вернувшийся после задержки, нет.
  const pushedSearch = useRef(query.search);
  useEffect(() => {
    if (query.search !== pushedSearch.current) {
      pushedSearch.current = query.search;
      setSearchText(query.search);
    }
  }, [query.search]);
  /** Ручной повтор после ошибки: адрес не меняется, а список перечитать надо. */
  const [reloadTick, setReloadTick] = useState(0);
  const [companies, setCompanies] = useState<CompanyDoc[]>([]);
  const [found, setFound] = useState(0);
  const [totalPages, setTotalPages] = useState(1);
  const [view, setView] = useState<ViewState>("loading");
  const [filtersOpen, setFiltersOpen] = useState(false);
  const phone = usePhone();
  const [busy, setBusy] = useState(false);

  const firstLoad = useRef(true);
  const hasAnyCompanies = useRef(false);
  const requestId = useRef(0);
  const searchInput = useRef<HTMLInputElement>(null);

  // Поиск отстаёт от ввода на треть секунды — тот же debounce, что в оригинале.
  useEffect(() => {
    const timer = setTimeout(() => {
      const search = searchText.trim();
      pushedSearch.current = search;
      setQuery((prev) => (prev.search === search ? prev : { ...prev, search, page: 1 }));
    }, SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [searchText, setQuery]);

  useEffect(() => {
    const id = ++requestId.current;
    if (firstLoad.current) setView("loading");
    // Не первая загрузка: сетка остаётся на месте и приглушается, а не
    // мигает скелетоном. Раньше смена вкладки полсекунды не показывала ничего.
    setBusy(true);

    void (async () => {
      try {
        const result = await searchCompanies(query);
        if (id !== requestId.current) return;

        if (result.companies.length > 0) hasAnyCompanies.current = true;
        else if (query.status === "all" && !query.search && query.page === 1) {
          hasAnyCompanies.current = false;
        }

        setCompanies(result.companies);
        setFound(result.found);
        setTotalPages(result.totalPages);

        if (result.companies.length === 0) {
          setView(
            !hasAnyCompanies.current && query.status === "all" && !query.search
              ? "empty-initial"
              : "empty-filter",
          );
        } else {
          setView("grid");
        }
      } catch {
        if (id === requestId.current) setView("error");
      } finally {
        if (id === requestId.current) {
          firstLoad.current = false;
          setBusy(false);
        }
      }
    })();
  }, [query, reloadTick]);

  function scrollToTop() {
    // Прокручивается <main>, а не окно: сайдбар зафиксирован, страница целиком
    // не двигается.
    const main = document.querySelector("main");
    (main ?? window).scrollTo({ top: 0, behavior: "smooth" });
  }

  function goToPage(page: number) {
    if (page < 1 || page > totalPages) return;
    setQuery((prev) => ({ ...prev, page }));
    scrollToTop();
  }

  function resetFilters() {
    setSearchText("");
    pushedSearch.current = "";
    setQuery(EMPTY_QUERY);
  }

  function retry() {
    setReloadTick((n) => n + 1);
  }

  // Что отобрано сверх значений по умолчанию: число на кнопке «Фильтры» и чипы
  // под ней считаются из одного списка, чтобы не разойтись.
  const chips: { key: string; label: string; remove: () => void }[] = [];
  if (query.status !== "all") {
    chips.push({
      key: "status",
      label: STATUS_TABS.find((tab) => tab.value === query.status)?.label ?? query.status,
      remove: () => setQuery((prev) => ({ ...prev, status: "all", page: 1 })),
    });
  }
  if (query.sort !== "newest") {
    chips.push({
      key: "sort",
      label: "Сначала старые",
      remove: () => setQuery((prev) => ({ ...prev, sort: "newest", page: 1 })),
    });
  }

  const search = (
    <div className="relative w-full sm:max-w-xs">
      <div className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3">
        <span className="material-symbols-outlined text-xl text-gray-400">search</span>
      </div>
      <input
        ref={searchInput}
        type="text"
        value={searchText}
        onChange={(event) => setSearchText(event.target.value)}
        placeholder="Поиск по названию..."
        aria-label="Поиск по названию"
        className="block h-11 w-full rounded-lg border-none bg-[#f0f2f4] pl-10 pr-3 text-sm text-gray-900 transition-all placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary md:h-auto md:py-2.5"
      />
    </div>
  );

  const body = (
    <>
      {view === "loading" ? (
        <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4">
          {Array.from({ length: 6 }, (_, index) => (
            <div
              key={index}
              className="animate-pulse overflow-hidden rounded-xl border border-gray-100 bg-white shadow-sm"
            >
              <div className="p-5">
                <div className="flex items-start gap-4">
                  <div className="size-14 shrink-0 rounded-xl bg-gray-200" />
                  <div className="flex-1 space-y-2">
                    <div className="h-4 w-3/4 rounded bg-gray-200" />
                    <div className="h-3 w-1/2 rounded bg-gray-200" />
                  </div>
                </div>
                <div className="mt-4 space-y-2">
                  <div className="h-3 w-full rounded bg-gray-200" />
                  <div className="h-3 w-2/3 rounded bg-gray-200" />
                </div>
                <div className="mt-4 flex items-center justify-between border-t border-gray-100 pt-3">
                  <div className="h-6 w-24 rounded-full bg-gray-200" />
                  <div className="h-8 w-20 rounded bg-gray-200" />
                </div>
              </div>
            </div>
          ))}
        </div>
      ) : null}

      {view === "empty-initial" ? (
        <div className="flex flex-col items-center justify-center gap-5 rounded-xl border border-gray-100 bg-white py-20 text-center shadow-sm">
          <div className="flex size-24 items-center justify-center rounded-2xl bg-[#f0f2f4]">
            <span className="material-symbols-outlined text-[52px] text-gray-300">
              storefront
            </span>
          </div>
          <div className="flex flex-col gap-2">
            <p className="text-xl font-bold text-neutral-text">Компаний пока нет</p>
            <p className="max-w-sm text-sm text-neutral-text-secondary">
              Компании появятся здесь после регистрации.
            </p>
          </div>
        </div>
      ) : null}

      {view === "empty-filter" ? (
        <div className="flex flex-col items-center justify-center gap-4 rounded-xl border border-gray-100 bg-white py-16 text-center shadow-sm">
          <span className="material-symbols-outlined text-[52px] text-gray-300">
            search_off
          </span>
          <div className="flex flex-col gap-1">
            <p className="font-semibold text-neutral-text">Ничего не найдено</p>
            <p className="text-sm text-neutral-text-secondary">
              Попробуйте изменить запрос или сбросить фильтры.
            </p>
          </div>
          <button
            type="button"
            onClick={resetFilters}
            className="text-sm font-semibold text-primary transition-colors hover:text-primary-dark"
          >
            Сбросить фильтры
          </button>
        </div>
      ) : null}

      {view === "error" ? (
        <div className="flex flex-col items-center justify-center gap-4 rounded-xl border border-gray-100 bg-white py-16 text-center shadow-sm">
          <span className="material-symbols-outlined text-5xl text-red-400">
            error_outline
          </span>
          <div className="flex flex-col gap-1">
            <p className="font-semibold text-neutral-text">Не удалось загрузить компании</p>
            <p className="text-sm text-neutral-text-secondary">
              Проверьте соединение и попробуйте снова.
            </p>
          </div>
          <button
            type="button"
            onClick={retry}
            className="flex items-center gap-2 text-sm font-semibold text-primary transition-colors hover:text-primary-dark"
          >
            <span className="material-symbols-outlined text-lg">refresh</span>
            Повторить
          </button>
        </div>
      ) : null}

      {view === "grid" ? (
        <>
          <div aria-busy={busy} className={`grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4 transition-opacity duration-fast ${busy ? "opacity-60" : ""}`}>
            {companies.map((company) => (
              <CompanyCard key={company.id} company={company} />
            ))}
          </div>

          {/* Общая разметка страниц: на телефоне «Назад · 3 из 241 · Далее»,
              своя копия с семью номерами по 40px уезжала за край экрана. */}
          <Pagination
            page={query.page}
            totalPages={totalPages}
            onChange={goToPage}
            className="pb-6"
          />
        </>
      ) : null}
    </>
  );

  if (phone) {
    return (
      // Обёртка шире колонки на её поля: липкая полоса должна лечь от края до
      // края, а `sticky` не выходит за пределы родителя, поэтому в обёртке
      // лежит и всё, что под полосой.
      <div className="-mx-4 flex flex-col">
        <div className="px-4">{search}</div>

        <StickyListBar
          onSearch={() => {
            scrollToTop();
            searchInput.current?.focus();
          }}
        >
          <FiltersButton count={chips.length} onClick={() => setFiltersOpen(true)} />
          {view === "grid" ? (
            <span className="ml-auto text-[13px] text-neutral-text-secondary">
              Найдено: <span className="font-semibold text-neutral-text">{found}</span>
            </span>
          ) : null}
        </StickyListBar>

        {chips.length > 0 ? (
          <div className="flex flex-wrap items-center gap-1.5 px-4 pt-2">
            {chips.map((chip) => (
              <button
                key={chip.key}
                type="button"
                onClick={chip.remove}
                className="inline-flex h-9 items-center gap-1.5 rounded-full bg-primary/[0.08] pl-3 pr-2 text-[13px] font-bold text-primary ring-1 ring-inset ring-primary/25 transition-colors hover:bg-primary/[0.16]"
              >
                <span>{chip.label}</span>
                <Icon name="close" className="text-base opacity-60" />
              </button>
            ))}
            <button
              type="button"
              onClick={resetFilters}
              className="ml-auto h-9 whitespace-nowrap px-1 text-[13px] font-bold text-neutral-text-secondary transition-colors hover:text-primary"
            >
              Сбросить
            </button>
          </div>
        ) : null}

        <div className="flex flex-col gap-4 px-4 pt-4">{body}</div>

        <FiltersSheet
          open={filtersOpen}
          onClose={() => setFiltersOpen(false)}
          count={chips.length}
          onReset={() => setQuery((prev) => ({ ...prev, status: "all", sort: "newest", page: 1 }))}
        >
          <FilterField label="Статус">
            <SegmentedControl
              options={STATUS_TABS}
              value={query.status}
              onChange={(status) => setQuery((prev) => ({ ...prev, status, page: 1 }))}
              ariaLabel="Статус"
              stretch
            />
          </FilterField>
          <FilterField label="Порядок">
            <SegmentedControl
              options={SORT_BUTTONS}
              value={query.sort}
              onChange={(sort) => setQuery((prev) => ({ ...prev, sort, page: 1 }))}
              ariaLabel="Порядок"
              stretch
            />
          </FilterField>
        </FiltersSheet>
      </div>
    );
  }

  return (
    <>
      <div className="rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
        <div className="flex flex-col items-stretch justify-between gap-3 sm:flex-row sm:items-center">
          {search}

          <div className="flex flex-wrap items-center gap-2 self-start sm:self-auto">
            <div className="flex items-center gap-1 rounded-lg bg-[#f0f2f4] p-1">
              {STATUS_TABS.map((tab) => (
                <button
                  key={tab.value}
                  type="button"
                  aria-pressed={query.status === tab.value}
                  onClick={() =>
                    setQuery((prev) => ({ ...prev, status: tab.value, page: 1 }))
                  }
                  className={`whitespace-nowrap rounded-md px-4 py-2 text-sm transition-all ${
                    query.status === tab.value
                      ? "bg-white font-semibold text-primary shadow-sm"
                      : "font-medium text-gray-600 hover:text-gray-900"
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            <div className="flex items-center gap-1 rounded-lg bg-[#f0f2f4] p-1">
              {SORT_BUTTONS.map((button) => (
                <button
                  key={button.value}
                  type="button"
                  aria-pressed={query.sort === button.value}
                  onClick={() =>
                    setQuery((prev) => ({ ...prev, sort: button.value, page: 1 }))
                  }
                  className={`flex items-center gap-1 whitespace-nowrap rounded-md px-3 py-2 text-sm transition-all ${
                    query.sort === button.value
                      ? "bg-white font-semibold text-primary shadow-sm"
                      : "font-medium text-gray-600 hover:text-gray-900"
                  }`}
                >
                  <span className="material-symbols-outlined text-base">{button.icon}</span>
                  {button.label}
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>

      {view === "grid" ? (
        <div className="text-sm text-neutral-text-secondary">
          Найдено: <span className="font-semibold text-neutral-text">{found}</span> компаний
        </div>
      ) : null}

      {body}
    </>
  );
}

function CompanyCard({ company }: { company: CompanyDoc }) {
  const name = company.name || "Без названия";
  const description = company.description ?? "";
  const truncated = description.length > 120 ? `${description.slice(0, 120)}...` : description;
  const cityCount = company.city_ids?.length ?? 0;
  const geography = company.is_nationwide
    ? "Вся Россия"
    : cityCount > 0
      ? pluralCities(cityCount)
      : "";
  const created = formatDocDate(company.created_at);

  return (
    // next/link: обе страницы этого раздела принадлежат Next, и переход между
    // ними не должен перезагружать сайдбар целиком.
    //
    // prefetch={false} — потому что карточек на экране десятки, а страница за
    // ссылкой не бесплатная: это RSC-рендер профиля компании с запросами в
    // api-server. Префетч по вьюпорту прогревал бы их все разом — и по логу
    // nginx это выглядит как обход сайта: 60 GET по разным путям за секунды,
    // все без расширения. CrowdSec (crowdsecurity/http-crawl-non_statics,
    // capacity 40, leakspeed 0.5s) банил за это администратора на 4 часа.
    // Со стороны CrowdSec случай закрыт вайтлистом
    // (services/crowdsec/parsers/s02-enrich/next-internals.yaml), но сами
    // лишние рендеры от этого не исчезают, поэтому префетч выключен здесь.
    <Link
      href={`/admin/companies/${company.id}`}
      prefetch={false}
      className="group flex flex-col overflow-hidden rounded-xl border border-gray-100 bg-white shadow-sm transition-all duration-base hover:shadow-md md:hover:-translate-y-1"
    >
      <div className="flex flex-1 flex-col p-5">
        <div className="flex items-start gap-4">
          {company.logo_thumbnail ? (
            <div className="size-14 shrink-0 overflow-hidden rounded-xl border border-gray-100 bg-white p-1">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={company.logo_thumbnail}
                alt=""
                className="size-full object-contain"
              />
            </div>
          ) : (
            <div className="flex size-14 shrink-0 items-center justify-center rounded-xl border border-gray-100 bg-[#f0f2f4]">
              <span className="material-symbols-outlined text-[28px] text-gray-400">
                storefront
              </span>
            </div>
          )}
          <div className="min-w-0 flex-1">
            <h3
              title={name}
              className="line-clamp-2 text-base font-semibold leading-snug text-neutral-text transition-colors group-hover:text-primary"
            >
              {name}
            </h3>
            {geography ? (
              <p className="mt-0.5 line-clamp-1 text-xs text-neutral-text-secondary">
                <span className="material-symbols-outlined align-middle text-[14px]">
                  location_on
                </span>{" "}
                {geography}
              </p>
            ) : null}
          </div>
        </div>

        {truncated ? (
          <p className="mt-3 line-clamp-2 text-sm leading-relaxed text-neutral-text-secondary">
            {truncated}
          </p>
        ) : (
          <p className="mt-3 text-sm italic text-gray-400">Описание не заполнено</p>
        )}

        <div className="mt-auto flex items-center justify-between border-t border-gray-100 pt-4">
          <VerificationBadge verified={company.is_verified} />
          <div className="flex items-center gap-3 text-xs text-neutral-text-secondary">
            {company.is_public === false ? (
              <span
                title="Профиль скрыт из поиска"
                className="flex items-center gap-1 text-gray-400"
              >
                <span className="material-symbols-outlined text-[14px]">visibility_off</span>
                Скрыт
              </span>
            ) : null}
            {created ? <span>{created}</span> : null}
          </div>
        </div>
      </div>
    </Link>
  );
}

export function VerificationBadge({ verified }: { verified: boolean }) {
  return verified ? (
    <span className="inline-flex items-center gap-1 rounded-full bg-green-100 px-2.5 py-1 text-xs font-semibold text-green-700">
      <span className="material-symbols-outlined text-[13px]">verified</span>
      Верифицирована
    </span>
  ) : (
    <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2.5 py-1 text-xs font-semibold text-amber-700">
      <span className="material-symbols-outlined text-[13px]">schedule</span>
      На проверке
    </span>
  );
}
