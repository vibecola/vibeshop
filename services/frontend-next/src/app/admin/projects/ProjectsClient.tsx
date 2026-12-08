"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import {
  EMPTY_QUERY,
  editHref,
  hasActiveFilters,
  PROJECT_TYPES,
  searchAdminProjects,
  typeLabel,
  type AdminProjectDoc,
  type AdminProjectsQuery,
  type SortOrder,
  type StatusFilter,
} from "@/lib/admin-projects";
import { Pagination } from "@/components/cabinet/Pagination";
import { SEARCH_DEBOUNCE_MS } from "@/lib/search-debounce";

/**
 * Все проекты площадки — порт клиентской части admin-all-projects.js.
 *
 * Экран отвечает на вопрос «что вообще есть в проектах» и ведёт к правке, а не
 * правит сам: ни одной кнопки, меняющей данные, здесь нет, как не было и в
 * оригинале. Кабинетный список работ (`components/expert-projects/`) отвечает
 * на другой вопрос и другому человеку: там свои работы, свой ключ поиска и
 * редактор в одном нажатии.
 *
 * Что изменилось против оригинала.
 *
 * **У каждого запроса номер, и применяется только последний.** Ванильная
 * версия этого не делала: при быстром вводе в поиск ответ на ранний запрос мог
 * прийти позже и перезаписать актуальный.
 *
 * **Скелетон только на первой загрузке.** Дальше сетка остаётся на месте:
 * подменять её пульсирующими прямоугольниками на каждый щелчок по фильтру
 * значит мигать экраном там, где данные приедут за сотню миллисекунд.
 *
 * **Пагинация без `onclick` в разметке.** Оригинал вешал переход через
 * глобальную `window.__allProjectsGoToPage`, потому что кнопки собирались
 * строкой HTML.
 */


type ViewState = "loading" | "grid" | "empty-initial" | "empty-filter" | "error";

const STATUS_TABS: { value: StatusFilter; label: string }[] = [
  { value: "all", label: "Все" },
  { value: "published", label: "Опубликованные" },
  { value: "draft", label: "Черновики" },
];

const SORT_BUTTONS: { value: SortOrder; label: string; icon: string }[] = [
  { value: "newest", label: "Новые", icon: "arrow_downward" },
  { value: "oldest", label: "Старые", icon: "arrow_upward" },
];

export function ProjectsClient() {
  const [query, setQuery] = useState<AdminProjectsQuery>(EMPTY_QUERY);
  const [searchText, setSearchText] = useState("");
  const [projects, setProjects] = useState<AdminProjectDoc[]>([]);
  const [found, setFound] = useState(0);
  const [totalPages, setTotalPages] = useState(1);
  const [view, setView] = useState<ViewState>("loading");

  const firstLoad = useRef(true);
  const hasAnyProjects = useRef(false);
  const requestId = useRef(0);

  useEffect(() => {
    const timer = setTimeout(() => {
      setQuery((prev) =>
        prev.search === searchText.trim()
          ? prev
          : { ...prev, search: searchText.trim(), page: 1 },
      );
    }, SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [searchText]);

  useEffect(() => {
    const id = ++requestId.current;
    if (firstLoad.current) setView("loading");

    void (async () => {
      try {
        const result = await searchAdminProjects(query);
        if (id !== requestId.current) return;

        // «Есть ли проекты вообще» пересчитывается только при пустых фильтрах:
        // иначе пустая выдача по слову в поиске превращала бы экран в
        // «проектов пока нет» при полной базе.
        if (result.projects.length > 0) hasAnyProjects.current = true;
        else if (!hasActiveFilters(query) && query.page === 1) {
          hasAnyProjects.current = false;
        }

        setProjects(result.projects);
        setFound(result.found);
        setTotalPages(result.totalPages);
        setView(
          result.projects.length > 0
            ? "grid"
            : !hasAnyProjects.current && !hasActiveFilters(query)
              ? "empty-initial"
              : "empty-filter",
        );
      } catch {
        if (id === requestId.current) setView("error");
      } finally {
        if (id === requestId.current) firstLoad.current = false;
      }
    })();
  }, [query]);

  function goToPage(page: number) {
    if (page < 1 || page > totalPages) return;
    setQuery((prev) => ({ ...prev, page }));
    // Прокручивается <main>, а не окно: сайдбар зафиксирован, страница целиком
    // не двигается.
    const main = document.querySelector("main");
    (main ?? window).scrollTo({ top: 0, behavior: "smooth" });
  }

  function resetFilters() {
    setSearchText("");
    setQuery(EMPTY_QUERY);
  }

  return (
    <>
      <div className="rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
        <div className="flex flex-col gap-3">
          <div className="relative w-full sm:max-w-xs">
            <div className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3">
              <span className="material-symbols-outlined text-xl text-gray-400">search</span>
            </div>
            <input
              type="text"
              value={searchText}
              onChange={(event) => setSearchText(event.target.value)}
              placeholder="Поиск по названию..."
              aria-label="Поиск по названию"
              className="block w-full rounded-lg border-none bg-[#f0f2f4] py-2.5 pl-10 pr-3 text-sm text-gray-900 transition-all placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary"
            />
          </div>

          {/* На телефоне ряды во всю ширину и делятся по длине подписей: в одну
              строку сортировка уезжала за край экрана, а поровну не влезало
              «Опубликованные». */}
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex w-full gap-1 overflow-x-auto rounded-lg bg-[#f0f2f4] p-1 sm:w-auto sm:items-center">
              {STATUS_TABS.map((tab) => (
                <button
                  key={tab.value}
                  type="button"
                  aria-pressed={query.status === tab.value}
                  onClick={() =>
                    setQuery((prev) => ({ ...prev, status: tab.value, page: 1 }))
                  }
                  className={`min-h-10 flex-auto shrink-0 whitespace-nowrap rounded-md px-1.5 py-1.5 text-[13px] leading-tight transition-all sm:flex-none sm:whitespace-nowrap sm:px-4 sm:py-2 sm:text-sm ${
                    query.status === tab.value
                      ? "bg-white font-semibold text-primary shadow-sm"
                      : "font-medium text-gray-600 hover:text-gray-900"
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            <select
              value={query.type}
              onChange={(event) =>
                setQuery((prev) => ({ ...prev, type: event.target.value, page: 1 }))
              }
              aria-label="Тип проекта"
              className="h-12 min-w-0 flex-1 basis-32 rounded-lg border-none sm:flex-none sm:basis-auto bg-[#f0f2f4] px-3 py-2.5 text-sm text-gray-900 transition-all focus:bg-white focus:ring-2 focus:ring-primary"
            >
              <option value="">Все типы</option>
              {PROJECT_TYPES.map((type) => (
                <option key={type.value} value={type.value}>
                  {type.label}
                </option>
              ))}
            </select>

            <div className="flex flex-auto gap-1 rounded-lg bg-[#f0f2f4] p-1 sm:flex-none sm:items-center">
              {SORT_BUTTONS.map((button) => (
                <button
                  key={button.value}
                  type="button"
                  aria-pressed={query.sort === button.value}
                  onClick={() =>
                    setQuery((prev) => ({ ...prev, sort: button.value, page: 1 }))
                  }
                  className={`flex min-h-10 flex-auto items-center justify-center gap-1 whitespace-nowrap rounded-md px-1.5 py-1.5 text-[13px] transition-all sm:flex-none sm:px-3 sm:py-2 sm:text-sm ${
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

            {/* Сбрасывать нечего, пока фильтры стоят как по умолчанию: кнопка
                без действия только занимала строку на телефоне. */}
            {hasActiveFilters(query) || searchText ? (
              <button
                type="button"
                onClick={resetFilters}
                className="flex h-10 w-full items-center justify-center gap-1.5 whitespace-nowrap rounded-lg border border-gray-200 bg-white px-3 text-sm font-medium text-gray-600 transition-colors hover:bg-gray-50 sm:w-auto"
              >
                <span className="material-symbols-outlined text-base">filter_alt_off</span>
                Сбросить
              </button>
            ) : null}
          </div>
        </div>
      </div>

      {view === "grid" ? (
        <div className="text-sm text-neutral-text-secondary">
          Найдено: <span className="font-semibold text-neutral-text">{found}</span>
        </div>
      ) : null}

      {view === "loading" ? (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 sm:gap-6 lg:grid-cols-3">
          {Array.from({ length: 6 }, (_, index) => (
            <div
              key={index}
              className="flex overflow-hidden rounded-xl border border-gray-100 bg-white shadow-sm sm:flex-col"
            >
              <div className="w-28 shrink-0 animate-pulse bg-gray-200 sm:aspect-[4/3] sm:w-full" />
              <div className="flex-1 space-y-3 p-3 sm:p-4">
                <div className="h-4 w-3/4 animate-pulse rounded bg-gray-200" />
                <div className="h-3 w-full animate-pulse rounded bg-gray-200" />
                <div className="h-3 w-24 animate-pulse rounded bg-gray-200" />
              </div>
            </div>
          ))}
        </div>
      ) : null}

      {view === "empty-initial" ? (
        <div className="flex flex-col items-center justify-center gap-5 rounded-xl border border-gray-100 bg-white py-20 text-center shadow-sm">
          <div className="flex size-24 items-center justify-center rounded-2xl bg-[#f0f2f4]">
            <span className="material-symbols-outlined text-[52px] text-gray-300">
              home_work
            </span>
          </div>
          <div className="flex flex-col gap-2">
            <p className="text-xl font-bold text-neutral-text">Проектов пока нет</p>
            <p className="max-w-sm text-sm text-neutral-text-secondary">
              Проекты появятся здесь после того, как специалисты их добавят.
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
              Попробуйте изменить параметры поиска.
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
            <p className="font-semibold text-neutral-text">Не удалось загрузить проекты</p>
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
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 sm:gap-6 lg:grid-cols-3">
            {projects.map((project) => (
              <ProjectCard key={project.id} project={project} />
            ))}
          </div>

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
}

/**
 * Карточка проекта: обложка, название, автор и путь к правке.
 *
 * Черновик помечен плашкой, опубликованный ничем: опубликован это ожидаемое
 * состояние, и полсотни одинаковых плашек подряд не сообщают ничего. То же
 * правило, что у плитки работы в кабинете.
 *
 * Числа товаров здесь нет, хотя поле `product_count` в документе есть. Оно
 * относится к сборным интерьерам, а этот экран показывает как раз НЕ их
 * (`is_idea:false`); в кабинете это число тоже не рисуется, и два экрана не
 * могут по-разному отвечать на один вопрос.
 *
 * На телефоне карточка — строка со снимком слева, как товар на соседнем
 * экране: плитка во всю ширину показывала полтора проекта на экран.
 */
function ProjectCard({ project }: { project: AdminProjectDoc }) {
  const name = project.name || "Без названия";
  const draft = project.is_published !== true;
  const href = editHref(project);
  const type = typeLabel(project.type);

  return (
    <div className="group flex overflow-hidden rounded-xl border border-gray-100 bg-white shadow-sm transition-all duration-base sm:flex-col sm:hover:-translate-y-1 sm:hover:shadow-md">
      <div className="relative w-28 shrink-0 overflow-hidden bg-[#f0f2f4] sm:aspect-[4/3] sm:w-full">
        {project.thumbnail_url ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={project.thumbnail_url}
            alt=""
            loading="lazy"
            className="size-full object-cover transition-transform duration-slow group-hover:scale-105"
          />
        ) : (
          <div className="flex size-full items-center justify-center">
            <span className="material-symbols-outlined text-[48px] text-gray-300">
              home_work
            </span>
          </div>
        )}
        {draft ? (
          <span className="absolute left-1.5 top-1.5 rounded-md bg-gray-500 px-1.5 py-0.5 text-[11px] font-semibold text-white shadow-sm sm:left-auto sm:right-2 sm:top-2 sm:px-2.5 sm:py-1 sm:text-xs">
            Черновик
          </span>
        ) : null}
      </div>

      <div className="flex min-w-0 flex-1 flex-col gap-1.5 p-3 sm:gap-2 sm:p-4">
        <h3
          title={name}
          className="line-clamp-2 break-words text-sm sm:line-clamp-1 font-semibold leading-snug text-neutral-text"
        >
          {name}
        </h3>
        {project.description ? (
          <p className="hidden text-xs leading-relaxed text-neutral-text-secondary sm:line-clamp-2">
            {project.description}
          </p>
        ) : null}

        {type ? (
          <span className="inline-flex w-fit items-center rounded-full bg-blue-50 px-2 py-0.5 text-xs font-medium text-blue-600">
            {type}
          </span>
        ) : null}

        {project.created_by_admin ? (
          <span className="flex items-center gap-1.5 truncate text-xs text-neutral-text-secondary">
            <span className="material-symbols-outlined text-sm">edit</span>
            Проект редакции
          </span>
        ) : project.specialist_id ? (
          // next/link: карточка специалиста уже принадлежит Next, и переход
          // между двумя его страницами не должен перезагружать сайдбар.
          // prefetch={false} — карточек на экране восемнадцать, и прогрев их
          // всех выглядит в логе nginx как обход сайта.
          <Link
            href={`/admin/specialists/${project.specialist_id}/edit`}
            prefetch={false}
            className="flex items-center gap-1.5 truncate text-xs text-neutral-text-secondary transition-colors hover:text-primary"
          >
            <span className="material-symbols-outlined text-sm">person</span>
            <span className="truncate">
              {project.specialist_name || `Специалист №${project.specialist_id}`}
            </span>
          </Link>
        ) : null}

        <div className="mt-auto flex items-center justify-between gap-2 border-t border-gray-100 pt-2 sm:pt-3">
          {href ? (
            <Link prefetch={false}
              href={href}
              className="inline-flex h-9 items-center gap-1.5 text-sm font-semibold text-primary transition-colors hover:text-primary-dark"
            >
              <span className="material-symbols-outlined text-base">edit</span>
              {/* На телефоне карточка горизонтальная, и рядом с длинной
                  подписью значок «все проекты» выдавливало за её край. */}
              <span className="sm:hidden">Изменить</span>
              <span className="hidden sm:inline">Редактировать</span>
            </Link>
          ) : (
            // Ни специалиста, ни метки редакции: править такой проект негде, и
            // ссылка вела бы в никуда. Строка объясняет, почему её нет.
            <span className="text-xs text-neutral-text-secondary">
              Автор не найден, правка недоступна
            </span>
          )}

          {project.specialist_id ? (
            <Link prefetch={false}
              href={`/admin/specialists/${project.specialist_id}/projects`}
              title="Все проекты специалиста"
              aria-label="Все проекты специалиста"
              className="-mr-2 inline-flex size-9 shrink-0 items-center justify-center rounded-lg text-neutral-text-secondary transition-colors hover:bg-gray-50 hover:text-primary"
            >
              <span className="material-symbols-outlined text-base">folder_open</span>
            </Link>
          ) : null}
        </div>
      </div>
    </div>
  );
}
