"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { AdminPage } from "@/components/admin/AdminPage";
import { AdminEmpty, AdminError, AdminSkeleton } from "@/components/admin/States";
import { oneOf, pageParam, useUrlQuery } from "@/components/admin/useUrlQuery";
import { Pagination } from "@/components/cabinet/Pagination";
import { OfferCard } from "@/components/expert-procurement/OfferCard";
import { OfferHistorySheet } from "@/components/expert-procurement/OfferHistorySheet";
import { FileThumb, ProcPill } from "@/components/expert-procurement/ui";
import { Lightbox } from "@/components/expert-projects/editor/Lightbox";
import { Icon } from "@/components/icons";
import {
  PAGE_SIZE,
  fetchOfferHistory,
  fetchProject,
  fetchProjects,
  fetchRequest,
  fetchRequests,
  type AdminDesigner,
  type AdminProject,
  type AdminProjectRow,
  type AdminRequest,
  type AdminRequestRow,
  type Page,
} from "@/lib/admin-procurement";
import { formatMoscow, money, num, plural } from "@/lib/format";
import type { Offer, ProjectFile, ProjectStatus, RequestStatus } from "@/lib/procurement";
import { deadlineLabel } from "@/lib/procurement-logic";
import { SEARCH_DEBOUNCE_MS } from "@/lib/search-debounce";

import { EmailProblemsButton, RecipientsBox } from "./EmailDelivery";

/**
 * Комплектация в админке: слева список заявок или проектов, справа карточка.
 *
 * Раскладка та же, что у «Пользователей»: на широком экране страница в высоту
 * окна, у списка и карточки по своей прокрутке; на телефоне — два экрана с
 * «Назад». Всё, что открыто, живёт в адресе, так что ссылку можно переслать.
 *
 * Карточка предложения — та же `OfferCard`, что у дизайнера: заявка закрыта для
 * админа всегда (`closed`), поэтому кнопок выбора на ней нет.
 */

type View = "requests" | "projects";

type Filters = {
  view: View;
  q: string;
  status: string;
  page: number;
  /** Открытая заявка или проект — по виду. */
  id: number | null;
  /** Заявка, открытая из карточки проекта. */
  request: number | null;
};

function idParam(params: URLSearchParams, name: string): number | null {
  const value = Number(params.get(name));
  return Number.isInteger(value) && value > 0 ? value : null;
}

const REQUEST_TABS: ReadonlyArray<{ value: "" | RequestStatus; label: string }> = [
  { value: "", label: "Все" },
  { value: "open", label: "Открытые" },
  { value: "closed", label: "Закрытые" },
  { value: "cancelled", label: "Отменённые" },
];

const PROJECT_TABS: ReadonlyArray<{ value: "" | ProjectStatus; label: string }> = [
  { value: "", label: "Все" },
  { value: "active", label: "Активные" },
  { value: "archived", label: "В архиве" },
];

const CODEC = {
  parse: (params: URLSearchParams): Filters => {
    const view = oneOf(params, "view", ["requests", "projects"] as const);
    const tabs = view === "requests" ? REQUEST_TABS : PROJECT_TABS;
    return {
      view,
      q: params.get("q") ?? "",
      status: oneOf(params, "status", tabs.map((tab) => tab.value) as unknown as readonly string[]),
      page: pageParam(params),
      id: idParam(params, "id"),
      request: view === "projects" ? idParam(params, "request") : null,
    };
  },
  serialize: (state: Filters) => ({
    view: state.view === "requests" ? null : state.view,
    q: state.q,
    status: state.status,
    page: state.page > 1 ? state.page : null,
    id: state.id,
    request: state.request,
  }),
};

type Load = "loading" | "ready" | "error";

export function ProcurementAdminClient() {
  const [filters, setFilters] = useUrlQuery(CODEC);
  const [draft, setDraft] = useState(filters.q);
  const pushed = useRef(filters.q);
  const [list, setList] = useState<Page<AdminRequestRow> | Page<AdminProjectRow> | null>(null);
  const [listView, setListView] = useState<View>(filters.view);
  const [listState, setListState] = useState<Load>("loading");
  const [listKey, setListKey] = useState(0);

  useEffect(() => {
    if (filters.q !== pushed.current) {
      pushed.current = filters.q;
      setDraft(filters.q);
    }
  }, [filters.q]);

  useEffect(() => {
    const timer = setTimeout(() => {
      const q = draft.trim();
      pushed.current = q;
      setFilters((prev) => (prev.q === q ? prev : { ...prev, q, page: 1 }));
    }, SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [draft, setFilters]);

  useEffect(() => {
    let cancelled = false;
    const view = filters.view;
    setListState((prev) => (list && prev === "ready" && listView === view ? prev : "loading"));
    const load =
      view === "requests"
        ? fetchRequests(filters.q, filters.status, filters.page)
        : fetchProjects(filters.q, filters.status, filters.page);
    load
      .then((data) => {
        if (cancelled) return;
        setList(data);
        setListView(view);
        setListState("ready");
      })
      .catch(() => {
        if (!cancelled) setListState("error");
      });
    return () => {
      cancelled = true;
    };
    // `list` и `listView` только решают, мигать ли скелетоном.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filters.view, filters.q, filters.status, filters.page, listKey]);

  const switchView = useCallback(
    (view: View) =>
      setFilters((prev) =>
        prev.view === view ? prev : { ...prev, view, status: "", page: 1, id: null, request: null },
      ),
    [setFilters],
  );

  const openProject = useCallback(
    (id: number) => setFilters((prev) => ({ ...prev, view: "projects", status: "", page: 1, id, request: null })),
    [setFilters],
  );

  const tabs = filters.view === "requests" ? REQUEST_TABS : PROJECT_TABS;
  const totalPages = list ? Math.max(1, Math.ceil(list.total / PAGE_SIZE)) : 1;
  const ready = listState === "ready" && list && listView === filters.view;
  const selected = filters.id !== null;

  return (
    <AdminPage
      title="Комплектация"
      description="Заявки дизайнеров и предложения компаний"
      width="full"
      fill
      actions={<EmailProblemsButton />}
    >
      <div className="mt-4 flex items-start gap-6 lg:min-h-0 lg:flex-1 lg:items-stretch">
        <section
          className={`w-full flex-col gap-3 lg:flex lg:min-h-0 lg:w-auto lg:shrink-0 lg:grow-0 lg:basis-[420px] ${
            selected ? "hidden" : "flex"
          }`}
        >
          <Segmented
            value={filters.view}
            options={[
              { value: "requests", label: "Заявки" },
              { value: "projects", label: "Проекты" },
            ]}
            onChange={switchView}
            wide
          />

          <label className="flex h-11 shrink-0 items-center gap-2 rounded-xl border border-neutral-border bg-white px-3 shadow-sm focus-within:border-primary">
            <Icon name="search" className="text-[20px] text-gray-400" />
            <input
              type="search"
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              placeholder="Дизайнер, компания, заявка или проект"
              className="min-w-0 flex-1 border-0 bg-transparent p-0 text-base text-neutral-text outline-none placeholder:text-gray-400 focus:ring-0"
            />
          </label>

          <Segmented
            value={filters.status}
            options={tabs}
            onChange={(status) => setFilters((prev) => ({ ...prev, status, page: 1 }))}
          />

          {listState === "loading" || (listState === "ready" && !ready) ? (
            <AdminSkeleton rows={8} height="h-[76px]" />
          ) : null}
          {listState === "error" ? <AdminError onRetry={() => setListKey((key) => key + 1)} /> : null}
          {ready && list.items.length === 0 ? (
            <AdminEmpty
              icon="search_off"
              title={filters.view === "requests" ? "Заявок не нашлось" : "Проектов не нашлось"}
            />
          ) : null}
          {ready && list.items.length > 0 ? (
            <>
              <ul className="overflow-hidden rounded-2xl border border-gray-100 bg-white shadow-sm lg:min-h-0 lg:overflow-y-auto lg:overscroll-contain">
                {filters.view === "requests"
                  ? (list.items as AdminRequestRow[]).map((row) => (
                      <RequestRow
                        key={row.id}
                        row={row}
                        active={row.id === filters.id}
                        onOpen={() => setFilters((prev) => ({ ...prev, id: row.id }))}
                      />
                    ))
                  : (list.items as AdminProjectRow[]).map((row) => (
                      <ProjectRow
                        key={row.id}
                        row={row}
                        active={row.id === filters.id}
                        onOpen={() => setFilters((prev) => ({ ...prev, id: row.id, request: null }))}
                      />
                    ))}
              </ul>
              <div className="flex shrink-0 items-center justify-between gap-3 px-1">
                <span className="text-[13px] text-neutral-text-secondary">
                  {num((filters.page - 1) * PAGE_SIZE + 1)}–
                  {num(Math.min(filters.page * PAGE_SIZE, list.total))} из {num(list.total)}
                </span>
                <Pagination
                  page={filters.page}
                  totalPages={totalPages}
                  onChange={(page) => setFilters((prev) => ({ ...prev, page }))}
                  className=""
                />
              </div>
            </>
          ) : null}
        </section>

        <section
          className={`min-w-0 max-w-[820px] flex-1 lg:min-h-0 lg:overflow-y-auto lg:overscroll-contain ${
            selected ? "block" : "hidden lg:block"
          }`}
        >
          {filters.id === null ? (
            <AdminEmpty
              icon={filters.view === "requests" ? "request_quote" : "folder_open"}
              title={filters.view === "requests" ? "Выберите заявку" : "Выберите проект"}
            />
          ) : filters.view === "requests" ? (
            <RequestCard
              key={`r${filters.id}`}
              id={filters.id}
              backLabel="Все заявки"
              onBack={() => setFilters((prev) => ({ ...prev, id: null }))}
              onOpenProject={openProject}
            />
          ) : filters.request !== null ? (
            <RequestCard
              key={`pr${filters.request}`}
              id={filters.request}
              backLabel="К проекту"
              backAlways
              onBack={() => setFilters((prev) => ({ ...prev, request: null }))}
              onOpenProject={() => setFilters((prev) => ({ ...prev, request: null }))}
            />
          ) : (
            <ProjectCard
              key={`p${filters.id}`}
              id={filters.id}
              onBack={() => setFilters((prev) => ({ ...prev, id: null }))}
              onOpenRequest={(request) => setFilters((prev) => ({ ...prev, request }))}
            />
          )}
        </section>
      </div>
    </AdminPage>
  );
}

// ─── Общее ────────────────────────────────────────────────────────────────────

function Segmented<T extends string>({
  value,
  options,
  onChange,
  wide = false,
}: {
  value: T;
  options: ReadonlyArray<{ value: T; label: string }>;
  onChange: (value: T) => void;
  wide?: boolean;
}) {
  return (
    // На телефоне ряд во всю ширину: четыре статуса не влезали в 358 px и
    // вылезали за правое поле.
    <div className={`flex shrink-0 gap-1 rounded-lg bg-[#f0f2f4] p-1 ${wide ? "" : "sm:self-start"}`}>
      {options.map((option) => {
        const active = option.value === value;
        return (
          <button
            key={option.value || "all"}
            type="button"
            aria-pressed={active}
            onClick={() => onChange(option.value)}
            className={`min-h-10 rounded-md py-2 transition-colors ${
              wide ? "flex-1 px-3.5 text-sm" : "flex-1 px-1.5 text-[13px] sm:flex-none sm:px-3.5"
            } ${
              active
                ? "bg-white font-bold text-primary shadow-sm"
                : "font-semibold text-neutral-text-secondary hover:text-neutral-text"
            }`}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}

const SHORT_DATE = new Intl.DateTimeFormat("ru-RU", { timeZone: "Europe/Moscow", day: "numeric", month: "short" });

function shortDate(value: string): string {
  return SHORT_DATE.format(new Date(value)).replace(".", "");
}

function RequestStatusPill({ status, company }: { status: RequestStatus; company?: string | null }) {
  if (status === "open") return <ProcPill tone="blue">Открыта</ProcPill>;
  if (status === "cancelled") return <ProcPill tone="gray">Отменена</ProcPill>;
  return <ProcPill tone="green">{company ? "Выбрана компания" : "Закрыта"}</ProcPill>;
}

function ProjectStatusPill({ status }: { status: ProjectStatus }) {
  return status === "active" ? <ProcPill tone="blue">Активен</ProcPill> : <ProcPill tone="gray">В архиве</ProcPill>;
}

function rowClass(active: boolean): string {
  return `flex w-full flex-col gap-0.5 px-4 py-3 text-left transition-colors ${
    active ? "bg-primary/5 shadow-[inset_3px_0_0_var(--color-primary)]" : "hover:bg-gray-50 active:bg-gray-100"
  }`;
}

// ─── Список ───────────────────────────────────────────────────────────────────

function RequestRow({ row, active, onOpen }: { row: AdminRequestRow; active: boolean; onOpen: () => void }) {
  return (
    <li className="border-b border-gray-100 last:border-0">
      <button type="button" onClick={onOpen} aria-current={active ? "true" : undefined} className={rowClass(active)}>
        <span className="flex items-start justify-between gap-3">
          <span className="min-w-0 truncate text-sm font-semibold text-neutral-text">{row.title}</span>
          <RequestStatusPill status={row.status} company={row.accepted_company_name} />
        </span>
        <span className="truncate text-xs text-neutral-text-secondary">
          {row.designer.name} · Проект №{row.project_id}
        </span>
        <span className="truncate text-xs text-gray-400">
          {[
            row.category_name,
            row.accepted_company_name
              ? `выбрана ${row.accepted_company_name}`
              : row.offers_count
                ? plural(row.offers_count, "предложение", "предложения", "предложений")
                : "нет предложений",
            shortDate(row.created_at),
          ]
            .filter(Boolean)
            .join(" · ")}
        </span>
      </button>
    </li>
  );
}

function ProjectRow({ row, active, onOpen }: { row: AdminProjectRow; active: boolean; onOpen: () => void }) {
  return (
    <li className="border-b border-gray-100 last:border-0">
      <button type="button" onClick={onOpen} aria-current={active ? "true" : undefined} className={rowClass(active)}>
        <span className="flex items-start justify-between gap-3">
          <span className="min-w-0 truncate text-sm font-semibold text-neutral-text">Проект №{row.id}</span>
          <ProjectStatusPill status={row.status} />
        </span>
        <span className="truncate text-xs text-neutral-text-secondary">
          {[row.designer.name, row.city_name].filter(Boolean).join(" · ")}
        </span>
        <span className="truncate text-xs text-gray-400">
          {row.requests_count
            ? `${plural(row.requests_count, "заявка", "заявки", "заявок")}${
                row.open_requests_count ? `, ${num(row.open_requests_count)} открыто` : ""
              }`
            : "нет заявок"}
          {row.offers_count ? ` · ${plural(row.offers_count, "предложение", "предложения", "предложений")}` : ""}
          {` · ${shortDate(row.created_at)}`}
        </span>
      </button>
    </li>
  );
}

// ─── Карточки ─────────────────────────────────────────────────────────────────

function useCard<T>(load: () => Promise<T>): [T | null, Load, () => void] {
  const [data, setData] = useState<T | null>(null);
  const [state, setState] = useState<Load>("loading");
  const [key, setKey] = useState(0);
  // На телефоне карточка — отдельный экран, а страница прокручена туда, где
  // стояла нажатая строка: без этого карточка открывалась с середины, без
  // заголовка и «Назад». На широком экране у карточки своя прокрутка.
  useEffect(() => {
    // Прокручивает не окно, а `<main>` оболочки админки.
    if (!window.matchMedia("(min-width: 1024px)").matches) document.querySelector("main")?.scrollTo(0, 0);
  }, []);
  useEffect(() => {
    let cancelled = false;
    setState("loading");
    load()
      .then((value) => {
        if (cancelled) return;
        setData(value);
        setState("ready");
      })
      .catch(() => {
        if (!cancelled) setState("error");
      });
    return () => {
      cancelled = true;
    };
    // Карточка пересоздаётся по `key` родителя; `load` меняется на каждый рендер.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return [data, state, () => setKey((value) => value + 1)];
}

function BackButton({ label, onClick, always = false }: { label: string; onClick: () => void; always?: boolean }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`inline-flex min-h-11 items-center gap-1.5 self-start text-sm font-bold text-neutral-text-secondary hover:text-neutral-text ${
        always ? "" : "lg:hidden"
      }`}
    >
      <Icon name="arrow_back" className="text-[20px]" />
      {label}
    </button>
  );
}

const BOX = "rounded-2xl border border-gray-100 bg-white p-5 shadow-sm";

function DesignerBox({ designer }: { designer: AdminDesigner }) {
  return (
    <div className={BOX}>
      <p className="mb-2 text-xs font-bold uppercase tracking-[0.05em] text-neutral-text-secondary">Дизайнер</p>
      <div className="flex items-center gap-3">
        <span className="flex size-10 shrink-0 items-center justify-center overflow-hidden rounded-full bg-[#f0f2f4] text-sm font-bold text-neutral-text-secondary">
          {designer.avatar_url ? (
            // eslint-disable-next-line @next/next/no-img-element -- файл из S3
            <img src={designer.avatar_url} alt="" className="size-full object-cover" />
          ) : (
            designer.name.trim().charAt(0).toUpperCase()
          )}
        </span>
        <span className="min-w-0">
          <Link
            prefetch={false}
            href={`/admin/specialists/${designer.id}`}
            className="block truncate text-sm font-bold text-primary hover:underline"
          >
            {designer.name}
          </Link>
          {designer.phone ? (
            <a href={`tel:${designer.phone}`} className="block text-[13px] text-neutral-text-secondary">
              {designer.phone}
            </a>
          ) : null}
        </span>
      </div>
    </div>
  );
}

function Files({ title, files }: { title: string; files: ProjectFile[] }) {
  const [viewer, setViewer] = useState<{ images: string[]; index: number } | null>(null);
  if (!files.length) return null;
  const images = files.filter((file) => file.kind === "image").map((file) => file.url);
  return (
    <div>
      <p className="mb-2 text-xs font-bold uppercase tracking-[0.05em] text-neutral-text-secondary">{title}</p>
      <div className="flex flex-wrap gap-2">
        {files.map((file) =>
          file.kind === "pdf" ? (
            <FileThumb key={file.id} src={null} name={file.original_name} pdf href={file.url} />
          ) : (
            <FileThumb
              key={file.id}
              src={file.thumbnail_url ?? file.url}
              name={file.original_name}
              pdf={false}
              onOpen={() => setViewer({ images, index: Math.max(0, images.indexOf(file.url)) })}
            />
          ),
        )}
      </div>
      <Lightbox
        state={viewer}
        onIndexChange={(index) => setViewer((prev) => (prev ? { ...prev, index } : prev))}
        onClose={() => setViewer(null)}
      />
    </div>
  );
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-neutral-text-secondary">{label}</dt>
      <dd className="mt-0.5 text-sm font-bold text-neutral-text">{children}</dd>
    </div>
  );
}

function RequestCard({
  id,
  backLabel,
  backAlways = false,
  onBack,
  onOpenProject,
}: {
  id: number;
  backLabel: string;
  backAlways?: boolean;
  onBack: () => void;
  onOpenProject: (projectId: number) => void;
}) {
  const [request, state, retry] = useCard<AdminRequest>(() => fetchRequest(id));
  const [history, setHistory] = useState<Offer | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const back = <BackButton label={backLabel} onClick={onBack} always={backAlways} />;

  if (state === "loading" && !request) {
    return (
      <div className="flex flex-col gap-3">
        {back}
        <AdminSkeleton rows={4} height="h-32" />
      </div>
    );
  }
  if (state === "error" || !request) {
    return (
      <div className="flex flex-col gap-3">
        {back}
        <AdminError text="Не удалось загрузить заявку." onRetry={retry} />
      </div>
    );
  }

  const closed = request.status !== "open";
  const thisYear = new Date().getFullYear();

  return (
    <div className="flex flex-col gap-4 pb-6">
      {back}

      <div className={BOX}>
        <div className="flex flex-wrap items-center gap-2">
          <RequestStatusPill status={request.status} company={request.accepted_company_name} />
          <span className="text-[13px] text-neutral-text-secondary">
            создана {formatMoscow(request.created_at)}
            {request.closed_at ? ` · закрыта ${formatMoscow(request.closed_at)}` : ""}
          </span>
        </div>
        <h2 className="mt-2 whitespace-pre-wrap break-words text-xl font-bold text-neutral-text">{request.text}</h2>
        <p className="mt-2 text-sm text-neutral-text-secondary">
          {request.category_name ?? "Категория не определена"}
          {request.category_source === "ai" ? " · ИИ" : ""}
        </p>
        <dl className="mt-4 grid grid-cols-2 gap-4 border-t border-gray-100 pt-4 sm:grid-cols-4">
          {request.budget_kopecks !== null ? <Fact label="Бюджет">до {money(request.budget_kopecks)}</Fact> : null}
          {request.deadline ? <Fact label="Срок">{deadlineLabel(request.deadline, thisYear)}</Fact> : null}
        </dl>
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <DesignerBox designer={request.designer} />
        <div className={BOX}>
          <p className="mb-2 text-xs font-bold uppercase tracking-[0.05em] text-neutral-text-secondary">Проект</p>
          <button
            type="button"
            onClick={() => onOpenProject(request.project_id)}
            className="block max-w-full truncate text-left text-sm font-bold text-primary hover:underline"
          >
            Проект №{request.project_id}
          </button>
          <p className="mt-0.5 flex flex-wrap items-center gap-2 text-[13px] text-neutral-text-secondary">
            {request.city_name ?? "город не указан"}
            {request.project_status === "archived" ? <ProcPill tone="gray">В архиве</ProcPill> : null}
          </p>
        </div>
      </div>

      {request.project_files.length ? (
        <div className={`${BOX} flex flex-col gap-4`}>
          <Files title="Файлы проекта" files={request.project_files} />
        </div>
      ) : null}

      <RecipientsBox recipients={request.recipients ?? []} />

      <div className="flex flex-wrap items-baseline justify-between gap-2 px-1 pt-2">
        <h3 className="text-base font-bold text-neutral-text">
          {request.offers.length
            ? plural(request.offers.length, "предложение", "предложения", "предложений")
            : "Предложений пока нет"}
        </h3>
        {request.companies_count !== null ? (
          <span className="text-[13px] text-neutral-text-secondary">
            видна {plural(request.companies_count, "компании", "компаниям", "компаниям")}
          </span>
        ) : null}
      </div>

      {request.offers.map((offer) => (
        <OfferCard
          key={offer.id}
          offer={offer}
          fresh={false}
          closed
          won={offer.status === "accepted"}
          lost={closed && offer.status !== "accepted"}
          budget={request.budget_kopecks}
          quantityValue={null}
          busy={false}
          onReject={() => undefined}
          onUnreject={() => undefined}
          onAccept={() => undefined}
          onHistory={() => {
            setHistory(offer);
            setHistoryOpen(true);
          }}
          catalogLinks={false}
        />
      ))}

      <OfferHistorySheet
        offer={history}
        open={historyOpen}
        onClose={() => setHistoryOpen(false)}
        load={fetchOfferHistory}
        rewardHeading="Вознаграждение дизайнеру"
      />
    </div>
  );
}

function ProjectCard({
  id,
  onBack,
  onOpenRequest,
}: {
  id: number;
  onBack: () => void;
  onOpenRequest: (requestId: number) => void;
}) {
  const [project, state, retry] = useCard<AdminProject>(() => fetchProject(id));
  const back = <BackButton label="Все проекты" onClick={onBack} />;

  if (state === "loading" && !project) {
    return (
      <div className="flex flex-col gap-3">
        {back}
        <AdminSkeleton rows={3} height="h-32" />
      </div>
    );
  }
  if (state === "error" || !project) {
    return (
      <div className="flex flex-col gap-3">
        {back}
        <AdminError text="Не удалось загрузить проект." onRetry={retry} />
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-4 pb-6">
      {back}

      <div className={BOX}>
        <div className="flex flex-wrap items-center gap-2">
          <ProjectStatusPill status={project.status} />
          <span className="text-[13px] text-neutral-text-secondary">создан {formatMoscow(project.created_at)}</span>
        </div>
        <h2 className="mt-2 text-xl font-bold text-neutral-text">Проект №{project.id}</h2>
        {project.city_name ? <p className="mt-1 text-sm text-neutral-text-secondary">{project.city_name}</p> : null}
      </div>

      <DesignerBox designer={project.designer} />

      {project.files.length ? (
        <div className={BOX}>
          <Files title="Файлы проекта" files={project.files} />
        </div>
      ) : null}

      <h3 className="px-1 pt-2 text-base font-bold text-neutral-text">
        {project.requests.length
          ? plural(project.requests.length, "заявка", "заявки", "заявок")
          : "Заявок пока нет"}
      </h3>
      {project.requests.length ? (
        <ul className="overflow-hidden rounded-2xl border border-gray-100 bg-white shadow-sm">
          {project.requests.map((row) => (
            <li key={row.id} className="border-b border-gray-100 last:border-0">
              <button type="button" onClick={() => onOpenRequest(row.id)} className={rowClass(false)}>
                <span className="flex items-start justify-between gap-3">
                  <span className="min-w-0 truncate text-sm font-semibold text-neutral-text">{row.title}</span>
                  <RequestStatusPill status={row.status} company={row.accepted_company_name} />
                </span>
                <span className="truncate text-xs text-gray-400">
                  {[
                    row.category_name,
                    row.accepted_company_name
                      ? `выбрана ${row.accepted_company_name}`
                      : row.offers_count
                        ? plural(row.offers_count, "предложение", "предложения", "предложений")
                        : "нет предложений",
                    shortDate(row.created_at),
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
