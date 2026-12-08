"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { FilterField, FiltersButton, FiltersSheet } from "@/components/admin/FiltersSheet";
import { FilterSelect } from "@/components/admin/FilterSelect";
import { SegmentedControl } from "@/components/analytics/SegmentedControl";
import { Pagination } from "@/components/cabinet/Pagination";
import { StickyListBar } from "@/components/cabinet/StickyListBar";
import { usePhone } from "@/components/cabinet/usePhone";
import { Icon } from "@/components/icons";
import { oneOf, pageParam, useUrlQuery } from "@/components/admin/useUrlQuery";

import {
  EMPTY_QUERY,
  hasFilters,
  roleMeta,
  searchSpecialists,
  type SpecialistDoc,
  type SpecialistsQuery,
  type SpecialistRole,
  type SpecialistStatus,
} from "@/lib/admin-specialists";
import { loadCities, type City } from "@/lib/cities";
import { plural } from "@/lib/format";
import { SEARCH_DEBOUNCE_MS } from "@/lib/search-debounce";

/**
 * Список специалистов — порт клиентской части admin-specialists.js.
 *
 * Отличия от оригинала, важные для поведения:
 *
 *  • у каждого запроса есть номер, и применяется только последний ответ. В
 *    ванильной версии быстрый ввод в поиск мог оставить на экране выдачу от
 *    более раннего запроса. Та же поправка сделана на списке компаний;
 *  • скелетон показывается только на первой загрузке: подменять сетку
 *    пульсирующими прямоугольниками на каждое переключение фильтра значит
 *    мигать экраном там, где данные приедут за сотню миллисекунд;
 *  • карточка ведёт сразу на профиль (`/admin/specialists/{id}/edit`), а не на
 *    отдельную страницу просмотра: карточка просмотра показывала ровно те же
 *    поля, только без права их менять, и была вторым описанием одной формы.
 *
 * На телефоне дерево другое (`usePhone`), то же, что у компаний: поиск во всю
 * ширину, липкая полоса с «Фильтры · N», роль и город в шторке и чипами на
 * экране, номера страниц общие. Два `<select>` подряд раздувались по самой
 * длинной опции и вылезали за 320px, а семь номеров страниц уезжали за край.
 */


type ViewState = "loading" | "grid" | "empty-initial" | "empty-filter" | "error";

const ROLE_OPTIONS: { value: "" | SpecialistRole; label: string }[] = [
  { value: "", label: "Все роли" },
  { value: "expert", label: "Эксперты" },
  { value: "master", label: "Мастера" },
];

const STATUS_TABS: { value: SpecialistStatus; label: string }[] = [
  { value: "all", label: "Все" },
  { value: "to-verify", label: "На верификацию" },
  { value: "no-projects", label: "Без проектов" },
];

/**
 * Отбор в адресе: `q`, `role`, `city`, `status`, `page`. Умолчания в адрес не
 * пишутся.
 */
const CODEC = {
  parse: (params: URLSearchParams): SpecialistsQuery => ({
    search: params.get("q") ?? "",
    role: oneOf(params, "role", ["", "expert", "master"] as const),
    cityId: params.get("city") ?? "",
    status: oneOf(params, "status", ["all", "to-verify", "no-projects"] as const),
    page: pageParam(params),
  }),
  serialize: (state: SpecialistsQuery) => ({
    q: state.search,
    role: state.role,
    city: state.cityId,
    status: state.status === "all" ? null : state.status,
    page: state.page > 1 ? state.page : null,
  }),
};

export function SpecialistsClient() {
  const [query, setQuery] = useUrlQuery(CODEC);
  const [searchText, setSearchText] = useState(query.search);
  const pushedSearch = useRef(query.search);
  useEffect(() => {
    if (query.search !== pushedSearch.current) {
      pushedSearch.current = query.search;
      setSearchText(query.search);
    }
  }, [query.search]);
  const [reloadTick, setReloadTick] = useState(0);
  const [specialists, setSpecialists] = useState<SpecialistDoc[]>([]);
  const [found, setFound] = useState(0);
  const [totalPages, setTotalPages] = useState(1);
  const [view, setView] = useState<ViewState>("loading");
  const [busy, setBusy] = useState(false);
  const [cities, setCities] = useState<City[]>([]);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const phone = usePhone();
  const searchInput = useRef<HTMLInputElement>(null);

  const firstLoad = useRef(true);
  const hasAnySpecialists = useRef(false);
  const requestId = useRef(0);

  // Справочник городов приезжает отдельно и не задерживает список: пока он
  // едет, в фильтре стоит один пункт «Все города», и это работающий фильтр.
  useEffect(() => {
    void loadCities().then(setCities);
  }, []);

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
        const result = await searchSpecialists(query);
        if (id !== requestId.current) return;

        if (result.specialists.length > 0) hasAnySpecialists.current = true;
        else if (!hasFilters(query) && query.page === 1) {
          hasAnySpecialists.current = false;
        }

        setSpecialists(result.specialists);
        setFound(result.found);
        setTotalPages(result.totalPages);

        if (result.specialists.length === 0) {
          setView(
            !hasAnySpecialists.current && !hasFilters(query)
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

  // Что отобрано сверх значений по умолчанию: число на кнопке «Фильтры» и чипы
  // под ней считаются из одного списка, чтобы не разойтись.
  const chips: { key: string; label: string; remove: () => void }[] = [];
  if (query.role) {
    chips.push({
      key: "role",
      label: ROLE_OPTIONS.find((option) => option.value === query.role)?.label ?? query.role,
      remove: () => setQuery((prev) => ({ ...prev, role: "", page: 1 })),
    });
  }
  if (query.cityId) {
    chips.push({
      key: "city",
      label: cities.find((city) => String(city.id) === query.cityId)?.name ?? "Город",
      remove: () => setQuery((prev) => ({ ...prev, cityId: "", page: 1 })),
    });
  }
  if (query.status !== "all") {
    chips.push({
      key: "status",
      label: STATUS_TABS.find((tab) => tab.value === query.status)?.label ?? query.status,
      remove: () => setQuery((prev) => ({ ...prev, status: "all", page: 1 })),
    });
  }

  const setStatus = (status: SpecialistStatus) =>
    setQuery((prev) => ({ ...prev, status, page: 1 }));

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
        placeholder="Поиск по имени или специализации..."
        aria-label="Поиск по имени или специализации"
        className="block h-11 w-full rounded-lg border-none bg-[#f0f2f4] pl-10 pr-3 md:h-auto md:py-2.5 text-sm text-gray-900 transition-all placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary"
      />
    </div>
  );

  const cityOptions = cities.map((city) => ({ value: String(city.id), label: city.name }));

  const roleSelect = (
    <FilterSelect
      label="Роль"
      value={query.role}
      options={ROLE_OPTIONS.filter((option) => option.value)}
      anyLabel="любая"
      onChange={(role) =>
        setQuery((prev) => ({ ...prev, role: role as "" | SpecialistRole, page: 1 }))
      }
    />
  );

  const citySelect = (
    <FilterSelect
      label="Город"
      value={query.cityId}
      options={cityOptions}
      anyLabel="любой"
      searchable
      onChange={(cityId) => setQuery((prev) => ({ ...prev, cityId, page: 1 }))}
    />
  );

  const body = (
    <>

    {view === "loading" ? (
      <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3">
        {Array.from({ length: 6 }, (_, index) => (
          <div
            key={index}
            className="animate-pulse overflow-hidden rounded-xl border border-gray-100 bg-white p-5 shadow-sm"
          >
            <div className="flex items-start gap-4">
              <div className="size-14 shrink-0 rounded-full bg-gray-200" />
              <div className="flex-1 space-y-2 pt-1">
                <div className="h-4 w-3/4 rounded bg-gray-200" />
                <div className="h-3 w-1/2 rounded bg-gray-200" />
              </div>
            </div>
            <div className="mt-4 flex gap-2">
              <div className="h-6 w-20 rounded-full bg-gray-200" />
              <div className="h-6 w-24 rounded-full bg-gray-200" />
            </div>
            <div className="mt-3 flex items-center justify-between">
              <div className="h-3 w-20 rounded bg-gray-200" />
              <div className="h-6 w-20 rounded-full bg-gray-200" />
            </div>
          </div>
        ))}
      </div>
    ) : null}

    {view === "empty-initial" ? (
      <div className="flex flex-col items-center justify-center gap-5 rounded-xl border border-gray-100 bg-white py-20 text-center shadow-sm">
        <div className="flex size-24 items-center justify-center rounded-2xl bg-[#f0f2f4]">
          <span className="material-symbols-outlined text-[52px] text-gray-300">group</span>
        </div>
        <div className="flex flex-col gap-2">
          <p className="text-xl font-bold text-neutral-text">Специалистов пока нет</p>
          <p className="max-w-sm text-sm text-neutral-text-secondary">
            Они появятся здесь после регистрации.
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
          <p className="font-semibold text-neutral-text">Не удалось загрузить список</p>
          <p className="text-sm text-neutral-text-secondary">
            Проверьте соединение и попробуйте снова.
          </p>
        </div>
        <button
          type="button"
          onClick={() => setQuery((prev) => ({ ...prev }))}
          className="flex items-center gap-2 text-sm font-semibold text-primary transition-colors hover:text-primary-dark"
        >
          <span className="material-symbols-outlined text-lg">refresh</span>
          Повторить
        </button>
      </div>
    ) : null}
    {view === "grid" ? (
      <>
        <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {specialists.map((specialist) => (
            <SpecialistCard key={specialist.id} specialist={specialist} />
          ))}
        </div>
          <Pagination page={query.page} totalPages={totalPages} onChange={goToPage} className="pb-6" />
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
                className="inline-flex h-9 max-w-full items-center gap-1.5 rounded-full bg-primary/[0.08] pl-3 pr-2 text-[13px] font-bold text-primary ring-1 ring-inset ring-primary/25 transition-colors hover:bg-primary/[0.16]"
              >
                <span className="truncate">{chip.label}</span>
                <Icon name="close" className="shrink-0 text-base opacity-60" />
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
          onReset={() =>
            setQuery((prev) => ({ ...prev, role: "", cityId: "", status: "all", page: 1 }))
          }
        >
          <FilterField label="Статус">
            <SegmentedControl
              options={STATUS_TABS}
              value={query.status}
              onChange={setStatus}
              ariaLabel="Статус"
              stretch
            />
          </FilterField>
          <FilterField label="Роль">
            <SegmentedControl
              options={ROLE_OPTIONS}
              value={query.role}
              onChange={(role) => setQuery((prev) => ({ ...prev, role, page: 1 }))}
              ariaLabel="Роль"
              stretch
            />
          </FilterField>
          {/* Подпись у отбора своя, внутри кнопки: в FilterField она вышла бы дважды. */}
          {citySelect}
        </FiltersSheet>
      </div>
    );
  }

  return (
    <>
      <div className="rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
        <div className="flex flex-col items-stretch justify-between gap-3 lg:flex-row lg:items-center">
          {search}

          <div className="flex flex-wrap items-center gap-2 self-start lg:self-auto">
            <div className="flex items-center gap-1 rounded-lg bg-[#f0f2f4] p-1">
              {STATUS_TABS.map((tab) => (
                <button
                  key={tab.value}
                  type="button"
                  aria-pressed={query.status === tab.value}
                  onClick={() => setStatus(tab.value)}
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

            {roleSelect}
            {citySelect}
          </div>
        </div>
      </div>

      {view === "grid" ? (
        <div className="text-sm text-neutral-text-secondary">
          Найдено:{" "}
          <span className="font-semibold text-neutral-text">
            {plural(found, "специалист", "специалиста", "специалистов")}
          </span>
        </div>
      ) : null}

      {body}
    </>
  );
}

function SpecialistCard({ specialist }: { specialist: SpecialistDoc }) {
  const name = specialist.full_name || "Без имени";
  const specs = specialist.specializations ?? [];
  const role = roleMeta(specialist.role);

  return (
    // prefetch={false} по той же причине, что и на списке компаний: карточек на
    // экране дюжина, за каждой RSC-рендер профиля с походами в api-server, и
    // прогрев их всех по вьюпорту выглядит в логе nginx обходом сайта.
    <Link
      href={`/admin/specialists/${specialist.id}/edit`}
      prefetch={false}
      className="group flex flex-col overflow-hidden rounded-xl border border-gray-100 bg-white shadow-sm transition-all duration-base hover:shadow-md md:hover:-translate-y-1"
    >
      <div className="flex flex-1 flex-col gap-4 p-5">
        <div className="flex items-start gap-3.5">
          {specialist.avatar_thumbnail ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={specialist.avatar_thumbnail}
              alt=""
              className="size-14 shrink-0 rounded-full border-2 border-gray-100 object-cover transition-colors group-hover:border-primary/30"
            />
          ) : (
            <div className="flex size-14 shrink-0 items-center justify-center rounded-full border-2 border-gray-100 bg-[#f0f2f4] transition-colors group-hover:border-primary/30">
              <span className="material-symbols-outlined text-[28px] text-gray-400">
                person
              </span>
            </div>
          )}

          <div className="min-w-0 flex-1 pt-0.5">
            <p
              title={name}
              className="truncate text-sm font-bold text-neutral-text transition-colors group-hover:text-primary"
            >
              {name}
            </p>
            {specialist.company_name ? (
              <p className="mt-0.5 truncate text-xs text-neutral-text-secondary">
                {specialist.company_name}
              </p>
            ) : null}
            {role ? (
              <span
                className={`mt-1.5 inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-semibold ${role.chip}`}
              >
                <span className="material-symbols-outlined text-[13px]">{role.icon}</span>
                {role.label}
              </span>
            ) : null}
          </div>
        </div>

        {specs.length > 0 ? (
          <div className="flex flex-wrap gap-1.5">
            {specs.slice(0, 3).map((spec) => (
              <span
                key={spec}
                className="max-w-[140px] truncate rounded-md bg-gray-100 px-2 py-0.5 text-xs text-gray-600"
              >
                {spec}
              </span>
            ))}
            {specs.length > 3 ? (
              <span className="rounded-md bg-gray-100 px-2 py-0.5 text-xs text-gray-500">
                +{specs.length - 3}
              </span>
            ) : null}
          </div>
        ) : null}

        <div className="mt-auto flex items-center justify-between gap-2 border-t border-gray-50 pt-3">
          {/* Опыт печатается только когда он есть. В документе поиска это целое
              число без права быть пустым: индексатор приводит незаполненное
              значение к нулю, и «0 лет опыта» на карточке означало бы факт,
              которого в данных нет. */}
          {specialist.experience_years > 0 ? (
            <span className="text-xs text-gray-500">
              {plural(specialist.experience_years, "год", "года", "лет")} опыта
            </span>
          ) : (
            <span />
          )}
          <VisibilityDot isPublic={specialist.is_public} />
        </div>
      </div>
    </Link>
  );
}

/**
 * Видно ли специалиста в поиске.
 *
 * В оригинале подпись была «Активен» / «Не активен», но поле отвечает не на
 * этот вопрос: `is_public` в документе — это активность И публикация И отметка
 * проверки сразу (`specialist_is_public` в api-server). Слово «активен» здесь
 * называло бы одним из трёх условий все три.
 */
function VisibilityDot({ isPublic }: { isPublic: boolean }) {
  return isPublic ? (
    <span className="inline-flex items-center gap-1.5 text-xs font-medium text-green-600">
      <span className="size-2 rounded-full bg-green-500" />
      Виден в поиске
    </span>
  ) : (
    <span className="inline-flex items-center gap-1.5 text-xs font-medium text-gray-400">
      <span className="size-2 rounded-full bg-gray-300" />
      Скрыт из поиска
    </span>
  );
}
