"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { PageColumn } from "@/components/cabinet/PageColumn";
import { SaveBar } from "@/components/cabinet/SaveBar";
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
  loadProject,
  loadProjectThreads,
  offerAction,
  ProcurementError,
  reorderProjectFiles,
  setProjectClosed,
  updateProject,
  type Offer,
  type ProcurementMessage,
  type ProcurementThreadSummary,
  type ProjectFile,
  type ProjectResponse,
} from "@/lib/procurement";
import {
  collectNew,
  deadlineLabel,
  MAX_PROJECT_FILES,
} from "@/lib/procurement-logic";
import { money, plural } from "@/lib/format";
import { motionMs, prefersReducedMotion } from "@/lib/motion";

import { InlineText } from "./InlineText";
import { inboxThreads, MessagesInbox, type InboxThread } from "./MessagesInbox";
import { useFilesDraft } from "./MaterialsBlock";
import {
  OfferDiscussionPanel,
  type ActivePanelTarget,
  type PanelTab,
} from "./OfferDiscussionPanel";
import type { OfferActionName, OfferEntry } from "./OffersBlock";
import { ProjectAbout } from "./ProjectAbout";
import { RequestsBlock, type RunAction } from "./RequestsBlock";
import {
  BackLink,
  BTN_LINE,
  EmptyCard,
  ErrorCard,
  ProcPill,
  RowsSkeleton,
} from "./ui";
import { usePendingPoll, useProcurementSignals } from "./useProcurementSignals";

/**
 * Предложения и заявки проекта с обновлением по сигналам отдельных заявок.
 *
 * Открытие гасит «новые» на сервере, поэтому пометки держит экран (`collectNew`),
 * а бейдж меню перечитывается.
 */
export function ProjectClient({ projectId }: { projectId: number }) {
  const [project, setProject] = useState<ProjectResponse | null>(null);
  const [threads, setThreads] = useState<Map<string, ProcurementThreadSummary>>(
    () => new Map(),
  );
  const [activePanel, setActivePanel] = useState<ActivePanelTarget | null>(null);
  // Тот же признак, что у самой панели: решают они вместе, где ей быть — колонкой или шторкой.
  const phone = usePhone({ clientOnly: true });
  // Ветка, открытая в панели прямо сейчас. Сводка проекта, перечитанная по сигналу, ещё
  // считает новое сообщение в ней непрочитанным: панель прочтёт его через миг, а кнопка
  // «1 новое сообщение» у заявки и строка ящика успевали мигнуть. Открытая ветка — прочитанная.
  const openThread = useRef<string | null>(null);
  openThread.current = activePanel ? `${activePanel.requestId}:${activePanel.companyId}` : null;
  const [error, setError] = useState<ProcurementError | null>(null);
  const [newIds, setNewIds] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const counter = useRef(0);
  const router = useRouter();
  const confirm = useConfirm();
  const toast = useToast();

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

  // `?offer=` из пуша о новом предложении или из плашки: докрутить до карточки и подсветить.
  const [focusOffer, setFocusOffer] = useState<number | null>(null);
  useEffect(() => {
    const raw = new URLSearchParams(window.location.search).get("offer");
    if (raw && /^[1-9]\d{0,9}$/.test(raw)) setFocusOffer(Number(raw));
  }, []);
  const offerLoaded = Boolean(
    focusOffer !== null && project?.requests.some((r) => r.offers.some((o) => o.id === focusOffer)),
  );
  useEffect(() => {
    if (focusOffer === null || !project) return;
    // Адрес чистим сразу: «Назад» и обновление страницы не должны подсвечивать второй раз.
    const url = new URL(window.location.href);
    if (url.searchParams.has("offer")) {
      url.searchParams.delete("offer");
      window.history.replaceState(window.history.state, "", url.pathname + url.search + url.hash);
    }
    // Предложения уже нет (компания отозвала): подсвечивать нечего, проект открыт как обычно.
    if (!offerLoaded) {
      setFocusOffer(null);
      return;
    }
    let clear = 0;
    // Кадр, чтобы `RequestsBlock` успел развернуть группу и показать карточку.
    const frame = requestAnimationFrame(() => {
      const card = document.querySelector<HTMLElement>(`[data-offer-id="${focusOffer}"]`);
      if (!card) return;
      card.scrollIntoView({ block: "center", behavior: prefersReducedMotion() ? "auto" : "smooth" });
      card.setAttribute("data-offer-highlight", "");
      // Рамка держится чуть дольше кольца: глаз успевает найти карточку и после прокрутки.
      clear = window.setTimeout(() => {
        card.removeAttribute("data-offer-highlight");
        setFocusOffer(null);
      }, motionMs("drift") * 6);
    });
    return () => {
      cancelAnimationFrame(frame);
      window.clearTimeout(clear);
    };
  }, [focusOffer, offerLoaded, project]);

  useProcurementSignals((id) => {
    if (id === null || project?.requests.some((request) => request.id === id)) void load();
  });

  const active = project?.status === "active";
  usePendingPoll(
    Boolean(
      active &&
      project?.requests.some(
        (item) => !item.is_closed && item.category_source === "pending",
      ),
    ),
    () => void load(),
  );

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
    onSaved: (files: ProjectFile[]) =>
      setProject((prev) => (prev ? { ...prev, files } : prev)),
  });
  useUnsavedGuard(draft.dirty && !draft.saving);

  async function saveFiles() {
    if (await draft.save()) toast("Сохранено", "success");
  }

  function act(offer: Offer, action: OfferActionName): Promise<boolean> {
    return run(() => offerAction(offer.id, action));
  }

  async function close() {
    const ok = await confirm({
      title: "Завершить подбор?",
      message:
        "Компании перестанут присылать и редактировать предложения. Заявки, предложения и материалы сохранятся. Подбор можно возобновить.",
      confirmLabel: "Завершить подбор",
      cancelLabel: "Отмена",
    });
    if (ok) void run(() => setProjectClosed(projectId, true));
  }

  async function remove() {
    const ok = await confirm({
      title: `Удалить проект «${project?.title}»?`,
      message:
        "Заявки, предложения компаний, материалы и заметка станут недоступны. Восстановить проект нельзя.",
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

  const syncedActivePanel = useMemo(() => {
    if (!activePanel || !project) return null;
    const req = project.requests.find((r) => r.id === activePanel.requestId);
    const liveOffer =
      activePanel.offer && req
        ? (req.offers.find((o) => o.id === activePanel.offer?.id) ?? activePanel.offer)
        : activePanel.offer;
    return {
      ...activePanel,
      offer: liveOffer,
      closed: !active || Boolean(req?.is_closed || req?.is_replaced),
    };
  }, [activePanel, project, active]);

  if (!project) {
    return (
      <PageColumn width="wide">
        <BackLink href="/expert/procurement">Проекты</BackLink>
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

  const coverImage = readyFiles.find((file) => file.kind === "image") ?? null;
  const activeRequests = project.requests.filter((request) => !request.is_replaced);
  const requestsWithOffers = activeRequests.filter((request) => request.offers_count > 0).length;
  const progressPct =
    activeRequests.length > 0
      ? Math.min(100, Math.round((requestsWithOffers / activeRequests.length) * 100))
      : 0;
  const liveOffers = activeRequests.flatMap((request) =>
    request.offers.filter((offer) => offer.status !== "rejected"),
  );
  const changedOffers = liveOffers.filter((offer) => offer.is_changed).length;
  const selectedOffers = liveOffers.filter((offer) => offer.status === "accepted");
  // Сумма выбранного — только если у каждой выбранной позиции есть цена: «от» и «по запросу» в
  // сумме дали бы число, которого никто не называл.
  const selectedItems = selectedOffers.flatMap((offer) => offer.items);
  const selectedSum = selectedItems.every((item) => (item.final_price_kopecks ?? item.price_kopecks) !== null && !item.price_from)
    ? selectedItems.reduce((sum, item) => sum + (item.final_price_kopecks ?? item.price_kopecks ?? 0), 0)
    : null;
  // «Ждут ответа»: ветки, где последней написала компания. Не то же, что непрочитанные:
  // прочитанный, но не отвеченный вопрос тоже ждёт дизайнера.
  const waitingReplies = [...threads.values()].filter((thread) => thread.last_sender_role === "company").length;
  const unreadMessages = [...threads.values()].reduce((sum, thread) => sum + thread.unread_count, 0);
  const inbox = inboxThreads(threads, project.requests, active);

  function openOfferPanel(entry: OfferEntry, tab: PanelTab) {
    const reqIndex = project?.requests.findIndex((r) => r.id === entry.requestId) ?? 0;
    setActivePanel({
      requestId: entry.requestId,
      requestNum: reqIndex >= 0 ? reqIndex + 1 : 1,
      requestText: entry.requestText,
      companyId: entry.offer.company.id,
      companyName: entry.offer.company.name,
      companyLogoUrl: entry.offer.company.logo_url,
      offer: entry.offer,
      closed: !active || entry.closed,
      tab,
    });
  }

  function openQuestionPanel(thread: ProcurementThreadSummary, requestNum: number, requestText: string, closed: boolean) {
    setActivePanel({
      requestId: thread.request_id,
      requestNum,
      requestText,
      companyId: thread.company_id,
      companyName: thread.company_name,
      companyLogoUrl: thread.company_logo_url,
      offer: null,
      closed: !active || closed,
      tab: "chat",
    });
  }

  function openInboxThread(item: InboxThread) {
    const { thread } = item;
    const request = project?.requests.find((r) => r.id === thread.request_id);
    const offer = request?.offers.find((o) => o.company.id === thread.company_id) ?? null;
    if (offer && request) {
      openOfferPanel(
        {
          offer,
          requestId: request.id,
          requestText: request.text,
          closed: item.closed,
          budget: request.budget_kopecks,
        },
        "chat",
      );
      return;
    }
    openQuestionPanel(thread, item.requestNum, item.requestText, item.closed);
  }

  function handleMessagesRead(requestId: number, companyId: number, count: number) {
    const key = `${requestId}:${companyId}`;
    // Чтение ветки отметило сообщения на сервере: счётчик меню перечитывается. Всегда, а не
    // по `unread_count`: у открытой ветки он уже обнулён здесь (`openThread`), а на сервере
    // сообщение стало прочитанным только сейчас.
    announceProcurementRead();
    setThreads((prev) => {
      const item = prev.get(key);
      if (!item || (item.unread_count === 0 && item.messages_count === count)) {
        return prev;
      }
      const next = new Map(prev);
      next.set(key, { ...item, unread_count: 0, messages_count: count });
      return next;
    });
  }

  function handleMessageSent(msg: ProcurementMessage) {
    const key = `${msg.request_id}:${msg.company_id}`;
    setThreads((prev) => {
      const next = new Map(prev);
      const existing = next.get(key);
      next.set(key, {
        request_id: msg.request_id,
        company_id: msg.company_id,
        company_name: existing?.company_name ?? activePanel?.companyName ?? "Компания",
        company_logo_url: existing?.company_logo_url ?? activePanel?.companyLogoUrl ?? null,
        messages_count: (existing?.messages_count ?? 0) + 1,
        unread_count: 0,
        last_message_text: msg.text,
        last_sender_role: msg.sender_role,
        last_message_at: msg.created_at,
      });
      return next;
    });
  }

  const headerMeta = [
    project.city_name,
    project.budget_kopecks ? `бюджет ${money(project.budget_kopecks)}` : null,
    project.deadline
      ? `срок ${deadlineLabel(project.deadline, new Date().getFullYear())}`
      : null,
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <PageColumn width="wide" className="min-w-0">
      <BackLink href="/expert/procurement">Все проекты</BackLink>

      <header className="relative z-20 flex min-w-0 flex-col gap-4 rounded-[24px] border border-[#D3E3FA] bg-[radial-gradient(120%_160%_at_0%_0%,#E6F0FE_0%,#F4F8FE_55%,#FFFFFF_100%)] p-4 sm:px-6 sm:py-[22px]">
        <div className="flex min-w-0 flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
          <div className="flex min-w-0 flex-1 items-start gap-3.5">
            {coverImage ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img
                src={coverImage.thumbnail_url ?? coverImage.url}
                alt=""
                loading="lazy"
                className="hidden size-[72px] shrink-0 rounded-[16px] bg-white object-cover shadow-xs sm:block"
              />
            ) : null}
            <div className="min-w-0 flex-1">
              <div className="mb-1.5 flex flex-wrap items-center gap-2">
                <ProcPill tone={active ? "green" : "gray"}>
                  {active ? "Открыт" : "Завершён"}
                </ProcPill>
                {headerMeta ? (
                  <span className="text-xs font-medium text-[#4B5563]">
                    {headerMeta}
                  </span>
                ) : null}
              </div>
              <h1 className="min-w-0 text-[22px] font-extrabold leading-[1.15] tracking-[-0.02em] text-[#14171F] sm:text-[32px]">
                {active ? (
                  <InlineText
                    value={project.title}
                    onSave={(title) =>
                      run(() => updateProject(projectId, { title }))
                    }
                    ariaLabel="Название проекта"
                    maxLength={120}
                    disabled={busy}
                    textClassName="text-inherit font-extrabold"
                  />
                ) : (
                  <span className="break-words">
                    {project.title}
                  </span>
                )}
              </h1>
            </div>
          </div>

          {/* Ниже `lg` кнопки — своим рядом под названием: рядом с ним они сжимали заголовок
              и его карандаш «Изменить» до 16px. На телефоне делят ряд поровну. */}
          <div className="flex w-full shrink-0 flex-wrap items-center gap-2 lg:w-auto lg:justify-end lg:self-start max-sm:[&>button]:flex-1">
            {/* На телефоне предложение и обсуждение — шторка поверх страницы, и возвращаться к
                деталям не из чего: кнопка лишь появлялась в шапке и двигала страницу под шторкой. */}
            {syncedActivePanel && !phone ? (
              <button
                type="button"
                onClick={() => setActivePanel(null)}
                className={BTN_LINE}
              >
                <Icon name="description" className="text-base" />
                Детали проекта
              </button>
            ) : null}
            {active ? (
              <button
                type="button"
                onClick={() => void close()}
                disabled={busy}
                className={BTN_LINE}
              >
                Завершить подбор
              </button>
            ) : (
              <button
                type="button"
                onClick={() =>
                  void run(() => setProjectClosed(projectId, false))
                }
                disabled={busy}
                className={BTN_LINE}
              >
                Возобновить подбор
              </button>
            )}

            <button
              type="button"
              onClick={() => void remove()}
              disabled={busy}
              aria-label="Удалить проект"
              className="inline-flex min-h-11 items-center justify-center gap-1.5 whitespace-nowrap rounded-[12px] border border-[#F3C9C5] bg-white px-3.5 text-sm font-bold text-[#B42318] transition-[background-color,scale] duration-fast ease-out hover:bg-[#FDECEB] active:scale-[0.97] disabled:opacity-50 pointer-fine:min-h-10"
            >
              <Icon name="delete" className="text-base" />
              <span className="sm:hidden">Удалить</span>
              <span className="max-sm:hidden">Удалить проект</span>
            </button>
          </div>
        </div>

        <dl className="m-0 grid min-w-0 grid-cols-2 gap-2.5 sm:grid-cols-4">
          <HeaderStat
            label="Заявки с предложениями"
            value={
              <>
                {requestsWithOffers}{" "}
                <span className="text-base font-bold text-[#6B7280]">из {activeRequests.length}</span>
              </>
            }
          >
            <div aria-hidden className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-[#E5ECF7]">
              <div
                className="h-full rounded-full bg-[#0B63E5] transition-[width] duration-base ease-out"
                style={{ width: `${progressPct}%` }}
              />
            </div>
          </HeaderStat>

          <HeaderStat label="Предложения" value={liveOffers.length}>
            <span className="truncate text-xs text-[#4B5563]">
              {project.new_offers_count > 0 || changedOffers > 0 ? (
                <>
                  {project.new_offers_count > 0 ? (
                    <span className="font-semibold text-[#0B63E5]">
                      {plural(project.new_offers_count, "новое", "новых", "новых")}
                    </span>
                  ) : null}
                  {project.new_offers_count > 0 && changedOffers > 0 ? " · " : null}
                  {changedOffers > 0 ? plural(changedOffers, "изменено", "изменены", "изменены") : null}
                </>
              ) : liveOffers.length > 0 ? (
                "все просмотрены"
              ) : (
                "пока нет"
              )}
            </span>
          </HeaderStat>

          <HeaderStat label="Выбрано" value={selectedOffers.length}>
            <span
              className={`truncate text-xs ${selectedOffers.length > 0 ? "font-semibold text-[#17733A]" : "text-[#4B5563]"}`}
            >
              {selectedOffers.length === 0
                ? "пока никого"
                : selectedSum !== null
                  ? `на ${money(selectedSum)}`
                  : "контакты переданы"}
            </span>
          </HeaderStat>

          <HeaderStat label="Ждут ответа" value={waitingReplies}>
            <span
              className={`truncate text-xs ${unreadMessages > 0 ? "font-semibold text-[#0B63E5]" : "text-[#4B5563]"}`}
            >
              {unreadMessages > 0
                ? plural(unreadMessages, "новое сообщение", "новых сообщения", "новых сообщений")
                : waitingReplies > 0
                  ? "вопросы в «Сообщениях»"
                  : "вопросов нет"}
            </span>
          </HeaderStat>
        </dl>
      </header>

      <div
        className={`grid min-w-0 items-start gap-5 ${
          syncedActivePanel
            ? "lg:grid-cols-[minmax(0,1fr)_360px] xl:grid-cols-[minmax(0,1fr)_390px]"
            : "lg:grid-cols-[minmax(0,1fr)_260px] xl:grid-cols-[minmax(0,1fr)_280px]"
        } xl:gap-6`}
      >
        <div className="flex min-w-0 flex-col gap-6">
          <MessagesInbox
            items={inbox}
            activeKey={
              syncedActivePanel
                ? `${syncedActivePanel.requestId}:${syncedActivePanel.companyId}`
                : null
            }
            onOpen={openInboxThread}
          />
          <RequestsBlock
            project={project}
            editable={active}
            newIds={newIds}
            busy={busy}
            run={run}
            onAct={act}
            threads={threads}
            activeOfferId={syncedActivePanel?.offer?.id ?? null}
            onOpenOfferPanel={openOfferPanel}
            onOpenQuestionPanel={openQuestionPanel}
            focusOfferId={focusOffer}
          />
        </div>
        <aside
          aria-label={syncedActivePanel ? "Предложение и обсуждение" : "Детали проекта"}
          className="min-w-0 lg:sticky lg:top-6"
        >
          {/* На телефоне панель — шторка (`fixed`), и детали проекта остаются на месте под ней:
              подмена блока меняла высоту страницы, и та прыгала на открытии и закрытии чата. */}
          {phone ? <ProjectAbout project={project} editable={active} run={run} files={draft} /> : null}
          {syncedActivePanel ? (
            <OfferDiscussionPanel
              target={syncedActivePanel}
              liveCount={
                threads.get(`${syncedActivePanel.requestId}:${syncedActivePanel.companyId}`)
                  ?.messages_count ?? 0
              }
              onClose={() => setActivePanel(null)}
              onTabChange={(tab) =>
                setActivePanel((prev) => (prev ? { ...prev, tab } : prev))
              }
              onAct={(offer, action) => void act(offer, action)}
              onMessagesRead={handleMessagesRead}
              onMessageSent={handleMessageSent}
              busy={busy}
            />
          ) : phone ? null : (
            <ProjectAbout project={project} editable={active} run={run} files={draft} />
          )}
        </aside>
      </div>

      <SaveBar dirty={draft.dirty} saving={draft.saving} onSave={() => void saveFiles()} onCancel={draft.reset} />
    </PageColumn>
  );
}

/** Плитка цифры в шапке проекта: подпись, крупное число и строка под ним. */
function HeaderStat({
  label,
  value,
  children,
}: {
  label: string;
  value: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <div className="flex min-w-0 flex-col gap-1 rounded-[16px] border border-[#DCE7F7] bg-white/85 px-3.5 py-3">
      <dt className="text-xs font-medium leading-snug text-[#4B5563]">{label}</dt>
      <dd className="m-0 text-xl font-extrabold leading-tight tabular-nums text-[#14171F] sm:text-2xl">
        {value}
      </dd>
      {children}
    </div>
  );
}
