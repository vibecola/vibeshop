"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { PageColumn } from "@/components/cabinet/PageColumn";
import { usePhone } from "@/components/cabinet/usePhone";
import { announceProcurementRead } from "@/components/cabinet/useProcurementUnread";
import { useUnsavedGuard } from "@/components/cabinet/useUnsavedGuard";
import { Icon } from "@/components/icons";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import {
  attachProjectFiles,
  deleteProject,
  deleteProjectFile,
  deleteRequest,
  loadProject,
  loadProjectThreads,
  offerAction,
  parseText,
  ProcurementError,
  reorderProjectFiles,
  setProjectClosed,
  updateProject,
  updateRequest,
  type Offer,
  type ProcurementMessage,
  type ProcurementThreadSummary,
  type ProjectFile,
  type ProjectRequest,
  type ProjectResponse,
} from "@/lib/procurement";
import { collectNew, deadlineLabel, MAX_PROJECT_FILES } from "@/lib/procurement-logic";
import { money, plural } from "@/lib/format";
import { motionMs, prefersReducedMotion } from "@/lib/motion";

import { CategorySheet } from "./CategoryPicker";
import { InlineText } from "./InlineText";
import { useFilesDraft } from "./MaterialsBlock";
import { OfferHistorySheet } from "./OfferHistorySheet";
import { ProjectParamsSheet } from "./ProjectParamsSheet";
import { RequestComposer } from "./RequestComposer";
import { firstRequest, RequestGroups, rowInfo, visibleRequests, type RequestContext } from "./RequestGroups";
import { chatEntries, RequestPanel, type PanelView } from "./RequestPanel";
import {
  CompareOffersSheet,
  SplitRequestSheet,
  type OfferActionName,
  type RunAction,
  type SplitPreview,
} from "./RequestSheets";
import { BackLink, EmptyCard, ErrorCard, ProcPill, RowMenu, RowsSkeleton } from "./ui";
import { usePendingPoll, useProcurementSignals } from "./useProcurementSignals";

/** Сколько держится группа «Только что добавлены»: потом заявки встают в свои группы. */
const JUST_ADDED_MS = 20_000;

/**
 * Проект комплектации (Project.dc.html): шапка с охватом и тем, что требует внимания, слева
 * заявки группами, справа панель выбранной заявки с предложениями и чатами. Параметры
 * проекта — шторкой, новые заявки — разбором текста прямо над списком.
 *
 * Открытие гасит «новые» на сервере, поэтому пометки держит экран (`collectNew`), а бейдж
 * меню перечитывается.
 */
export function ProjectClient({ projectId }: { projectId: number }) {
  const [project, setProject] = useState<ProjectResponse | null>(null);
  const [threads, setThreads] = useState<Map<string, ProcurementThreadSummary>>(() => new Map());
  const [error, setError] = useState<ProcurementError | null>(null);
  const [newIds, setNewIds] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  // Выбор в панели. `null` — не выбирали: на компьютере открыта самая срочная заявка.
  const [view, setView] = useState<PanelView | null>(null);
  const [panelHidden, setPanelHidden] = useState(false);
  // Каждое открытие шторки на телефоне — свой экземпляр: у закрывающейся ещё тикает таймер
  // ухода, и, переиспользованная, она закрыла бы только что выбранную заявку.
  const [openSeq, setOpenSeq] = useState(0);
  const [composing, setComposing] = useState(false);
  const [justAdded, setJustAdded] = useState<Set<number>>(() => new Set());
  const [paramsOpen, setParamsOpen] = useState(false);
  const [history, setHistory] = useState<Offer | null>(null);
  const [compareId, setCompareId] = useState<number | null>(null);
  const [splitPreview, setSplitPreview] = useState<SplitPreview | null>(null);
  const [splitOpen, setSplitOpen] = useState(false);
  const [splittingId, setSplittingId] = useState<number | null>(null);
  const [categoryFor, setCategoryFor] = useState<ProjectRequest | null>(null);
  const [categoryOpen, setCategoryOpen] = useState(false);
  const phone = usePhone({ clientOnly: true });
  const counter = useRef(0);
  const router = useRouter();
  const confirm = useConfirm();
  const toast = useToast();

  // Ветка, открытая в панели прямо сейчас. Сводка, перечитанная по сигналу, ещё считает новое
  // сообщение в ней непрочитанным: панель прочтёт его через миг, а бейджи успевали мигнуть.
  const openThread = useRef<string | null>(null);

  const apply = useCallback((next: ProjectResponse) => {
    // Ответ на правку отменяет чтение, начатое до неё: оно принесло бы старое.
    counter.current += 1;
    setProject(next);
    setError(null);
    setNewIds((known) => collectNew(known, next.requests.flatMap((request) => request.offers)));
  }, []);

  const load = useCallback(async () => {
    const id = ++counter.current;
    try {
      const [next, threadList] = await Promise.all([
        loadProject(projectId),
        loadProjectThreads(projectId).catch(() => [] as ProcurementThreadSummary[]),
      ]);
      if (id !== counter.current) return;
      apply(next);
      setThreads(
        new Map(
          threadList.map((item) => {
            const key = `${item.request_id}:${item.company_id}`;
            return [key, key === openThread.current ? { ...item, unread_count: 0 } : item];
          }),
        ),
      );
      announceProcurementRead();
    } catch (failure) {
      if (id === counter.current) setError(failure as ProcurementError);
    }
  }, [projectId, apply]);

  useEffect(() => {
    void load();
  }, [load]);

  useProcurementSignals((id) => {
    if (id === null || project?.requests.some((request) => request.id === id)) void load();
  });

  const active = project?.status === "active";
  usePendingPoll(
    Boolean(
      active && project?.requests.some((item) => !item.is_closed && item.category_source === "pending"),
    ),
    () => void load(),
  );

  useEffect(() => {
    if (justAdded.size === 0) return;
    const timer = window.setTimeout(() => setJustAdded(new Set()), JUST_ADDED_MS);
    return () => window.clearTimeout(timer);
  }, [justAdded]);

  const run: RunAction = useCallback(
    async (action) => {
      setBusy(true);
      try {
        apply(await action());
        return true;
      } catch (failure) {
        toast((failure as Error).message, "error");
        // 409 и 404: на сервере уже не то, что на экране.
        const status = (failure as ProcurementError).status;
        if (status === 409 || status === 404) void load();
        return false;
      } finally {
        setBusy(false);
      }
    },
    [apply, load, toast],
  );

  const readyFiles = useMemo(
    () => (project?.files ?? []).filter((file) => file.status === "ready"),
    [project],
  );
  const draft = useFilesDraft(readyFiles, {
    limit: MAX_PROJECT_FILES,
    where: "в проекте",
    attach: (files) => attachProjectFiles(projectId, files),
    remove: (file) => deleteProjectFile(projectId, file.id),
    reorder: (ids) => reorderProjectFiles(projectId, ids),
    onSaved: (files: ProjectFile[]) => setProject((prev) => (prev ? { ...prev, files } : prev)),
  });
  useUnsavedGuard(draft.dirty && !draft.saving);

  const ctx: RequestContext = useMemo(() => ({ newIds, threads, justAdded }), [newIds, threads, justAdded]);

  // Что открыто в панели: выбранная заявка, а пока не выбирали — самая срочная (кроме телефона:
  // там панель — шторка, и сама она не выезжает).
  const requests = project?.requests ?? [];
  const chosen = view ? (requests.find((request) => request.id === view.requestId) ?? null) : null;
  const fallback = !phone && !panelHidden && project ? firstRequest(requests, ctx) : null;
  const selected = panelHidden ? null : (chosen ?? fallback);
  const panelView: PanelView | null = selected
    ? view && view.requestId === selected.id
      ? view
      : { requestId: selected.id, tab: defaultTab(selected, ctx), companyId: null }
    : null;
  openThread.current =
    panelView && panelView.tab === "chats" && panelView.companyId !== null
      ? `${panelView.requestId}:${panelView.companyId}`
      : null;

  function select(next: PanelView) {
    setPanelHidden(false);
    setView(next);
  }

  /** Открыть заявку из списка или из шапки: на телефоне это всегда новая шторка. */
  function openPanel(next: PanelView) {
    setOpenSeq((n) => n + 1);
    select(next);
  }

  // `?offer=` из пуша о новом предложении: открыть его заявку, докрутить до карточки, подсветить.
  const [focusOffer, setFocusOffer] = useState<number | null>(null);
  useEffect(() => {
    const raw = new URLSearchParams(window.location.search).get("offer");
    if (raw && /^[1-9]\d{0,9}$/.test(raw)) setFocusOffer(Number(raw));
  }, []);
  useEffect(() => {
    if (focusOffer === null || !project) return;
    // Адрес чистим сразу: «Назад» и обновление страницы не должны подсвечивать второй раз.
    const url = new URL(window.location.href);
    if (url.searchParams.has("offer")) {
      url.searchParams.delete("offer");
      window.history.replaceState(window.history.state, "", url.pathname + url.search + url.hash);
    }
    const owner = project.requests.find((request) => request.offers.some((offer) => offer.id === focusOffer));
    // Предложения уже нет (компания отозвала): подсвечивать нечего, проект открыт как обычно.
    if (!owner) {
      setFocusOffer(null);
      return;
    }
    setPanelHidden(false);
    setView({ requestId: owner.id, tab: "offers", companyId: null });
    let clear = 0;
    let frame = 0;
    // Два кадра: панель успевает показать вкладку с карточкой.
    const outer = requestAnimationFrame(() => {
      frame = requestAnimationFrame(() => {
        const card = document.querySelector<HTMLElement>(`[data-offer-id="${focusOffer}"]`);
        if (!card) return;
        card.scrollIntoView({ block: "center", behavior: prefersReducedMotion() ? "auto" : "smooth" });
        card.setAttribute("data-offer-highlight", "");
        clear = window.setTimeout(() => {
          card.removeAttribute("data-offer-highlight");
          setFocusOffer(null);
        }, motionMs("drift") * 6);
      });
    });
    return () => {
      cancelAnimationFrame(outer);
      cancelAnimationFrame(frame);
      window.clearTimeout(clear);
    };
  }, [focusOffer, project]);

  function act(offer: Offer, action: OfferActionName) {
    void run(() => offerAction(offer.id, action));
  }

  async function finish() {
    const ok = await confirm({
      title: "Завершить подбор?",
      message:
        "Компании перестанут присылать и редактировать предложения. Заявки, предложения и материалы сохранятся. Подбор можно возобновить.",
      confirmLabel: "Завершить подбор",
      cancelLabel: "Отмена",
    });
    if (ok) void run(() => setProjectClosed(projectId, true));
  }

  async function removeProject() {
    const ok = await confirm({
      title: `Удалить проект «${project?.title}»?`,
      message: "Заявки, предложения компаний, материалы и заметка станут недоступны. Восстановить проект нельзя.",
      confirmLabel: "Удалить",
      cancelLabel: "Отмена",
      danger: true,
    });
    if (!ok) return;
    setBusy(true);
    try {
      await deleteProject(projectId);
      toast("Проект удалён", "success");
      router.replace("/expert/procurement");
    } catch (failure) {
      toast((failure as Error).message, "error");
      setBusy(false);
    }
  }

  async function proposeSplit(request: ProjectRequest) {
    setSplittingId(request.id);
    try {
      const checked = await parseText(request.text);
      if (!checked.recognized) toast("Не удалось разобрать заявку. Попробуйте ещё раз", "error");
      else if (checked.requests.length < 2) toast("В тексте найдена одна заявка", "info");
      else {
        setSplitPreview({ request, sourceText: request.text, requests: checked.requests });
        setSplitOpen(true);
      }
    } catch (failure) {
      toast((failure as Error).message, "error");
    } finally {
      setSplittingId(null);
    }
  }

  async function removeRequest(request: ProjectRequest) {
    const ok = await confirm({
      title: "Удалить заявку?",
      message: request.text,
      confirmLabel: "Удалить",
      cancelLabel: "Отмена",
      danger: true,
    });
    if (ok && (await run(() => deleteRequest(request.id)))) setView(null);
  }

  function handleMessagesRead(requestId: number, companyId: number, count: number) {
    const key = `${requestId}:${companyId}`;
    // Чтение ветки отметило сообщения на сервере: счётчик меню перечитывается всегда.
    announceProcurementRead();
    setThreads((prev) => {
      const item = prev.get(key);
      if (!item || (item.unread_count === 0 && item.messages_count === count)) return prev;
      const next = new Map(prev);
      next.set(key, { ...item, unread_count: 0, messages_count: count });
      return next;
    });
  }

  function handleMessageSent(msg: ProcurementMessage) {
    const key = `${msg.request_id}:${msg.company_id}`;
    const request = project?.requests.find((item) => item.id === msg.request_id);
    const entry = request ? chatEntries(request, threads).find((item) => item.companyId === msg.company_id) : null;
    setThreads((prev) => {
      const next = new Map(prev);
      const existing = next.get(key);
      next.set(key, {
        request_id: msg.request_id,
        company_id: msg.company_id,
        company_name: existing?.company_name ?? entry?.name ?? "Компания",
        company_logo_url: existing?.company_logo_url ?? entry?.logoUrl ?? null,
        messages_count: (existing?.messages_count ?? 0) + 1,
        unread_count: 0,
        last_message_text: msg.text,
        last_sender_role: msg.sender_role,
        last_message_at: msg.created_at,
      });
      return next;
    });
  }

  if (!project) {
    return (
      <PageColumn width="wide">
        <BackLink href="/expert/procurement">Все проекты</BackLink>
        {error?.status === 404 ? (
          <EmptyCard title="Проект не найден" />
        ) : error ? (
          <ErrorCard text={error.message} onRetry={() => void load()} />
        ) : (
          <RowsSkeleton />
        )}
      </PageColumn>
    );
  }

  const shown = visibleRequests(project.requests);
  const counted = project.requests.filter((request) => !request.is_replaced);
  const withOffers = counted.filter((request) => request.offers_count > 0).length;
  const progress = counted.length > 0 ? Math.min(100, Math.round((withOffers / counted.length) * 100)) : 0;
  const chosenCount = counted.reduce(
    (sum, request) => sum + request.offers.filter((offer) => offer.status === "accepted").length,
    0,
  );
  const rows = shown.map((request) => ({ request, info: rowInfo(request, ctx) }));
  const freshTotal = rows.reduce((sum, row) => sum + row.info.fresh, 0);
  const unreadTotal = rows.reduce((sum, row) => sum + row.info.unread, 0);
  const noCompanies = rows.filter((row) => row.info.status === "Нет компаний");
  const needCategory = rows.filter((row) => row.info.status === "Нужна категория");

  const meta = [
    project.city_name,
    project.budget_kopecks ? `бюджет ${money(project.budget_kopecks)}` : null,
    project.deadline ? `до ${deadlineLabel(project.deadline, new Date().getFullYear())}` : null,
  ].filter(Boolean);

  const panelRequest = panelView ? (project.requests.find((request) => request.id === panelView.requestId) ?? null) : null;
  const compareRequest = compareId ? (project.requests.find((request) => request.id === compareId) ?? null) : null;

  const panel =
    panelRequest && panelView ? (
      <RequestPanel
        key={phone ? `sheet-${panelRequest.id}-${openSeq}` : "panel"}
        request={panelRequest}
        view={panelView}
        phone={phone}
        editable={active}
        threads={threads}
        newIds={newIds}
        busy={busy || splittingId !== null}
        splitting={splittingId === panelRequest.id}
        actions={{
          onText: async (text) => {
            const ok = await run(() => updateRequest(panelRequest.id, { text }));
            if (ok) toast("Текст заявки сохранён", "success");
            return ok;
          },
          onCategory: () => {
            setCategoryFor(panelRequest);
            setCategoryOpen(true);
          },
          onSplit: () => void proposeSplit(panelRequest),
          onCompare: () => setCompareId(panelRequest.id),
          onClose: () => void run(() => updateRequest(panelRequest.id, { closed: true })),
          onReopen: () => void run(() => updateRequest(panelRequest.id, { closed: false })),
          onRemove: () => void removeRequest(panelRequest),
        }}
        onView={select}
        onClose={() => {
          setView(null);
          if (!phone) setPanelHidden(true);
        }}
        onAct={act}
        onHistory={setHistory}
        onMessagesRead={handleMessagesRead}
        onMessageSent={handleMessageSent}
      />
    ) : null;

  function jump(request: ProjectRequest | undefined, tab: PanelView["tab"]) {
    if (request) openPanel({ requestId: request.id, tab, companyId: null });
  }

  return (
    <PageColumn width="wide" className="min-w-0">
      <BackLink href="/expert/procurement">Все проекты</BackLink>

      <header className="flex min-w-0 flex-col gap-[18px] rounded-2xl border border-[#E6E8EE] bg-white p-4 sm:p-6">
        <div className="flex min-w-0 flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2 text-[13px] text-[#5E6577]">
              <ProcPill tone={active ? "green" : "gray"}>{active ? "Открыт" : "Завершён"}</ProcPill>
              {meta.join(" · ")}
            </div>
            <h1 className="mt-2 min-w-0 text-[22px] font-bold leading-tight tracking-[-0.02em] text-[#141821] sm:text-[28px]">
              {active ? (
                <InlineText
                  value={project.title}
                  onSave={(title) => run(() => updateProject(projectId, { title }))}
                  ariaLabel="Название проекта"
                  maxLength={120}
                  disabled={busy}
                  textClassName="text-inherit font-bold"
                />
              ) : (
                <span className="break-words">{project.title}</span>
              )}
            </h1>
          </div>
          <div className="flex shrink-0 flex-wrap items-start gap-2 max-sm:[&>button:not([aria-haspopup])]:flex-1">
            <button
              type="button"
              onClick={() => setParamsOpen(true)}
              className="inline-flex h-11 pointer-fine:h-10 items-center justify-center gap-1.5 whitespace-nowrap rounded-[10px] border border-[#D5D9E2] bg-white px-3.5 text-sm font-medium text-[#141821] transition-colors md:hover:bg-[#F4F5F8]"
            >
              <Icon name="tune" className="text-base" />
              Параметры проекта
            </button>
            {active ? (
              <button
                type="button"
                onClick={() => void finish()}
                disabled={busy}
                className="inline-flex h-11 pointer-fine:h-10 items-center justify-center whitespace-nowrap rounded-[10px] bg-[#141821] px-3.5 text-sm font-semibold text-white transition-colors disabled:opacity-50 md:hover:bg-[#2A303C]"
              >
                Завершить подбор
              </button>
            ) : (
              <button
                type="button"
                onClick={() => void run(() => setProjectClosed(projectId, false))}
                disabled={busy}
                className="inline-flex h-11 pointer-fine:h-10 items-center justify-center whitespace-nowrap rounded-[10px] bg-[#141821] px-3.5 text-sm font-semibold text-white transition-colors disabled:opacity-50 md:hover:bg-[#2A303C]"
              >
                Возобновить подбор
              </button>
            )}
            <RowMenu
              label="Ещё действия с проектом"
              disabled={busy}
              items={[{ label: "Удалить проект", danger: true, onClick: () => void removeProject() }]}
            />
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-x-6 gap-y-3 border-t border-[#EEF0F3] pt-4">
          <div className="min-w-0 flex-[1_1_280px]">
            <div className="mb-1.5 flex justify-between gap-3 text-[13px] text-[#5E6577]">
              <span>
                Предложения есть по{" "}
                <b className="text-[#141821]">
                  {withOffers} из {plural(counted.length, "заявки", "заявок", "заявок")}
                </b>
              </span>
              <span>
                выбрано <b className="text-[#141821]">{chosenCount}</b>
              </span>
            </div>
            <div aria-hidden className="h-1.5 overflow-hidden rounded-full bg-[#ECEEF2]">
              <div
                className="h-full rounded-full bg-[#0B63E5] transition-[width] duration-base ease-out"
                style={{ width: `${progress}%` }}
              />
            </div>
          </div>
          {freshTotal || unreadTotal || noCompanies.length || needCategory.length ? (
            <div className="flex flex-wrap gap-2">
              {freshTotal > 0 ? (
                <AttentionChip
                  tone="blue"
                  onClick={() => jump(rows.find((row) => row.info.fresh > 0)?.request, "offers")}
                >
                  {plural(freshTotal, "новое предложение", "новых предложения", "новых предложений")}
                </AttentionChip>
              ) : null}
              {unreadTotal > 0 ? (
                <AttentionChip
                  tone="blue"
                  onClick={() => jump(rows.find((row) => row.info.unread > 0)?.request, "chats")}
                >
                  {plural(unreadTotal, "новое сообщение", "новых сообщения", "новых сообщений")}
                </AttentionChip>
              ) : null}
              {needCategory.length > 0 ? (
                <AttentionChip tone="warn" onClick={() => jump(needCategory[0].request, "offers")}>
                  {plural(needCategory.length, "заявка", "заявки", "заявок")} без категории
                </AttentionChip>
              ) : null}
              {noCompanies.length > 0 ? (
                <AttentionChip tone="warn" onClick={() => jump(noCompanies[0].request, "offers")}>
                  {plural(noCompanies.length, "заявка", "заявки", "заявок")} без компаний
                </AttentionChip>
              ) : null}
            </div>
          ) : null}
        </div>
      </header>

      <div
        className={`grid min-w-0 items-start gap-5 ${
          panel && !phone ? "lg:grid-cols-[minmax(0,1fr)_minmax(360px,420px)]" : ""
        }`}
      >
        <section aria-labelledby="project-requests" className="flex min-w-0 flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 id="project-requests" className="text-xl font-bold text-[#141821]">
              Заявки <span className="font-medium tabular-nums text-[#7A8193]">{counted.length}</span>
            </h2>
            {active && !composing ? (
              <button
                type="button"
                onClick={() => setComposing(true)}
                disabled={busy}
                className="inline-flex h-11 pointer-fine:h-9 items-center gap-1.5 rounded-[10px] border border-[#D5D9E2] bg-white px-3 text-[13px] font-medium text-[#141821] transition-colors disabled:opacity-50 md:hover:bg-[#F4F5F8]"
              >
                <Icon name="add" className="text-base" />
                Добавить заявку
              </button>
            ) : null}
          </div>

          {composing && active ? (
            <RequestComposer
              project={project}
              cityName={project.city_name}
              busy={busy}
              run={run}
              onCancel={() => setComposing(false)}
              onCreated={(ids) => {
                setComposing(false);
                setJustAdded(new Set(ids));
                toast(
                  ids.length > 1 ? "Заявки добавлены и отправлены компаниям" : "Заявка добавлена и отправлена компаниям",
                  "success",
                );
              }}
            />
          ) : null}

          {shown.length === 0 ? (
            <EmptyCard title="В проекте пока нет заявок" />
          ) : (
            <RequestGroups
              requests={project.requests}
              ctx={ctx}
              selectedId={selected?.id ?? null}
              onSelect={(request) =>
                openPanel({ requestId: request.id, tab: defaultTab(request, ctx), companyId: null })
              }
            />
          )}
        </section>

        {phone ? panel : panel ? <aside className="min-w-0 lg:sticky lg:top-6">{panel}</aside> : null}
      </div>

      <ProjectParamsSheet
        open={paramsOpen}
        project={project}
        editable={active}
        files={draft}
        run={run}
        onClose={() => setParamsOpen(false)}
      />
      <OfferHistorySheet offer={history} open={history !== null} onClose={() => setHistory(null)} />
      <CompareOffersSheet
        request={compareRequest}
        open={compareRequest !== null}
        editable={active}
        busy={busy}
        onClose={() => setCompareId(null)}
        onAsk={(offer) => {
          if (!compareRequest) return;
          setCompareId(null);
          select({ requestId: compareRequest.id, tab: "chats", companyId: offer.company.id });
        }}
        onAct={act}
      />
      <SplitRequestSheet
        preview={splitPreview}
        open={splitOpen}
        busy={busy}
        run={run}
        onClose={() => setSplitOpen(false)}
      />
      <CategorySheet
        open={categoryOpen}
        onClose={() => setCategoryOpen(false)}
        selectedId={categoryFor?.category_id ?? null}
        subtitle={categoryFor?.text}
        busy={busy}
        onPick={(category) => {
          if (!categoryFor) return;
          if (category.id === categoryFor.category_id) return setCategoryOpen(false);
          void run(() => updateRequest(categoryFor.id, { category_id: category.id })).then((ok) => {
            if (ok) setCategoryOpen(false);
          });
        }}
      />
    </PageColumn>
  );
}

/** Вкладка, с которой открывается заявка: непрочитанный вопрос без новых предложений — чаты. */
function defaultTab(request: ProjectRequest, ctx: RequestContext): PanelView["tab"] {
  const info = rowInfo(request, ctx);
  return info.unread > 0 && info.fresh === 0 ? "chats" : "offers";
}

function AttentionChip({
  tone,
  onClick,
  children,
}: {
  tone: "blue" | "warn";
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`inline-flex h-8 items-center gap-1.5 rounded-full px-3 text-[13px] font-semibold transition-colors ${
        tone === "blue"
          ? "bg-[#EAF2FE] text-[#0B3F94] md:hover:bg-[#DCEAFE]"
          : "bg-[#FFF3E6] text-[#8A3A08] md:hover:bg-[#FFE9D2]"
      }`}
    >
      <span className={`size-[7px] rounded-full ${tone === "blue" ? "bg-[#0B63E5]" : "bg-[#E06A12]"}`} />
      {children}
    </button>
  );
}
