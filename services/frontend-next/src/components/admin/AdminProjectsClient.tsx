"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { AdminCrumbs } from "@/components/admin/AdminCrumbs";
import { AdminPage } from "@/components/admin/AdminPage";
import { Pagination } from "@/components/cabinet/Pagination";
import { ProjectCard } from "@/components/expert-projects/ProjectCard";
import { Icon } from "@/components/icons";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import {
  deleteAdminProject,
  EMPTY_QUERY,
  hasActiveFilters,
  searchAdminProjects,
  typeLabel,
  updateAdminProject,
  type AdminProjectDoc,
  type AdminProjectsQuery,
  type AuthorFilter,
  type KindFilter,
} from "@/lib/admin-interiors";
import type { AdminProjectScope } from "@/lib/admin-project-scope";
import { loadProfile } from "@/lib/expert-profile";
import { plural } from "@/lib/format";
import { PROJECT_TYPES } from "@/lib/portfolio-project";

/**
 * Список проектов в админке — порт клиентской части admin-interiors.js.
 *
 * Экран один на два раздела, и это не новость переезда: в Jinja он тоже был
 * один, только разводился флагом `is_admin_authored` прямо в шаблоне. Здесь
 * различия приезжают областью (`AdminProjectScope`) — фильтр выдачи, адреса,
 * подписи и крошки.
 *
 * Плитка общая с кабинетом специалиста (`components/expert-projects`): работа
 * выглядит одинаково у того, кто её сделал, и у того, кто её проверяет. Оттуда
 * же правило «плашка только у черновика»: полсотни одинаковых «Опубликован»
 * подряд не сообщают ничего.
 *
 * Что изменилось против оригинала.
 *
 * **У каждого запроса номер, и применяется только последний.** Ванильная
 * версия этого не делала: при быстром вводе в поиск ответ на ранний запрос мог
 * прийти позже и перезаписать актуальный.
 *
 * **Скелетон только на первой загрузке.** Дальше сетка остаётся на месте:
 * подменять её пульсирующими прямоугольниками на каждый щелчок по вкладке
 * значит мигать экраном там, где данные приедут за сотню миллисекунд.
 *
 * **Свежие наверху.** Оригинал не просил сортировку вовсе, и порядок задавал
 * Typesense: только что созданный интерьер мог оказаться на третьей странице.
 *
 * **Фильтр типов знает все три.** В `<select>` оригинала стояли два: ландшафтный
 * проект завели позже, и отобрать такие работы было нечем.
 *
 * **Кнопка публикации не рисует себя сама.** Оригинал после успеха переписывал
 * класс, значок и текст кнопки руками, отдельно от той разметки, которая их
 * задавала. Здесь меняется документ в состоянии, а разметка одна.
 *
 * Выдача после правки заново не спрашивается: индекс Typesense догоняет базу
 * не мгновенно, и повторный запрос показал бы прежнее состояние как
 * сегодняшнее.
 */

const SEARCH_DEBOUNCE_MS = 300;

type ViewState = "loading" | "grid" | "empty-initial" | "empty-filter" | "error";

const STATUS_TABS: { value: AdminProjectsQuery["status"]; label: string }[] = [
  { value: "all", label: "Все" },
  { value: "published", label: "Опубликованные" },
  { value: "draft", label: "Черновики" },
];

const AUTHOR_TABS: { value: AuthorFilter; label: string }[] = [
  { value: "all", label: "Все" },
  { value: "editorial", label: "Редакция" },
  { value: "specialists", label: "Специалисты" },
];

const KIND_TABS: { value: KindFilter; label: string }[] = [
  { value: "all", label: "Все" },
  { value: "portfolio", label: "Портфолио" },
  { value: "interior", label: "Интерьеры" },
];

export function AdminProjectsClient({ scope }: { scope: AdminProjectScope }) {
  const showToast = useToast();
  const confirm = useConfirm();

  const [query, setQuery] = useState<AdminProjectsQuery>(EMPTY_QUERY);
  const [searchText, setSearchText] = useState("");
  const [projects, setProjects] = useState<AdminProjectDoc[]>([]);
  const [found, setFound] = useState(0);
  const [totalPages, setTotalPages] = useState(1);
  const [view, setView] = useState<ViewState>("loading");
  const [busyId, setBusyId] = useState<string | null>(null);
  const [specialistName, setSpecialistName] = useState<string | null>(null);
  /**
   * Счётчик «спросить заново тем же запросом»: кнопка «Повторить» и опустевшая
   * после удаления страница. Отдельное состояние, а не подмена объекта запроса:
   * запрос не менялся, и делать вид, что менялся, значит однажды не понять, что
   * перезагрузку просили руками.
   */
  const [reload, setReload] = useState(0);

  const firstLoad = useRef(true);
  const hasAnyProjects = useRef(false);
  const requestId = useRef(0);

  // Имя специалиста нужно только крошкам, поэтому список его не ждёт: пока
  // имя едет, в цепочке стоит номер. Пустое место на его месте прыгало бы
  // шириной, когда имя приедет.
  const specialistId = scope.specialistId;
  useEffect(() => {
    if (specialistId === null) return;
    let alive = true;
    void loadProfile(specialistId).then((profile) => {
      if (alive) setSpecialistName(profile?.full_name ?? null);
    });
    return () => {
      alive = false;
    };
  }, [specialistId]);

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
        const result = await searchAdminProjects(query, scope);
        if (id !== requestId.current) return;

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
    // `reload` в зависимостях — это кнопка «Повторить» и опустевшая после
    // удаления страница: запрос тот же, а спросить надо заново.
  }, [query, scope, reload]);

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

  async function togglePublished(project: AdminProjectDoc) {
    const next = project.is_published !== true;
    setBusyId(String(project.id));
    try {
      await updateAdminProject(Number(project.id), { is_published: next });
      setProjects((prev) =>
        prev.map((item) =>
          item.id === project.id ? { ...item, is_published: next } : item,
        ),
      );
      showToast(next ? "Проект опубликован" : "Проект снят с публикации", "success");
    } catch (error) {
      // Отказ здесь осмысленный: опубликовать интерьер редакции без товара
      // сервер не даст, и он говорит об этом словами.
      showToast(
        error instanceof Error ? error.message : "Не удалось изменить публикацию",
        "error",
      );
    } finally {
      setBusyId(null);
    }
  }

  async function removeProject(project: AdminProjectDoc) {
    const ok = await confirm({
      title: scope.editor.deleteTitle,
      message: project.name
        ? `«${project.name}». ${scope.editor.deleteMessage}`
        : scope.editor.deleteMessage,
      confirmLabel: "Удалить",
      danger: true,
      icon: "delete",
    });
    if (!ok) return;

    setBusyId(String(project.id));
    try {
      await deleteAdminProject(Number(project.id));
      const rest = projects.filter((item) => item.id !== project.id);
      setProjects(rest);
      setFound((prev) => Math.max(0, prev - 1));
      showToast("Проект удалён", "success");
      // Опустевшая страница в середине списка — не пустой список: за ней есть
      // следующие, и показать их можно только новым запросом.
      if (rest.length === 0) setReload((value) => value + 1);
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Не удалось удалить", "error");
    } finally {
      setBusyId(null);
    }
  }

  const crumbs =
    scope.specialistId === null ? null : (
      <AdminCrumbs
        links={[
          ...scope.crumbs,
          {
            href: `/admin/specialists/${scope.specialistId}/edit`,
            label: specialistName ?? `Специалист #${scope.specialistId}`,
          },
        ]}
        current="Проекты"
      />
    );

  const addButtons = (
    <div className="flex flex-wrap items-center gap-2">
      {scope.secondaryNewButton ? (
        <a
          href={scope.secondaryNewButton.href}
          className="flex h-10 items-center justify-center gap-2 whitespace-nowrap rounded-lg border border-primary/30 bg-primary/5 px-4 text-sm font-bold text-primary transition-colors hover:bg-primary/10"
        >
          <span className="material-symbols-outlined text-xl">chair</span>
          {scope.secondaryNewButton.label}
        </a>
      ) : null}
      <a
        href={scope.newHref}
        className="flex h-10 items-center justify-center gap-2 whitespace-nowrap rounded-lg bg-primary px-5 text-sm font-bold text-white shadow-sm transition-colors hover:bg-blue-600"
      >
        <span className="material-symbols-outlined text-xl">add</span>
        {scope.list.newButton}
      </a>
    </div>
  );

  return (
    <AdminPage
      title={scope.list.title}
      description={scope.pageLead}
      breadcrumbs={crumbs}
      actions={addButtons}
    >
      <section className="rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
        <div className="flex flex-col gap-3">
          <label className="relative block w-full sm:max-w-xs">
            <span className="sr-only">{scope.list.searchLabel}</span>
            <span className="material-symbols-outlined pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-xl text-gray-400">
              search
            </span>
            <input
              type="text"
              value={searchText}
              onChange={(event) => setSearchText(event.target.value)}
              placeholder={scope.list.searchPlaceholder}
              className="block w-full rounded-lg border-none bg-[#f0f2f4] py-2.5 pl-10 pr-3 text-sm text-gray-900 transition-all placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary"
            />
          </label>

          {/* На телефоне вкладки и тип во всю ширину: вкладки делят строку по
              длине подписей, как на соседних экранах админки. */}
          <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center">
            <div className="flex gap-1 rounded-lg bg-[#f0f2f4] p-1 sm:items-center">
              {STATUS_TABS.map((tab) => {
                const active = query.status === tab.value;
                return (
                  <button
                    key={tab.value}
                    type="button"
                    aria-pressed={active}
                    onClick={() =>
                      setQuery((prev) => ({ ...prev, status: tab.value, page: 1 }))
                    }
                    className={`min-h-10 flex-auto rounded-md px-1.5 py-1.5 text-[13px] leading-tight transition-colors sm:flex-none sm:whitespace-nowrap sm:px-4 sm:py-2 sm:text-sm ${
                      active
                        ? "bg-white font-semibold text-primary shadow-sm"
                        : "font-medium text-gray-600 hover:text-gray-900"
                    }`}
                  >
                    {tab.label}
                  </button>
                );
              })}
            </div>

            {scope.showAuthor ? (
              <div className="flex gap-1 rounded-lg bg-[#f0f2f4] p-1 sm:items-center">
                {AUTHOR_TABS.map((tab) => {
                  const active = query.author === tab.value;
                  return (
                    <button
                      key={tab.value}
                      type="button"
                      aria-pressed={active}
                      onClick={() =>
                        setQuery((prev) => ({ ...prev, author: tab.value, page: 1 }))
                      }
                      className={`min-h-10 flex-auto rounded-md px-1.5 py-1.5 text-[13px] leading-tight transition-colors sm:flex-none sm:whitespace-nowrap sm:px-3.5 sm:py-2 sm:text-sm ${
                        active
                          ? "bg-white font-semibold text-primary shadow-sm"
                          : "font-medium text-gray-600 hover:text-gray-900"
                      }`}
                    >
                      {tab.label}
                    </button>
                  );
                })}
              </div>
            ) : null}

            {scope.showKind ? (
              <div className="flex gap-1 rounded-lg bg-[#f0f2f4] p-1 sm:items-center">
                {KIND_TABS.map((tab) => {
                  const active = query.kind === tab.value;
                  return (
                    <button
                      key={tab.value}
                      type="button"
                      aria-pressed={active}
                      onClick={() =>
                        setQuery((prev) => ({ ...prev, kind: tab.value, page: 1 }))
                      }
                      className={`min-h-10 flex-auto rounded-md px-1.5 py-1.5 text-[13px] leading-tight transition-colors sm:flex-none sm:whitespace-nowrap sm:px-3.5 sm:py-2 sm:text-sm ${
                        active
                          ? "bg-white font-semibold text-primary shadow-sm"
                          : "font-medium text-gray-600 hover:text-gray-900"
                      }`}
                    >
                      {tab.label}
                    </button>
                  );
                })}
              </div>
            ) : null}

            <select
              value={query.type}
              onChange={(event) =>
                setQuery((prev) => ({ ...prev, type: event.target.value, page: 1 }))
              }
              aria-label="Тип проекта"
              className="h-11 w-full rounded-lg border-none sm:h-auto sm:w-auto bg-[#f0f2f4] px-3 py-2.5 text-sm text-gray-900 transition-all focus:bg-white focus:ring-2 focus:ring-primary"
            >
              <option value="">Все типы</option>
              {PROJECT_TYPES.map((type) => (
                <option key={type.value} value={type.value}>
                  {type.label}
                </option>
              ))}
            </select>

            {view === "grid" ? (
              <p className="text-sm text-neutral-text-secondary sm:ml-auto">
                {plural(
                  found,
                  scope.list.words.one,
                  scope.list.words.few,
                  scope.list.words.many,
                )}
              </p>
            ) : null}
          </div>
        </div>
      </section>

      {view === "loading" ? (
        <div className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-3 xl:grid-cols-4">
          {Array.from({ length: 8 }).map((_, index) => (
            <div
              key={index}
              className="animate-pulse overflow-hidden rounded-xl border border-gray-100 bg-white shadow-sm"
            >
              <div className="aspect-[4/3] bg-gray-200" />
              <div className="space-y-2 p-2.5 md:p-4">
                <div className="h-4 w-3/4 rounded bg-gray-200" />
                <div className="h-3 w-full rounded bg-gray-100" />
              </div>
            </div>
          ))}
        </div>
      ) : null}

      {view === "grid" ? (
        // Две колонки на телефоне, как у тех же плиток в кабинете специалиста:
        // плитка на это и рассчитана, а в одну колонку на экран влезало
        // полтора интерьера.
        <div className="grid grid-cols-2 gap-x-3 gap-y-4 sm:gap-4 lg:grid-cols-3 xl:grid-cols-4">
          {projects.map((project) => (
            <article key={project.id} className="flex min-w-0 flex-col gap-2">
              <ProjectCard project={project} scope={scope} />

              {/* Действия стоят под плиткой, а не в ней: вся плитка — ссылка в
                  редактор, а кнопка внутри ссылки это кнопка, по которой нельзя
                  нажать, не открыв заодно страницу. */}
              <div className="flex flex-col gap-1.5 sm:flex-row sm:flex-wrap sm:items-center">
                {scope.showAuthor ? (
                  project.created_by_admin ? (
                    <span className="inline-flex items-center gap-1 truncate text-xs text-neutral-text-secondary">
                      <span className="material-symbols-outlined text-sm">edit</span>
                      Редакция
                    </span>
                  ) : project.specialist_id ? (
                    <Link
                      href={`/admin/specialists/${project.specialist_id}/edit`}
                      prefetch={false}
                      className="inline-flex min-w-0 items-center gap-1 truncate text-xs text-neutral-text-secondary transition-colors hover:text-primary"
                    >
                      <span className="material-symbols-outlined shrink-0 text-sm">person</span>
                      <span className="truncate">
                        {project.specialist_name || `Специалист #${project.specialist_id}`}
                      </span>
                    </Link>
                  ) : null
                ) : null}

                {scope.showKind || project.type ? (
                  <div className="flex min-w-0 flex-wrap gap-1.5">
                {scope.showKind ? (
                  <span className="inline-flex items-center rounded-full bg-gray-100 px-2 py-0.5 text-xs font-medium text-gray-600">
                    {project.is_idea ? "Интерьер" : "Портфолио"}
                  </span>
                ) : null}
                {project.type ? (
                  <span className="inline-flex items-center rounded-full bg-blue-50 px-2 py-0.5 text-xs font-medium text-blue-600">
                    {typeLabel(project.type)}
                  </span>
                ) : null}
                  </div>
                ) : null}

                <div className="flex items-center gap-1.5 sm:ml-auto">
                <button
                  type="button"
                  onClick={() => togglePublished(project)}
                  disabled={busyId === String(project.id)}
                  className={`flex h-9 min-w-0 flex-1 items-center justify-center gap-1.5 rounded-lg border px-2 text-xs font-medium transition-colors disabled:opacity-40 sm:h-8 sm:flex-none sm:px-3 ${
                    project.is_published
                      ? "border-amber-200 bg-amber-50 text-amber-700 hover:bg-amber-100"
                      : "border-green-200 bg-green-50 text-green-700 hover:bg-green-100"
                  }`}
                >
                  <span className="material-symbols-outlined text-sm">
                    {project.is_published ? "unpublished" : "public"}
                  </span>
                  {project.is_published ? "Снять" : "Опубликовать"}
                </button>

                <button
                  type="button"
                  onClick={() => removeProject(project)}
                  disabled={busyId === String(project.id)}
                  aria-label={
                    project.name
                      ? `Удалить «${project.name}»`
                      : `Удалить ${scope.list.words.one}`
                  }
                  className="flex size-9 shrink-0 items-center justify-center rounded-lg text-gray-400 transition-colors hover:bg-red-50 hover:text-red-600 disabled:opacity-40 sm:size-8"
                >
                  <span className="material-symbols-outlined text-base">delete</span>
                </button>
                </div>
              </div>
            </article>
          ))}
        </div>
      ) : null}

      {view === "empty-initial" ? (
        <div className="flex flex-col items-center justify-center gap-5 rounded-xl border border-gray-100 bg-white py-20 text-center shadow-sm">
          {/* Значок пустого экрана инлайновый, а не лигатурой: он приезжает
              областью, и раздел с именем вне сабсета шрифта напечатал бы это
              имя словом. */}
          <div className="flex size-24 items-center justify-center rounded-2xl bg-[#f0f2f4]">
            <Icon name={scope.list.icon} className="text-5xl text-gray-300" />
          </div>
          <div className="flex flex-col gap-2">
            <p className="text-xl font-bold text-neutral-text">
              {scope.list.emptyTitle}
            </p>
            <p className="max-w-sm text-sm text-neutral-text-secondary">
              {scope.list.emptyLead}
            </p>
          </div>
          {addButtons}
        </div>
      ) : null}

      {view === "empty-filter" ? (
        <div className="flex flex-col items-center justify-center gap-4 rounded-xl border border-gray-100 bg-white py-16 text-center shadow-sm">
          <span className="material-symbols-outlined text-5xl text-gray-300">
            search_off
          </span>
          <div className="flex flex-col gap-1">
            <p className="font-semibold text-neutral-text">
              {scope.list.notFoundTitle}
            </p>
            <p className="text-sm text-neutral-text-secondary">
              Попробуйте изменить поиск или фильтры.
            </p>
          </div>
          <button
            type="button"
            onClick={resetFilters}
            className="text-sm font-semibold text-primary transition-colors hover:text-blue-700"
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
            <p className="font-semibold text-neutral-text">{scope.list.errorTitle}</p>
            <p className="text-sm text-neutral-text-secondary">
              Проверьте соединение и попробуйте снова.
            </p>
          </div>
          <button
            type="button"
            onClick={() => setReload((value) => value + 1)}
            className="flex items-center gap-1.5 text-sm font-semibold text-primary transition-colors hover:text-blue-700"
          >
            <span className="material-symbols-outlined text-lg">refresh</span>
            Повторить
          </button>
        </div>
      ) : null}

      {view === "grid" ? (
        <Pagination
          page={query.page}
          totalPages={totalPages}
          onChange={goToPage}
          className="pb-4"
        />
      ) : null}
    </AdminPage>
  );
}
