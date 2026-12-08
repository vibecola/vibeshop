"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { oneOf, pageParam, useUrlQuery } from "@/components/admin/useUrlQuery";
import { PageColumn } from "@/components/cabinet/PageColumn";
import { Pagination } from "@/components/cabinet/Pagination";
import { tablistKeyDown } from "@/components/cabinet/tablist";
import { Icon } from "@/components/icons";
import { plural, pluralWord } from "@/lib/format";
import {
  loadProjects,
  PROJECTS_PAGE_SIZE,
  type ProjectListItem,
  type ProjectListResponse,
  type ProjectStatus,
} from "@/lib/procurement";
import { deadlineLabel } from "@/lib/procurement-logic";
import { SEARCH_DEBOUNCE_MS } from "@/lib/search-debounce";

import {
  BTN_LINK,
  BTN_PRIMARY,
  EmptyCard,
  ErrorCard,
  ProcPill,
  RowsSkeleton,
  SearchField,
} from "./ui";
import { useProcurementSignals } from "./useProcurementSignals";

/**
 * Список проектов дизайнера. Данные закрытые, поэтому Postgres с постраничным
 * выводом, а не Typesense; отбор в адресе, «Назад» из проекта возвращает туда же.
 */

const STATUSES = ["active", "archived"] as const;

const TAB_LABEL: Record<ProjectStatus, string> = {
  active: "Открытые",
  archived: "Архив",
};

type Query = { status: ProjectStatus; q: string; page: number };

const CODEC = {
  parse: (params: URLSearchParams): Query => ({
    status: oneOf(params, "tab", STATUSES),
    q: params.get("q") ?? "",
    page: pageParam(params),
  }),
  serialize: (query: Query) => ({
    tab: query.status === "active" ? null : query.status,
    q: query.q,
    page: query.page > 1 ? query.page : null,
  }),
};

/** Первая страница открытых, прочитанная сервером: экран открывается сразу с ней. */
export type ProjectsFirstPage = ProjectListResponse & { hasArchive: boolean };

export function ProjectsClient({
  initial,
}: {
  initial: ProjectsFirstPage | null;
}) {
  const [query, setQuery] = useUrlQuery(CODEC);
  const [text, setText] = useState(query.q);
  const [items, setItems] = useState<ProjectListItem[] | null>(
    initial?.items ?? null,
  );
  const [total, setTotal] = useState(initial?.total ?? 0);
  const [error, setError] = useState<string | null>(null);
  const [dim, setDim] = useState(false);
  const [hasArchive, setHasArchive] = useState(initial?.hasArchive ?? false);
  const requestId = useRef(0);
  // Пришедшую с сервера страницу второй раз не спрашиваем, пока отбор тот же. Сверка по
  // отбору, а не флаг «первый раз»: строгий режим React запускает эффект дважды.
  const served = useRef<string | null>(initial ? "active||1" : null);

  /** `quiet` — перечитывание по сигналу сокета: список не гаснет. */
  const load = useCallback(async (quiet = false) => {
    const id = ++requestId.current;
    if (!quiet) setDim(true);
    try {
      const page = await loadProjects(query);
      if (id !== requestId.current) return;
      // Страница за концом выдачи: номер пришёл адресом, или проектов стало меньше.
      if (page.items.length === 0 && query.page > 1 && page.total > 0) {
        const last = Math.ceil(page.total / PROJECTS_PAGE_SIZE);
        setQuery((prev) => ({ ...prev, page: last }));
        return;
      }
      // Пустой список открытых ещё не первый вход: все проекты могли закрыть, и без
      // вкладок до них было бы не добраться.
      if (page.total === 0 && query.status === "active" && !query.q) {
        const archived = await loadProjects({
          ...query,
          status: "archived",
          page: 1,
        });
        if (id !== requestId.current) return;
        setHasArchive(archived.total > 0);
      }
      setItems(page.items);
      setTotal(page.total);
      setError(null);
    } catch (failure) {
      if (id === requestId.current) setError((failure as Error).message);
    } finally {
      if (id === requestId.current) setDim(false);
    }
  }, [query, setQuery]);

  useEffect(() => {
    if (served.current === `${query.status}|${query.q}|${query.page}`) return;
    served.current = null;
    void load();
  }, [load, query]);

  useEffect(() => {
    const timer = setTimeout(() => {
      setQuery((prev) =>
        prev.q === text.trim() ? prev : { ...prev, q: text.trim(), page: 1 },
      );
    }, SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [text, setQuery]);

  useProcurementSignals(() => void load(true));

  const pristine = query.status === "active" && !query.q && query.page === 1;
  const firstEntry = pristine && items?.length === 0 && !hasArchive;
  const totalPages = useMemo(
    () => Math.ceil(total / PROJECTS_PAGE_SIZE),
    [total],
  );

  return (
    <PageColumn width="wide">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-[30px] font-extrabold leading-[1.08] tracking-[-0.025em] text-[#14171F] sm:text-[40px]">
            Комплектация
          </h1>
          {!firstEntry && (
            <p className="mt-1.5 text-sm text-[#4B5563]">
              Ваши проекты и предложения компаний по ним
            </p>
          )}
        </div>
        {!firstEntry && (
          <Link
            prefetch={false}
            href="/expert/procurement/new"
            className="inline-flex h-12 shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-[14px] bg-[#0B63E5] px-[18px] text-[15px] font-bold text-white shadow-[0_8px_20px_rgba(11,99,229,0.25)] transition-[scale,background-color] duration-fast ease-out hover:bg-[#0851BE] active:scale-[0.97]"
          >
            <Icon name="add" className="text-lg" />
            Новый проект
          </Link>
        )}
      </header>

      {firstEntry ? null : (
        <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
          <div
            role="tablist"
            aria-label="Проекты"
            onKeyDown={tablistKeyDown}
            className="flex gap-1 rounded-[14px] bg-[#EAEDF1] p-1 md:self-start"
          >
            {STATUSES.map((status) => {
              const on = query.status === status;
              return (
                <button
                  key={status}
                  type="button"
                  role="tab"
                  aria-selected={on}
                  onClick={() =>
                    setQuery((prev) => ({ ...prev, status, page: 1 }))
                  }
                  className={`flex h-11 flex-1 items-center justify-center gap-2 rounded-[10px] px-4 text-sm font-bold transition-colors duration-fast ease-out md:h-9 md:flex-none ${
                    on
                      ? "bg-white text-[#14171F] shadow-[0_1px_2px_rgba(16,24,40,0.06)]"
                      : "text-[#374151] hover:text-[#14171F]"
                  }`}
                >
                  {TAB_LABEL[status]}
                  {on && items ? (
                    <span className="inline-flex h-5 min-w-5 items-center justify-center rounded-full bg-[#EAF2FE] px-1.5 text-xs font-bold tabular-nums text-[#0B63E5]">
                      {total}
                    </span>
                  ) : null}
                </button>
              );
            })}
          </div>
          <SearchField
            value={text}
            onChange={setText}
            label="Поиск по проектам"
            placeholder="Поиск по проектам или товарам…"
            className="md:w-80"
          />
        </div>
      )}

      {error ? (
        <ErrorCard text={error} onRetry={() => void load()} />
      ) : null}
      {!error && !items ? <RowsSkeleton /> : null}

      {firstEntry ? (
        <section className="rounded-[24px] border border-[#D3E3FA] bg-[radial-gradient(120%_140%_at_0%_0%,#EAF2FE_0%,#FFFFFF_65%)] px-5 py-8 shadow-[0_1px_2px_rgba(16,24,40,0.04)] sm:px-10 sm:py-12">
          <span className="flex size-12 items-center justify-center rounded-2xl bg-[#EAF2FE] text-[#0B63E5]">
            <Icon name="chair" className="text-2xl" />
          </span>
          <h2 className="mt-4 max-w-lg text-2xl font-extrabold leading-tight tracking-tight text-[#14171F] sm:text-3xl">
            Напишите, что нужно подобрать
          </h2>
          <p className="mt-2 max-w-md text-sm leading-relaxed text-[#4B5563] sm:text-base">
            Мы разберём описание на заявки. Компании предложат товары с ценами и условиями.
          </p>
          <Link prefetch={false} href="/expert/procurement/new" className={`${BTN_PRIMARY} mt-5`}>
            <Icon name="add" className="text-lg" />
            Новый проект
          </Link>
        </section>
      ) : null}

      {items && items.length === 0 && !firstEntry && !error ? (
        query.q ? (
          <EmptyCard title="Ничего не нашлось">
            <button
              type="button"
              onClick={() => setText("")}
              className={BTN_LINK}
            >
              Сбросить поиск
            </button>
          </EmptyCard>
        ) : (
          <EmptyCard
            title={
              query.status === "archived"
                ? "Закрытых проектов нет"
                : "Открытых проектов нет"
            }
          />
        )
      ) : null}

      {items && items.length > 0 ? (
        <>
          <div
            aria-busy={dim}
            className={`grid gap-4 lg:grid-cols-2 transition-opacity duration-fast ease-out ${
              dim ? "opacity-60" : ""
            }`}
          >
            {items.map((project) => (
              <ProjectRow key={project.id} project={project} />
            ))}
          </div>
          <Pagination
            page={query.page}
            totalPages={totalPages}
            onChange={(page) => setQuery((prev) => ({ ...prev, page }))}
            className="pt-2"
          />
        </>
      ) : null}
    </PageColumn>
  );
}

function ProjectRow({ project }: { project: ProjectListItem }) {
  const open = project.status === "active";
  const total = project.requests_count;
  const covered = project.requests_with_offers_count ?? 0;
  const pct = total > 0 ? Math.min(100, Math.round((covered / total) * 100)) : 0;
  const unreadMessages = project.unread_messages_count ?? 0;
  const fresh = project.new_offers_count > 0 || unreadMessages > 0;
  // Строки заявок с настоящим состоянием каждой. Старый ответ сервера без сводки — просто тексты.
  const rows =
    project.request_summaries ??
    project.request_previews.map((text) => ({ text, offers_count: 0, selected: false }));

  // Полоса — следующий шаг, как в макете: что сделать с проектом прямо сейчас.
  let bannerTone = "bg-[#F1F3F6] text-[#374151]";
  let dotTone = "bg-[#8A94A3]";
  let bannerText = project.companies_count
    ? `Ждём предложений · заявки получили ${plural(project.companies_count, "компания", "компании", "компаний")}`
    : "Ждём предложений";
  if (project.new_offers_count > 0) {
    bannerTone = "bg-[#0B63E5] text-white";
    dotTone = "bg-white";
    bannerText = `${plural(project.new_offers_count, "новое предложение", "новых предложения", "новых предложений")}: посмотрите`;
  } else if (!open || (total > 0 && project.selected_count >= total)) {
    bannerTone = "bg-[#E1F5E6] text-[#14602F]";
    dotTone = "bg-[#22A04B]";
    bannerText =
      project.selected_count > 0 ? `Подбор завершён · выбрано ${project.selected_count}` : "Подбор завершён";
  } else if (project.offers_count > 0) {
    bannerTone = "bg-[#EAF2FE] text-[#0B4FB8]";
    dotTone = "bg-[#0B63E5]";
    bannerText = `${plural(project.offers_count, "предложение", "предложения", "предложений")}: выберите подходящие`;
  }

  const meta = [
    project.city_name,
    project.deadline ? `к ${deadlineLabel(project.deadline, new Date().getFullYear())}` : null,
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <Link
      prefetch={false}
      href={`/expert/procurement/${project.id}`}
      className={`group flex min-w-0 flex-col overflow-hidden rounded-[22px] border bg-white transition-[translate,border-color,box-shadow] duration-fast ease-out hover:-translate-y-0.5 hover:border-[#C7DAF7] hover:shadow-[0_16px_36px_rgba(16,24,40,0.08)] ${
        fresh ? "border-[#9FC3F7] shadow-[0_0_0_1px_#9FC3F7]" : "border-[#E4E7EC]"
      }`}
    >
      <div className="flex min-w-0 flex-1 flex-col gap-4 p-4 sm:px-[22px] sm:pb-[18px] sm:pt-[22px]">
        <div className="flex min-w-0 items-start gap-3.5">
          <div className="flex min-w-0 flex-1 flex-col gap-1.5">
            <h2 className="[overflow-wrap:anywhere] text-[18px] font-bold leading-snug text-[#14171F] transition-colors group-hover:text-[#0B63E5] sm:text-xl">
              {project.title}
            </h2>
            <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px] text-[#4B5563]">
              {!open ? <ProcPill tone="gray">Завершён</ProcPill> : null}
              {meta}
            </span>
          </div>

          {unreadMessages > 0 ? (
            <span
              aria-label={plural(unreadMessages, "новое сообщение", "новых сообщения", "новых сообщений")}
              className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-[10px] bg-[#EAF2FE] px-2.5 text-[13px] font-bold tabular-nums text-[#0B4FB8]"
            >
              <Icon name="chat" className="text-[15px]" />
              {unreadMessages}
            </span>
          ) : project.cover_url ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={project.cover_url}
              alt=""
              loading="lazy"
              className="size-14 shrink-0 rounded-[14px] bg-gray-50 object-cover sm:size-16"
            />
          ) : null}
        </div>

        <div
          className={`flex items-center gap-2.5 rounded-[14px] px-3.5 py-3 text-[13px] font-bold sm:text-sm ${bannerTone}`}
        >
          <span className={`size-2 shrink-0 rounded-full ${dotTone}`} />
          <span className="min-w-0 flex-1 truncate">{bannerText}</span>
          <Icon name="chevron_right" className="shrink-0 text-lg opacity-80" />
        </div>

        {rows.length > 0 && (
          <ul className="m-0 flex min-w-0 list-none flex-col gap-2 p-0 text-[13px] sm:text-sm">
            {rows.map((row, index) => (
              <li key={index} className="flex min-w-0 items-center justify-between gap-2.5">
                <span className="min-w-0 flex-1 truncate text-[#1F2937]">{row.text}</span>
                <span
                  className={`shrink-0 rounded-[7px] px-2 py-0.5 text-xs font-semibold ${
                    row.selected
                      ? "bg-[#E1F5E6] text-[#14602F]"
                      : row.offers_count > 0
                        ? "bg-[#EAF2FE] text-[#0B4FB8]"
                        : "bg-[#F1F3F6] text-[#4B5563]"
                  }`}
                >
                  {row.selected
                    ? "Выбрано"
                    : row.offers_count > 0
                      ? plural(row.offers_count, "предложение", "предложения", "предложений")
                      : "Пока без предложений"}
                </span>
              </li>
            ))}
            {total > rows.length ? (
              <li className="text-xs text-[#6B7280]">
                и ещё {plural(total - rows.length, "заявка", "заявки", "заявок")}
              </li>
            ) : null}
          </ul>
        )}
      </div>

      <div className="mt-auto flex flex-col gap-2.5 border-t border-[#EDF0F3] bg-[#F7F9FC] px-4 py-3 sm:px-[22px] sm:py-3.5">
        <div className="flex flex-wrap justify-between gap-x-3 gap-y-1 text-xs text-[#4B5563]">
          <span>
            {covered} из {plural(total, "заявки", "заявок", "заявок")} с предложениями
          </span>
          <span>
            <strong className="text-[#14171F]">{project.offers_count}</strong>{" "}
            {pluralWord(project.offers_count, "предложение", "предложения", "предложений")} ·{" "}
            <strong className="text-[#14171F]">{project.selected_count}</strong> выбрано
          </span>
        </div>
        <div aria-hidden className="h-1.5 w-full overflow-hidden rounded-full bg-[#E4E9F1]">
          <div
            className="h-full rounded-full bg-[#0B63E5] transition-[width] duration-base ease-out"
            style={{ width: `${pct}%` }}
          />
        </div>
      </div>
    </Link>
  );
}
