"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { oneOf, pageParam, useUrlQuery } from "@/components/admin/useUrlQuery";
import { PageColumn } from "@/components/cabinet/PageColumn";
import { Pagination } from "@/components/cabinet/Pagination";
import { tablistKeyDown } from "@/components/cabinet/tablist";
import { Icon } from "@/components/icons";
import { num, plural, pluralWord } from "@/lib/format";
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
              Опишите, что нужно: нейросеть разделит запрос на заявки и отправит их подходящим компаниям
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
            placeholder="Поиск по проектам и товарам"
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
            className={`grid gap-5 [grid-template-columns:repeat(auto-fill,minmax(min(100%,340px),1fr))] transition-opacity duration-fast ease-out ${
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

/** Сколько дней до срока проекта; `null` — срока нет. Срок — дата без времени, считаем по дням. */
export function daysLeft(deadline: string | null, now: Date = new Date()): number | null {
  if (!deadline) return null;
  const [year, month, day] = deadline.split("-").map(Number);
  if (!year || !month || !day) return null;
  const end = Date.UTC(year, month - 1, day);
  const today = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
  return Math.round((end - today) / 86_400_000);
}

/** Срок ближе этого числа дней подсвечивается: пора выбирать. */
const URGENT_DAYS = 14;

/**
 * Карточка проекта: что требует внимания, три цифры, охват заявок и следующий шаг.
 * Вся карточка нажимается (ссылка-кнопка растянута на неё), строки внимания — свои ссылки.
 */
function ProjectRow({ project }: { project: ProjectListItem }) {
  const open = project.status === "active";
  const href = `/expert/procurement/${project.id}`;
  const total = project.requests_count;
  const covered = project.requests_with_offers_count ?? 0;
  const pct = total > 0 ? Math.min(100, Math.round((covered / total) * 100)) : 0;
  const unread = project.unread_messages_count ?? 0;
  const fresh = project.new_offers_count;
  const attention = (fresh > 0 ? 1 : 0) + (unread > 0 ? 1 : 0);
  const left = open ? daysLeft(project.deadline) : null;

  const chips = project.request_previews.slice(0, 3);
  const moreChips = Math.max(0, total - chips.length);

  const meta = [
    project.city_name,
    project.deadline ? `до ${deadlineLabel(project.deadline, new Date().getFullYear())}` : null,
  ].filter(Boolean);

  const freshRow = (
    <Link
      prefetch={false}
      href={href}
      className="relative z-10 flex items-center gap-2.5 bg-[#EAF2FE] px-3 py-2.5 text-sm text-[#0B3F94] transition-colors md:hover:bg-[#DCEAFE]"
    >
      <span className="size-2 shrink-0 rounded-full bg-[#0B63E5]" />
      <span className="min-w-0 flex-1">
        <b className="font-semibold">
          {plural(fresh, "новое предложение", "новых предложения", "новых предложений")}
        </b>{" "}
        {pluralWord(fresh, "ждёт", "ждут", "ждут")} решения
      </span>
      <Icon name="chevron_right" className="shrink-0 text-base" />
    </Link>
  );
  const unreadRow = (
    <Link
      prefetch={false}
      href={href}
      className="relative z-10 flex items-center gap-2.5 bg-[#FFF3E6] px-3 py-2.5 text-sm text-[#8A3A08] transition-colors md:hover:bg-[#FFE9D2]"
    >
      <span className="size-2 shrink-0 rounded-full bg-[#E06A12]" />
      <span className="min-w-0 flex-1">
        <b className="font-semibold">
          {plural(unread, "новое сообщение", "новых сообщения", "новых сообщений")}
        </b>{" "}
        от компаний: нужно ответить
      </span>
      <Icon name="chevron_right" className="shrink-0 text-base" />
    </Link>
  );

  let cta = "Открыть проект";
  if (fresh > 0) cta = "Смотреть предложения";
  else if (unread > 0) cta = "Ответить на сообщения";

  return (
    <article
      className={`group relative flex min-w-0 flex-col gap-4 rounded-2xl border bg-white p-5 transition-[border-color,box-shadow] duration-fast ease-out md:hover:shadow-[0_12px_32px_rgba(16,24,40,0.08)] ${
        attention > 0 ? "border-[#C7DAF7]" : "border-[#E6E8EE]"
      }`}
    >
      <div className="min-w-0">
        <h2 className="[overflow-wrap:anywhere] text-lg font-semibold leading-snug text-[#141821]">
          {project.title}
        </h2>
        <p className="mt-1 flex flex-wrap items-center gap-x-1.5 text-[13px] text-[#5E6577]">
          {!open ? <ProcPill tone="gray">Завершён</ProcPill> : null}
          {meta.join(" · ")}
          {left !== null && left >= 0 && left <= URGENT_DAYS ? (
            <>
              {meta.length ? " · " : null}
              <span className="font-semibold text-[#B4460C]">
                {left === 0 ? "срок сегодня" : `осталось ${plural(left, "день", "дня", "дней")}`}
              </span>
            </>
          ) : null}
          {left !== null && left < 0 ? (
            <>
              {meta.length ? " · " : null}
              <span className="font-semibold text-[#B42318]">срок прошёл</span>
            </>
          ) : null}
        </p>
      </div>

      {attention === 2 ? (
        <div className="flex flex-col overflow-hidden rounded-[10px] border border-[#E6E8EE]">
          <div className="bg-[#FAFBFC] px-3 pb-1.5 pt-2 text-[11px] font-semibold uppercase tracking-[0.04em] text-[#5E6577]">
            Требует внимания · {attention}
          </div>
          {freshRow}
          <div className="border-t border-white">{unreadRow}</div>
        </div>
      ) : attention === 1 ? (
        <div className="overflow-hidden rounded-[10px]">{fresh > 0 ? freshRow : unreadRow}</div>
      ) : !open ? (
        <div className="flex items-center gap-2.5 rounded-[10px] bg-[#E1F5E6] px-3 py-2.5 text-sm text-[#14602F]">
          <Icon name="check_circle" className="shrink-0 text-base" />
          <span>
            Подбор завершён
            {project.selected_count > 0 ? ` · выбрано ${project.selected_count}` : ""}
          </span>
        </div>
      ) : (
        <div className="flex items-center gap-2.5 rounded-[10px] bg-[#F4F5F8] px-3 py-2.5 text-sm text-[#3A4050]">
          <Icon name="schedule" className="shrink-0 text-base text-[#5E6577]" />
          <span className="min-w-0">
            {project.offers_count > 0 ? "Выберите подходящие предложения" : "Ждём предложений"}
            {project.companies_count ? (
              <>
                {" "}· заявки получили{" "}
                <b className="font-semibold">
                  {plural(project.companies_count, "компания", "компании", "компаний")}
                </b>
              </>
            ) : null}
          </span>
        </div>
      )}

      <dl className="m-0 grid grid-cols-3 gap-2">
        <Stat value={project.offers_count} label={pluralWord(project.offers_count, "предложение", "предложения", "предложений")} />
        <Stat
          value={project.companies_count}
          label={pluralWord(project.companies_count ?? 0, "компания", "компании", "компаний")}
        />
        <Stat value={project.selected_count} label="выбрано" />
      </dl>

      <div>
        <div className="mb-1.5 flex justify-between gap-2 text-xs text-[#5E6577]">
          <span>Заявки с предложениями</span>
          <span className="font-semibold tabular-nums text-[#141821]">
            {covered} из {total}
          </span>
        </div>
        <div aria-hidden className="h-1.5 overflow-hidden rounded-full bg-[#ECEEF2]">
          <div
            className="h-full rounded-full bg-[#0B63E5] transition-[width] duration-base ease-out"
            style={{ width: `${pct}%` }}
          />
        </div>
      </div>

      {chips.length > 0 ? (
        <ul className="m-0 flex list-none flex-wrap gap-1.5 p-0">
          {chips.map((text, index) => (
            <li
              key={index}
              className="max-w-full truncate rounded-full bg-[#F1F3F6] px-2.5 py-1 text-xs text-[#3A4050]"
            >
              {text}
            </li>
          ))}
          {moreChips > 0 ? (
            <li className="rounded-full bg-[#F1F3F6] px-2.5 py-1 text-xs text-[#5E6577]">
              +{moreChips}
            </li>
          ) : null}
        </ul>
      ) : null}

      {/* Растянутая ссылка: вся карточка ведёт в проект, но вложенных ссылок в ссылке нет. */}
      <Link
        prefetch={false}
        href={href}
        aria-label={`${cta}: ${project.title}`}
        className={`mt-auto flex h-11 items-center justify-center rounded-[10px] text-sm font-semibold transition-colors duration-fast ease-out after:absolute after:inset-0 after:rounded-2xl after:content-[''] ${
          fresh > 0
            ? "bg-[#0B63E5] text-white md:hover:bg-[#0851BE]"
            : "border border-[#D5D9E2] bg-white text-[#141821] md:group-hover:bg-[#F4F5F8]"
        }`}
      >
        {cta}
      </Link>
    </article>
  );
}

/** Цифра карточки; ноль бледнее, `null` («не посчитано») — прочерк, а не ноль. */
function Stat({ value, label }: { value: number | null; label: string }) {
  return (
    <div className="flex min-w-0 flex-col-reverse">
      <dt className="truncate text-xs text-[#5E6577]">{label}</dt>
      <dd className={`m-0 text-xl font-bold tabular-nums ${value ? "text-[#141821]" : "text-[#8A90A0]"}`}>
        {num(value)}
      </dd>
    </div>
  );
}
