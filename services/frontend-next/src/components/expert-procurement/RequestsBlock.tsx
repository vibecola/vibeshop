"use client";

import { useEffect, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { tablistKeyDown } from "@/components/cabinet/tablist";
import { useAutoGrow } from "@/components/cabinet/useAutoGrow";
import { Icon } from "@/components/icons";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import { plural, pluralWord } from "@/lib/format";
import {
  addRequests,
  deleteRequest,
  parseText,
  splitRequest,
  updateRequest,
  type Offer,
  type ProcurementThreadSummary,
  type ProjectRequest,
  type ParsedRequest,
  type ProjectResponse,
} from "@/lib/procurement";
import {
  draftsFromParse,
  PARSE_TEXT_MAX,
  REQUEST_TEXT_MAX,
  requestInputs,
  requestsRefusal,
  uncategorized,
  requestState,
  sortOffers,
  sortRequests,
  type DraftRequest,
} from "@/lib/procurement-logic";

import { CategorySheet } from "./CategoryPicker";
import { InlineText } from "./InlineText";
import {
  CompanyOffersList,
  groupOffersByCompany,
  OffersGrid,
  type OfferActionName,
  type OfferEntry,
} from "./OffersBlock";
import type { PanelTab } from "./OfferDiscussionPanel";
import { OfferHistorySheet } from "./OfferHistorySheet";
import { CategoryChip, DraftRequests, useDraftSplit, useRequestReview } from "./RequestBits";
import {
  BTN_LINE,
  BTN_LINK,
  BTN_PRIMARY,
  EmptyCard,
  INPUT,
  ProcPill,
  requestBadgeTone,
} from "./ui";
import {
  deadlineLabel,
  discountText,
  itemPriceText,
  offerTermsText,
  rewardText,
} from "@/lib/procurement-logic";
import { money } from "@/lib/format";

type View = "requests" | "companies";

/** Запрос, меняющий проект: родитель применяет ответ и показывает отказ сервера. */
export type RunAction = (
  action: () => Promise<ProjectResponse>,
) => Promise<boolean>;

/** Единый блок заявок проекта и предложений по ним. */
export function RequestsBlock({
  project,
  editable,
  newIds,
  busy,
  run,
  onAct,
  threads,
  activeOfferId,
  onOpenOfferPanel,
  onOpenQuestionPanel,
  focusOfferId = null,
}: {
  project: ProjectResponse;
  /** Проект открыт: заявки можно править, закрывать и добавлять. */
  editable: boolean;
  newIds: Set<number>;
  busy: boolean;
  run: RunAction;
  onAct: (offer: Offer, action: OfferActionName) => Promise<boolean> | void;
  threads?: Map<string, ProcurementThreadSummary>;
  activeOfferId?: number | null;
  onOpenOfferPanel?: (entry: OfferEntry, tab: PanelTab) => void;
  onOpenQuestionPanel?: (
    thread: ProcurementThreadSummary,
    requestNum: number,
    requestText: string,
    closed: boolean,
  ) => void;
  /** Предложение, к которому привёл пуш или плашка; `null` — никакого. */
  focusOfferId?: number | null;
}) {
  const requests = sortRequests(
    project.requests.filter((request) => !request.is_replaced || request.offers.length > 0),
  );
  const [view, setView] = useState<View>("requests");
  const [history, setHistory] = useState<Offer | null>(null);
  const [collapsed, setCollapsed] = useState<Set<string>>(() => new Set());
  const [expandedLists, setExpandedLists] = useState<Set<string>>(() => new Set());
  // Предмет окна держится до конца его ухода, поэтому «открыто» отдельно.
  const [picked, setPicked] = useState<ProjectRequest | null>(null);
  const [pickOpen, setPickOpen] = useState(false);
  const [acceptedPrompt, setAcceptedPrompt] = useState<{
    offer: Offer;
    requestId: number;
    requestText: string;
  } | null>(null);
  const [acceptedPromptOpen, setAcceptedPromptOpen] = useState(false);
  const confirm = useConfirm();
  const toast = useToast();
  const [splitPreview, setSplitPreview] = useState<SplitPreview | null>(null);
  const [splitOpen, setSplitOpen] = useState(false);
  const [splittingId, setSplittingId] = useState<number | null>(null);
  const [compareRequest, setCompareRequest] = useState<ProjectRequest | null>(null);

  // Предложение, к которому ведёт пуш (`?offer=`): его карточка обязана быть в разметке —
  // вид «По заявкам», группа развёрнута, «Показать все» нажато. Прокрутку и подсветку
  // делает экран проекта, когда карточка уже на месте.
  useEffect(() => {
    if (focusOfferId === null) return;
    const owner = project.requests.find((request) => request.offers.some((offer) => offer.id === focusOfferId));
    if (!owner) return;
    const key = `requests:${owner.id}`;
    setView("requests");
    setCollapsed((prev) => {
      if (!prev.has(key)) return prev;
      const next = new Set(prev);
      next.delete(key);
      return next;
    });
    setExpandedLists((prev) => (prev.has(key) ? prev : new Set(prev).add(key)));
  }, [focusOfferId, project.requests]);

  async function handleOfferAct(
    offer: Offer,
    action: OfferActionName,
    entry: OfferEntry,
  ) {
    await onAct(offer, action);
    void entry;
  }

  const companyGroups = groupOffersByCompany(project, newIds);
  const activeGroupKeys =
    view === "requests"
      ? requests.filter((request) => request.offers.length > 0).map((request) => `requests:${request.id}`)
      : companyGroups.map((group) => `companies:${group.id}`);
  const allCollapsed =
    activeGroupKeys.length > 0 && activeGroupKeys.every((key) => collapsed.has(key));

  function toggleGroup(key: string) {
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  function toggleAllGroups() {
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (allCollapsed) {
        for (const key of activeGroupKeys) next.delete(key);
      } else {
        for (const key of activeGroupKeys) next.add(key);
      }
      return next;
    });
  }

  function toggleShowAll(key: string) {
    setExpandedLists((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  async function saveText(request: ProjectRequest, text: string): Promise<boolean> {
    const ok = await run(() => updateRequest(request.id, { text }));
    if (ok) toast("Текст заявки сохранён", "success");
    return ok;
  }

  async function proposeSplit(request: ProjectRequest) {
    setSplittingId(request.id);
    try {
      const checked = await parseText(request.text);
      if (!checked.recognized) {
        toast("Не удалось разобрать заявку. Попробуйте ещё раз", "error");
      } else if (checked.requests.length < 2) {
        toast("В тексте найдена одна заявка", "info");
      } else {
        setSplitPreview({ request, sourceText: request.text, requests: checked.requests });
        setSplitOpen(true);
      }
    } catch (failure) {
      toast((failure as Error).message, "error");
    } finally {
      setSplittingId(null);
    }
  }

  async function remove(request: ProjectRequest) {
    const ok = await confirm({
      title: "Удалить заявку?",
      message: request.text,
      confirmLabel: "Удалить",
      cancelLabel: "Отмена",
      danger: true,
    });
    if (ok) void run(() => deleteRequest(request.id));
  }

  return (
    <section
      id="requests"
      aria-labelledby="project-requests"
      className="@container/offers flex min-w-0 scroll-mt-4 flex-col gap-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2
          id="project-requests"
          className="text-[22px] font-extrabold leading-tight tracking-[-0.02em] text-[#14171F]"
        >
          Заявки и предложения{" "}
          <span className="ml-1 text-sm font-medium tabular-nums text-[#4B5563]">
            {requests.length}
          </span>
        </h2>

        {project.offers_count > 0 && (
          <div className="flex flex-wrap items-center gap-2">
            {activeGroupKeys.length > 1 && (
              <button type="button" onClick={toggleAllGroups} className={BTN_LINE}>
                {allCollapsed ? "Развернуть все" : "Свернуть все"}
              </button>
            )}
            <div
              role="tablist"
              aria-label="Как показать предложения"
              onKeyDown={tablistKeyDown}
              className="flex rounded-[14px] bg-[#EAEDF1] p-1"
            >
              {(["requests", "companies"] as const).map((value) => (
                <button
                  role="tab"
                  type="button"
                  key={value}
                  aria-selected={view === value}
                  onClick={() => setView(value)}
                  className={`min-h-11 rounded-[10px] px-4 text-sm font-bold transition-colors pointer-fine:min-h-9 ${
                    view === value
                      ? "bg-white text-[#14171F] shadow-[0_1px_2px_rgba(16,24,40,0.06)]"
                      : "text-[#374151] hover:text-[#14171F]"
                  }`}
                >
                  {value === "requests" ? "По заявкам" : "По компаниям"}
                </button>
              ))}
            </div>
          </div>
        )}
      </div>

      {view === "companies" && project.offers_count > 0 ? (
        <CompanyOffersList
          groups={companyGroups}
          editable={editable}
          newIds={newIds}
          busy={busy}
          collapsed={collapsed}
          expandedLists={expandedLists}
          onToggleGroup={toggleGroup}
          onToggleShowAll={toggleShowAll}
          onAct={(offer, action, entry) => void handleOfferAct(offer, action, entry)}
          onHistory={setHistory}
          threads={threads}
          activeOfferId={activeOfferId}
          onOpenPanel={onOpenOfferPanel}
        />
      ) : (
        <div className="space-y-3">
          {requests.length === 0 && (
            <EmptyCard title="В проекте пока нет заявок" />
          )}
          <ul className="m-0 grid min-w-0 grid-cols-[minmax(0,1fr)] list-none gap-3.5 p-0">
            {requests.map((request, index) => {
              const groupKey = `requests:${request.id}`;
              const offerEntries: OfferEntry[] = sortOffers(request.offers, newIds).map((offer) => ({
                offer,
                requestId: request.id,
                requestText: request.text,
                requestLabel: request.is_replaced ? "История заявки" : undefined,
                closed: request.is_closed || Boolean(request.is_replaced),
                budget: request.budget_kopecks,
              }));
              const offerCompanyIds = new Set(request.offers.map((o) => o.company.id));
              const preOfferQuestions: ProcurementThreadSummary[] = threads
                ? [...threads.values()].filter(
                    (t) => t.request_id === request.id && !offerCompanyIds.has(t.company_id),
                  )
                : [];
              return (
                <RequestRow
                  key={request.id}
                  index={index}
                  request={request}
                  offerEntries={offerEntries}
                  preOfferQuestions={preOfferQuestions}
                  threads={threads}
                  activeOfferId={activeOfferId}
                  onOpenOfferPanel={onOpenOfferPanel}
                  onOpenQuestionPanel={onOpenQuestionPanel}
                  offersCollapsed={collapsed.has(groupKey)}
                  expandedLists={expandedLists}
                  groupKey={groupKey}
                  newIds={newIds}
                  editable={editable}
                  busy={busy || splittingId !== null}
                  splitting={splittingId === request.id}
                  onToggleOffers={() => toggleGroup(groupKey)}
                  onToggleShowAll={toggleShowAll}
                  onAct={(offer, action, entry) => void handleOfferAct(offer, action, entry)}
                  onHistory={setHistory}
                  onCompare={() => setCompareRequest(request)}
                  onSplit={() => void proposeSplit(request)}
                  onText={(text) => saveText(request, text)}
                  onCategory={() => {
                    setPicked(request);
                    setPickOpen(true);
                  }}
                  onClose={() =>
                    void run(() => updateRequest(request.id, { closed: true }))
                  }
                  onRemove={() => void remove(request)}
                  onReopen={() =>
                    void run(() => updateRequest(request.id, { closed: false }))
                  }
                />
              );
            })}
          </ul>
          {editable ? (
            <AddRequests projectId={project.id} busy={busy} run={run} />
          ) : null}
          {requests.length > 0 && project.offers_count === 0 && (
            <EmptyCard
              title="Предложений пока нет"
              text="Здесь появятся ответы компаний на ваши заявки."
            />
          )}
        </div>
      )}

      <AfterAcceptSheet
        prompt={acceptedPrompt}
        open={acceptedPromptOpen}
        busy={busy}
        onKeepOpen={() => setAcceptedPromptOpen(false)}
        onCloseRequest={() => {
          if (!acceptedPrompt) return;
          const requestId = acceptedPrompt.requestId;
          void run(() => updateRequest(requestId, { closed: true })).then((ok) => {
            if (ok) {
              setAcceptedPromptOpen(false);
              toast("Заявка закрыта", "success");
            }
          });
        }}
      />
      <OfferHistorySheet offer={history} open={history !== null} onClose={() => setHistory(null)} />
      <CompareOffersSheet
        request={
          compareRequest
            ? (project.requests.find((item) => item.id === compareRequest.id) ?? compareRequest)
            : null
        }
        open={compareRequest !== null}
        editable={editable}
        busy={busy}
        onClose={() => setCompareRequest(null)}
        onAsk={
          onOpenOfferPanel
            ? (offer) => {
                if (!compareRequest) return;
                setCompareRequest(null);
                onOpenOfferPanel(
                  {
                    offer,
                    requestId: compareRequest.id,
                    requestText: compareRequest.text,
                    closed: compareRequest.is_closed || Boolean(compareRequest.is_replaced),
                    budget: compareRequest.budget_kopecks,
                  },
                  "chat",
                );
              }
            : undefined
        }
        onAct={(offer, action) => {
          if (!compareRequest) return;
          void handleOfferAct(offer, action, {
            offer,
            requestId: compareRequest.id,
            requestText: compareRequest.text,
            closed: compareRequest.is_closed || Boolean(compareRequest.is_replaced),
            budget: compareRequest.budget_kopecks,
          });
        }}
      />
      <SplitRequestSheet
        preview={splitPreview}
        open={splitOpen}
        busy={busy}
        run={run}
        onClose={() => setSplitOpen(false)}
      />
      <CategorySheet
        open={pickOpen}
        onClose={() => setPickOpen(false)}
        selectedId={picked?.category_id ?? null}
        subtitle={picked?.text}
        busy={busy}
        onPick={(category) => {
          if (!picked) return;
          if (category.id === picked.category_id) return setPickOpen(false);
          void run(() =>
            updateRequest(picked.id, { category_id: category.id }),
          ).then((ok) => {
            if (ok) setPickOpen(false);
          });
        }}
      />
    </section>
  );
}

function AfterAcceptSheet({
  prompt,
  open,
  busy,
  onKeepOpen,
  onCloseRequest,
}: {
  prompt: { offer: Offer; requestId: number; requestText: string } | null;
  open: boolean;
  busy: boolean;
  onKeepOpen: () => void;
  onCloseRequest: () => void;
}) {
  return (
    <BottomSheet
      open={open}
      onClose={onKeepOpen}
      title="Предложение выбрано"
      subtitle={
        prompt ? `${prompt.offer.company.name} · «${prompt.requestText}»` : undefined
      }
      dismissible={!busy}
    >
      {prompt ? (
        <div className="flex flex-col gap-3">
          <div className="flex items-start gap-2.5 rounded-xl border border-green-200 bg-green-50/70 p-3 text-[13px] text-green-950">
            <Icon
              name="check_circle"
              className="mt-0.5 shrink-0 text-lg text-green-600"
            />
            <div className="min-w-0">
              <p className="font-bold">Компания получила ваш контакт</p>
              <p className="mt-0.5 text-neutral-text-secondary">
                Менеджер: {prompt.offer.manager_name},{" "}
                <a
                  href={`tel:${prompt.offer.manager_phone}`}
                  className="font-bold text-primary-dark hover:underline"
                >
                  {prompt.offer.manager_phone}
                </a>
              </p>
            </div>
          </div>

          <p className="text-sm font-bold text-neutral-text">
            Что сделать с заявкой «{prompt.requestText}»?
          </p>

          <div className="grid gap-2.5">
            <button
              type="button"
              onClick={onKeepOpen}
              disabled={busy}
              className="flex min-h-11 w-full items-start gap-3 rounded-xl border border-[#cddff4] bg-[#f4f9ff] p-3.5 text-left transition-colors hover:bg-[#eaf3ff] disabled:opacity-50"
            >
              <span className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary">
                <Icon name="group" className="text-lg" />
              </span>
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-bold text-neutral-text">
                  Оставить заявку открытой
                </span>
                <span className="mt-0.5 block text-xs leading-snug text-neutral-text-secondary">
                  Компании продолжат присылать предложения. Можно выбрать ещё одну компанию, если нужны товары от разных поставщиков.
                </span>
              </span>
            </button>

            <button
              type="button"
              onClick={onCloseRequest}
              disabled={busy}
              className="flex min-h-11 w-full items-start gap-3 rounded-xl border border-gray-200 bg-white p-3.5 text-left transition-colors hover:bg-gray-50 disabled:opacity-50"
            >
              <span className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-lg bg-gray-100 text-neutral-text-secondary">
                <Icon name="check" className="text-lg" />
              </span>
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-bold text-neutral-text">
                  Закрыть заявку
                </span>
                <span className="mt-0.5 block text-xs leading-snug text-neutral-text-secondary">
                  Подбор по этой позиции завершён. Новые предложения от других компаний больше не нужны.
                </span>
              </span>
            </button>
          </div>
        </div>
      ) : null}
    </BottomSheet>
  );
}

function RequestRow({
  index,
  request,
  offerEntries,
  preOfferQuestions,
  threads,
  activeOfferId,
  onOpenOfferPanel,
  onOpenQuestionPanel,
  offersCollapsed,
  expandedLists,
  groupKey,
  newIds,
  editable,
  busy,
  onToggleOffers,
  onToggleShowAll,
  onAct,
  onHistory,
  onCompare,
  onText,
  splitting,
  onSplit,
  onCategory,
  onClose,
  onRemove,
  onReopen,
}: {
  index: number;
  request: ProjectRequest;
  offerEntries: OfferEntry[];
  preOfferQuestions: ProcurementThreadSummary[];
  threads?: Map<string, ProcurementThreadSummary>;
  activeOfferId?: number | null;
  onOpenOfferPanel?: (entry: OfferEntry, tab: PanelTab) => void;
  onOpenQuestionPanel?: (
    thread: ProcurementThreadSummary,
    requestNum: number,
    requestText: string,
    closed: boolean,
  ) => void;
  offersCollapsed: boolean;
  expandedLists: Set<string>;
  groupKey: string;
  newIds: Set<number>;
  editable: boolean;
  busy: boolean;
  onToggleOffers: () => void;
  onToggleShowAll: (key: string) => void;
  onAct: (offer: Offer, action: OfferActionName, entry: OfferEntry) => void;
  onHistory: (offer: Offer) => void;
  onCompare: () => void;
  onText: (text: string) => Promise<boolean>;
  splitting: boolean;
  onSplit: () => void;
  onCategory: () => void;
  onClose: () => void;
  onRemove: () => void;
  onReopen: () => void;
}) {
  const state = requestState(request);
  const closed = state === "closed";
  // Отклонённые предложения тоже остаются в истории заявки и запрещают удаление.
  const removable = request.offers.length === 0;
  const selected = request.offers
    .filter((offer) => offer.status === "accepted")
    .map((offer) => offer.company.name);
  let status = "Ждём предложений";
  if (selected.length) {
    status = `Выбрано: ${selected.join(", ")}`;
  } else if (request.is_replaced) {
    status = "Разделена";
  } else if (closed) {
    status = "Закрыта";
  } else if (request.offers_count) {
    status = plural(request.offers_count, "предложение", "предложения", "предложений");
  } else if (state === "need_category") {
    status = "Нужна категория";
  }

  // Непрочитанные ветки этой заявки: и по предложениям, и вопросы до предложения.
  const unreadThreads = threads
    ? [...threads.values()]
        .filter((thread) => thread.request_id === request.id && thread.unread_count > 0)
        .sort((a, b) => b.last_message_at.localeCompare(a.last_message_at))
    : [];
  const unreadMessages = unreadThreads.reduce((sum, thread) => sum + thread.unread_count, 0);

  function openUnread() {
    const thread = unreadThreads[0];
    if (!thread) return;
    const entry = offerEntries.find((item) => item.offer.company.id === thread.company_id);
    if (entry && onOpenOfferPanel) {
      onOpenOfferPanel(entry, "chat");
    } else {
      onOpenQuestionPanel?.(thread, index + 1, request.text, closed || Boolean(request.is_replaced));
    }
  }

  return (
    <li
      className={`relative min-w-0 has-[[aria-haspopup=menu][aria-expanded=true]]:z-40 rounded-[22px] border shadow-[0_1px_2px_rgba(16,24,40,0.03)] ${
        closed ? "border-[#E4E7EC] bg-[#F7F9FC]" : "border-[#E4E7EC] bg-white"
      }`}
    >
      <div className="min-w-0 p-4 sm:p-[18px]">
        <div className="flex min-w-0 items-start justify-between gap-2.5">
          <div className="min-w-0 flex-1">
            <div className="mb-2 flex flex-wrap items-center gap-2">
              {unreadMessages > 0 && (onOpenOfferPanel || onOpenQuestionPanel) ? (
                <button
                  type="button"
                  onClick={openUnread}
                  className="inline-flex h-6 min-w-0 max-w-full items-center gap-1 rounded-full bg-[#0B63E5] px-2.5 text-xs font-bold text-white transition-[background-color,scale] duration-fast ease-out hover:bg-[#0956C9] active:scale-[0.97]"
                >
                  <Icon name="chat" className="shrink-0 text-sm" />
                  {/* Одной строкой: длинное имя компании обрезается, а не ломает пилюлю надвое. */}
                  <span className="min-w-0 truncate">
                    {plural(unreadMessages, "новое сообщение", "новых сообщения", "новых сообщений")}
                    {unreadThreads.length === 1 ? ` · ${unreadThreads[0].company_name}` : ""}
                  </span>
                </button>
              ) : null}
              {(request.category_name || (!closed && editable)) && (
                <CategoryChip
                  state={
                    state === "determining"
                      ? "pending"
                      : request.category_id === null
                        ? "missing"
                        : "set"
                  }
                  name={request.category_name}
                  onClick={editable && !closed ? onCategory : undefined}
                  disabled={busy}
                  wrap
                />
              )}
              {!closed && request.companies_count !== null && (
                <span className="text-xs font-medium text-[#4B5563]">
                  {request.companies_count > 0
                    ? `Отправлена ${request.companies_count} ${pluralWord(request.companies_count, "компании", "компаниям", "компаниям")}`
                    : "В категории пока нет компаний"}
                </span>
              )}
              <p
                className={`w-fit max-w-full rounded-full px-2.5 py-0.5 text-xs font-bold [overflow-wrap:anywhere] ${
                  selected.length
                    ? "bg-[#E1F5E6] text-[#14602F]"
                    : state === "need_category"
                      ? "bg-[#FFF3DA] text-[#8A5A00]"
                      : "bg-[#F1F3F6] text-[#374151]"
                }`}
              >
                {status}
              </p>
              {selected.length > 0 && (
                closed ? (
                  <ProcPill tone="gray">Заявка закрыта</ProcPill>
                ) : (
                  <ProcPill tone="blue">Приём предложений открыт</ProcPill>
                )
              )}
            </div>

            {closed || !editable ? (
              <p className="whitespace-pre-line text-base font-bold leading-snug [overflow-wrap:anywhere] text-[#14171F] sm:text-[17px]">
                {request.text}
              </p>
            ) : (
              <InlineText
                value={request.text}
                onSave={onText}
                ariaLabel="Текст заявки"
                maxLength={REQUEST_TEXT_MAX}
                disabled={busy}
                textClassName="text-base font-bold leading-snug text-[#14171F] sm:text-[17px]"
              />
            )}

            {splitting && (
              <p role="status" className="mt-2 text-xs font-semibold text-[#0B63E5]">
                Разбираем заявку…
              </p>
            )}
          </div>

          <div className="flex shrink-0 items-center gap-1.5">
            {offerEntries.length > 1 && (
              <button
                type="button"
                onClick={onCompare}
                className="inline-flex min-h-11 items-center gap-1.5 rounded-[12px] bg-[#EAF2FE] px-3 text-[13px] font-bold text-[#0B63E5] transition-colors hover:bg-[#DCEAFE] pointer-fine:min-h-10"
              >
                <Icon name="swap_horiz" className="text-base" />
                <span className="max-sm:sr-only">Сравнить</span>
              </button>
            )}
            {offerEntries.length > 0 && (
              <button
                type="button"
                onClick={onToggleOffers}
                aria-expanded={!offersCollapsed}
                aria-label={
                  offersCollapsed
                    ? `Показать предложения (${offerEntries.length}): ${request.text}`
                    : `Свернуть предложения: ${request.text}`
                }
                className="flex min-h-11 min-w-11 items-center justify-center gap-1 rounded-[12px] border border-[#E4E7EC] bg-white px-2 text-xs font-bold text-[#374151] transition-colors hover:bg-[#F7F9FC] pointer-fine:min-h-10 pointer-fine:min-w-10"
              >
                {offersCollapsed && (
                  <span className="tabular-nums">{offerEntries.length}</span>
                )}
                <Icon
                  name="keyboard_arrow_down"
                  className={`text-xl transition-transform duration-fast ${
                    offersCollapsed ? "" : "rotate-180"
                  }`}
                />
              </button>
            )}
            {editable && !request.is_replaced && (
              closed ? (
                <button
                  type="button"
                  onClick={onReopen}
                  disabled={busy}
                  aria-label={`Вернуть заявку: ${request.text}`}
                  className="flex size-11 shrink-0 items-center justify-center rounded-[12px] border border-[#E4E7EC] bg-white text-[#374151] hover:bg-[#F7F9FC] disabled:opacity-50 pointer-fine:size-10"
                >
                  <Icon name="undo" className="text-xl" />
                </button>
              ) : (
                <RowMenu
                  label={`Действия с заявкой: ${request.text}`}
                  disabled={busy}
                  items={[
                    {
                      label: "Разбить на отдельные заявки",
                      hint: "Если в тексте несколько товаров",
                      onClick: onSplit,
                    },
                    { label: "Закрыть заявку", onClick: onClose },
                    ...(removable
                      ? [{ label: "Удалить", danger: true, onClick: onRemove }]
                      : []),
                  ]}
                />
              )
            )}
          </div>
        </div>

        {editable && !request.is_replaced && selected.length > 0 && (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-[14px] border border-[#D3E3FA] bg-[#F4F9FF] px-3.5 py-2.5">
            <p className="min-w-0 flex-1 text-xs leading-snug text-[#374151]">
              {closed
                ? "Заявка закрыта: новые предложения по ней не принимаются."
                : "Компании могут продолжать присылать предложения. Если всё нашли, закройте заявку."}
            </p>
            <button
              type="button"
              onClick={closed ? onReopen : onClose}
              disabled={busy}
              className={BTN_LINE}
            >
              <Icon name={closed ? "undo" : "check"} className="text-base" />
              {closed ? "Открыть снова" : "Закрыть заявку"}
            </button>
          </div>
        )}
      </div>

      {(offerEntries.length > 0 || preOfferQuestions.length > 0) && !offersCollapsed && (
        <div className="flex flex-col gap-3 rounded-b-[22px] border-t border-[#EDF0F3] bg-[#F7F9FC] p-3 sm:p-4">
          {offerEntries.length > 0 && (
            <OffersGrid
              groupKey={groupKey}
              entries={offerEntries}
              editable={editable}
              newIds={newIds}
              busy={busy}
              expandedLists={expandedLists}
              onToggleShowAll={onToggleShowAll}
              onAct={onAct}
              onHistory={onHistory}
              threads={threads}
              activeOfferId={activeOfferId}
              onOpenPanel={onOpenOfferPanel}
            />
          )}
          {preOfferQuestions.map((question) => {
            const qTone = requestBadgeTone(question.company_id);
            const initial = question.company_name.trim().charAt(0).toUpperCase();
            return (
              <div
                key={`question:${question.company_id}`}
                className={`flex flex-wrap items-center gap-3 rounded-[14px] border p-3 ${
                  question.unread_count > 0
                    ? "border-[#0B63E5] bg-[#EAF2FE]"
                    : "border-dashed border-[#C7DAF7] bg-[#F6FAFF]"
                }`}
              >
                <span
                  className={`flex size-9 shrink-0 items-center justify-center rounded-full text-xs font-extrabold ${qTone}`}
                >
                  {initial}
                </span>
                <div className="min-w-0 flex-1">
                  <p className="text-[13px] font-bold text-[#14171F]">
                    {question.company_name} спрашивает перед отправкой предложения
                  </p>
                  <p className="mt-0.5 text-[13px] text-[#374151]">
                    «{question.last_message_text}»
                  </p>
                </div>
                {onOpenQuestionPanel ? (
                  <button
                    type="button"
                    onClick={() =>
                      onOpenQuestionPanel(
                        question,
                        index + 1,
                        request.text,
                        closed || Boolean(request.is_replaced),
                      )
                    }
                    className="inline-flex min-h-9 shrink-0 items-center gap-1.5 rounded-[10px] border border-[#DCE3EE] bg-white px-3 text-xs font-bold text-[#14171F] transition-colors hover:bg-[#EEF1F5]"
                  >
                    <Icon name="chat" className="text-sm text-[#0B63E5]" />
                    Ответить
                    {question.unread_count > 0 ? (
                      <span className="size-2 rounded-full bg-[#0B63E5]" />
                    ) : null}
                  </button>
                ) : null}
              </div>
            );
          })}
        </div>
      )}
    </li>
  );
}

/** Маленькое меню строки: две редкие команды не стоят двух кнопок в каждой строке. */
function RowMenu({
  label,
  disabled,
  items,
}: {
  label: string;
  disabled: boolean;
  items: {
    label: string;
    hint?: string;
    danger?: boolean;
    onClick: () => void;
  }[];
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const away = (event: MouseEvent | TouchEvent) => {
      if (!box.current?.contains(event.target as Node)) setOpen(false);
    };
    const esc = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", away);
    document.addEventListener("touchstart", away);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("touchstart", away);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);

  return (
    <div ref={box} className="relative shrink-0">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        disabled={disabled}
        aria-label={label}
        aria-haspopup="menu"
        aria-expanded={open}
        className="flex size-11 items-center justify-center rounded-[12px] border border-[#E4E7EC] bg-white text-[#374151] transition-colors disabled:opacity-50 pointer-fine:size-10 md:hover:bg-[#F7F9FC] md:hover:text-[#14171F]"
      >
        <Icon name="more_horiz" className="text-xl" />
      </button>
      {open ? (
        <div
          role="menu"
          className="absolute right-0 top-full z-50 mt-1.5 w-60 max-w-[80vw] overflow-hidden rounded-[14px] border border-[#E4E7EC] bg-white p-1.5 shadow-[0_16px_40px_rgba(16,24,40,0.16)]"
        >
          {items.map((item) => (
            <button
              key={item.label}
              type="button"
              role="menuitem"
              onClick={() => {
                setOpen(false);
                item.onClick();
              }}
              className={`flex min-h-11 w-full flex-col justify-center rounded-[10px] px-3 py-2 text-left text-sm font-bold transition-colors ${
                item.danger
                  ? "text-[#B42318] md:hover:bg-[#FDECEB]"
                  : "text-[#14171F] md:hover:bg-[#F1F3F6]"
              }`}
            >
              {item.label}
              {item.hint ? (
                <span className="text-xs font-normal text-[#4B5563]">
                  {item.hint}
                </span>
              ) : null}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}

/**
 * «Добавить ещё»: текст уходит на разбор, под полем встают заявки с категориями,
 * и только «Добавить в проект» их сохраняет.
 */
function AddRequests({
  projectId,
  busy,
  run,
}: {
  projectId: number;
  busy: boolean;
  run: RunAction;
}) {
  const toast = useToast();
  const [text, setText] = useState("");
  const [drafts, setDrafts] = useState<DraftRequest[] | null>(null);
  const [recognized, setRecognized] = useState(true);
  const [parsing, setParsing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pickKey, setPickKey] = useState<number | null>(null);
  const [pickOpen, setPickOpen] = useState(false);
  const [writing, setWriting] = useState(false);
  const ref = useAutoGrow(text, 200);
  const confirm = useConfirm();
  const nextKey = useRef(1);
  const split = useDraftSplit(
    (change) => setDrafts((prev) => (prev ? change(prev) : prev)),
    nextKey,
  );

  useEffect(() => {
    if (writing) ref.current?.focus();
  }, [writing, ref]);

  async function parse() {
    setParsing(true);
    setError(null);
    try {
      const result = await parseText(text.trim());
      const fresh = draftsFromParse(result.requests, nextKey.current);
      nextKey.current += fresh.length;
      setDrafts(fresh);
      if (result.recognized) split.remember(fresh);
      setRecognized(result.recognized);
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setParsing(false);
    }
  }

  const review = useRequestReview(drafts ?? [], setDrafts, nextKey);

  function patch(key: number, change: Partial<DraftRequest>) {
    setDrafts(
      (prev) =>
        prev?.map((draft) =>
          draft.key === key ? { ...draft, ...change } : draft,
        ) ?? prev,
    );
  }

  async function submit() {
    if (!drafts || busy || review.checking || split.splitting.size || !(await review.check())) return;
    const unknown = uncategorized(drafts);
    const sending = requestInputs(drafts);
    if (unknown.length > 0) {
      if (sending.length === 0) {
        setError(
          "Выберите категорию: без неё заявку не увидит ни одна компания",
        );
        return;
      }
      const skip = await confirm({
        title: `${plural(unknown.length, "заявка", "заявки", "заявок")} без категории`,
        message: `Мы не поняли, что это: ${unknown
          .map((draft) => `«${draft.text.trim()}»`)
          .join(
            ", ",
          )}. Без категории заявку не увидит ни одна компания. Добавить без них или выбрать категории?`,
        confirmLabel: "Добавить без них",
        cancelLabel: "Выбрать категории",
      });
      if (!skip) return;
    }
    setError(null);
    if (await run(() => addRequests(projectId, sending))) {
      toast(
        sending.length > 1
          ? "Заявки добавлены и отправлены компаниям"
          : "Заявка добавлена и отправлена компаниям",
        "success",
      );
      setDrafts(null);
      setText("");
      setWriting(false);
    }
  }

  const picking = drafts?.find((draft) => draft.key === pickKey) ?? null;
  const refusal = drafts ? requestsRefusal(drafts) : null;

  return (
    <div className="rounded-2xl border border-dashed border-[#a8c8ec] bg-[#f4f9ff] p-2 has-[textarea]:p-4">
      {drafts ? (
        <div className="flex flex-col gap-3">
          {review.notice ? <p role="status" className="text-sm text-amber-800">{review.notice}</p> : null}
          {review.error || split.error ? <p role="alert" className="text-sm text-red-600">{review.error || split.error}</p> : null}
          {recognized ? null : (
            <p className="flex items-start gap-2 rounded-[10px] bg-amber-100 px-3 py-2.5 text-[13px] text-amber-800">
              <Icon
                name="warning"
                className="mt-px shrink-0 text-base text-amber-500"
              />
              Не получилось разобрать автоматически. Проверьте заявки и
              выберите категории
            </p>
          )}
          <DraftRequests
            drafts={drafts}
            splitting={split.splitting}
            onCommit={(draft) => void split.commit(draft)}
            onReview={(draft) => void split.commit(draft, true)}
            disabled={busy || review.checking}
            onText={(key, value) => patch(key, { text: value })}
            onCategory={(key) => {
              setPickKey(key);
              setPickOpen(true);
            }}
            onRemove={(key) =>
              setDrafts(
                (prev) => prev?.filter((draft) => draft.key !== key) ?? prev,
              )
            }
          />
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
            <button
              type="button"
              onClick={() => void submit()}
              disabled={busy || review.checking || split.splitting.size > 0 || refusal !== null}
              className={BTN_PRIMARY}
            >
              Добавить в проект
            </button>
            <button
              type="button"
              onClick={() => setDrafts(null)}
              disabled={busy || review.checking}
              className={BTN_LINK}
            >
              Отмена
            </button>
          </div>
        </div>
      ) : writing ? (
        <div className="flex flex-col gap-2.5">
          <label
            htmlFor="add-requests"
            className="text-[13px] font-bold text-neutral-text"
          >
            Что ещё нужно
          </label>
          <textarea
            ref={ref}
            id="add-requests"
            rows={2}
            maxLength={PARSE_TEXT_MAX}
            value={text}
            disabled={parsing}
            onChange={(event) => setText(event.target.value)}
            placeholder="Например: бра у кровати, 2 шт. Ковёр в спальню 2×3 м"
            className={`${INPUT} resize-none leading-normal`}
          />
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void parse()}
              disabled={parsing || busy || !text.trim()}
              className={BTN_PRIMARY}
            >
              {parsing ? (
                <Icon
                  name="progress_activity"
                  className="animate-spin text-lg"
                />
              ) : null}
              {parsing ? "Разбираем…" : "Разобрать на заявки"}
            </button>
            <button
              type="button"
              onClick={() => {
                setWriting(false);
                setText("");
                setError(null);
              }}
              disabled={parsing}
              className={BTN_LINE}
            >
              Отмена
            </button>
          </div>
        </div>
      ) : (
        <button
          type="button"
          onClick={() => setWriting(true)}
          disabled={busy}
          className="flex min-h-11 w-full items-center gap-2 rounded-[10px] px-2 text-sm font-bold text-primary transition-colors disabled:opacity-50 md:hover:bg-primary/5"
        >
          <span className="flex size-7 items-center justify-center rounded-full bg-primary/10">
            <Icon name="add" className="text-lg" />
          </span>
          Добавить заявку
        </button>
      )}
      {error ? <p className="mt-2 text-[13px] text-red-600">{error}</p> : null}

      <CategorySheet
        open={pickOpen}
        onClose={() => setPickOpen(false)}
        busy={busy || review.checking}
        selectedId={picking?.categoryId ?? null}
        subtitle={picking?.text.trim() || undefined}
        onPick={(category) => {
          if (pickKey !== null) {
            patch(pickKey, {
              categoryId: category.id,
              categoryName: category.name,
              companiesCount: category.companies_count,
            });
          }
          setPickOpen(false);
        }}
      />
    </div>
  );
}


type SplitPreview = { request: ProjectRequest; sourceText: string; requests: ParsedRequest[] };

function SplitRequestSheet({ preview, open, busy, run, onClose }: {
  preview: SplitPreview | null;
  open: boolean;
  busy: boolean;
  run: RunAction;
  onClose: () => void;
}) {
  const [drafts, setDrafts] = useState<DraftRequest[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [applying, setApplying] = useState(false);
  const [pickKey, setPickKey] = useState<number | null>(null);
  const [pickOpen, setPickOpen] = useState(false);
  const nextKey = useRef(1);
  const applyingRef = useRef(false);
  const toast = useToast();
  const split = useDraftSplit(setDrafts, nextKey);
  const review = useRequestReview(drafts, setDrafts, nextKey);
  useEffect(() => {
    if (!preview) return;
    setDrafts(draftsFromParse(preview.requests, 1));
    nextKey.current = preview.requests.length + 1;
    setError(null);
    setPickOpen(false);
  }, [preview]);
  const disabled = busy || applying || review.checking;
  const refusal = requestsRefusal(drafts) ?? (drafts.length < 2 ? "Оставьте хотя бы две заявки" : null);
  const missing = uncategorized(drafts).length > 0;
  const picking = drafts.find((d) => d.key === pickKey);

  async function apply() {
    if (!preview || disabled || applyingRef.current || refusal || missing || split.splitting.size) return;
    if (!(await review.check())) return;
    applyingRef.current = true;
    setApplying(true);
    setError(null);
    try {
      const ok = await run(async () => {
        try {
          return await splitRequest(preview.request, preview.sourceText, requestInputs(drafts));
        } catch (failure) {
          setError((failure as Error).message || "Не удалось применить разделение");
          throw failure;
        }
      });
      if (ok) {
        toast("Заявка разделена. Прежние предложения сохранены", "success");
        onClose();
      }
    } finally {
      applyingRef.current = false;
      setApplying(false);
    }
  }

  return <>
    <BottomSheet
      open={open}
      onClose={onClose}
      title="Разделить заявку"
      subtitle="Проверьте товары и категории. Прежняя заявка и предложения останутся в истории."
      wide
      dismissible={!disabled && !pickOpen}
      footer={<div className="flex gap-3">
        <button type="button" disabled={disabled || !!refusal || missing || split.splitting.size > 0}
          onClick={() => void apply()} className={BTN_PRIMARY}>
          {review.checking ? "Проверяем…" : applying ? "Применяем…" : "Применить"}
        </button>
        <button type="button" onClick={onClose} disabled={disabled} className={BTN_LINK}>Отмена</button>
      </div>}
    >
      <DraftRequests drafts={drafts} splitting={split.splitting} disabled={disabled}
        onText={(key, text) => setDrafts((prev) => prev.map((d) => d.key === key ? { ...d, text } : d))}
        onCommit={(draft) => void split.commit(draft)}
        onReview={(draft) => void split.commit(draft, true)}
        onCategory={(key) => { setPickKey(key); setPickOpen(true); }}
        onRemove={(key) => setDrafts((prev) => prev.filter((d) => d.key !== key))}
      />
      {missing ? <p className="mt-3 text-sm text-amber-800">Выберите категории всех товаров</p> : null}
      {refusal ? <p className="mt-3 text-sm text-amber-800">{refusal}</p> : null}
      {review.notice ? <p role="status" className="mt-3 text-sm text-amber-800">{review.notice}</p> : null}
      {error || review.error || split.error ? <p role="alert" className="mt-3 text-sm text-red-600">{error || review.error || split.error}</p> : null}
    </BottomSheet>
    <CategorySheet open={pickOpen} onClose={() => setPickOpen(false)} selectedId={picking?.categoryId ?? null}
      subtitle={picking?.text} busy={disabled}
      onPick={(category) => {
        setDrafts((prev) => prev.map((d) => d.key === pickKey ? {
          ...d, categoryId: category.id, categoryName: category.name, companiesCount: category.companies_count,
        } : d));
        setPickOpen(false);
      }}
    />
  </>;
}

function CompareOffersSheet({
  request,
  open,
  editable,
  busy,
  onClose,
  onAct,
  onAsk,
}: {
  request: ProjectRequest | null;
  open: boolean;
  editable: boolean;
  busy: boolean;
  onClose: () => void;
  onAct: (offer: Offer, action: OfferActionName) => void;
  onAsk?: (offer: Offer) => void;
}) {
  const [onlyDiff, setOnlyDiff] = useState(false);
  const offers = request?.offers ?? [];
  const closed = !editable || Boolean(request?.is_closed || request?.is_replaced);
  const year = new Date().getFullYear();

  const prices = offers
    .map((o) => o.items[0]?.final_price_kopecks ?? o.items[0]?.price_kopecks ?? null)
    .filter((p): p is number => p !== null && p > 0);
  const minPrice = prices.length > 1 ? Math.min(...prices) : null;
  const deliveryDates = offers
    .map((o) => o.delivery_date)
    .filter((d): d is string => Boolean(d));
  const earliestDelivery =
    deliveryDates.length > 1 ? [...deliveryDates].sort()[0] : null;

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      wide
      title="Сравнение предложений"
      subtitle={request ? `${request.text} · ${plural(offers.length, "предложение", "предложения", "предложений")}` : undefined}
      toolbar={
        <label className="inline-flex min-h-9 cursor-pointer items-center gap-2 text-xs font-semibold text-[#374151]">
          <input
            type="checkbox"
            checked={onlyDiff}
            onChange={(event) => setOnlyDiff(event.target.checked)}
            className="size-4 rounded border-[#CBD5E1] accent-[#0B63E5]"
          />
          Только различия
        </label>
      }
    >
      {request && offers.length > 0 ? (
        <div className="grid gap-3.5 sm:grid-cols-2 lg:grid-cols-3">
          {offers.map((offer, idx) => {
            const won = offer.status === "accepted";
            const rejected = offer.status === "rejected";
            const first = offer.items[0];
            const priceVal = first?.final_price_kopecks ?? first?.price_kopecks ?? null;
            const isBestPrice = minPrice !== null && priceVal === minPrice;
            const isFastest =
              earliestDelivery !== null && offer.delivery_date === earliestDelivery;
            const discount = first ? discountText(first, money) : null;
            const reward = rewardText(offer.reward_kind, offer.reward_value, money);
            const terms = offerTermsText(offer);
            const badgeTone = requestBadgeTone(idx);

            return (
              <div
                key={offer.id}
                className={`flex flex-col overflow-hidden rounded-[20px] border ${
                  won
                    ? "border-[#22A04B] bg-[#F5FBF7] shadow-[0_0_0_2px_rgba(34,160,75,0.12)]"
                    : isBestPrice
                      ? "border-[#0B63E5] bg-white shadow-[0_12px_32px_rgba(11,99,229,0.08)]"
                      : rejected
                        ? "border-[#E4E7EC] bg-[#F7F9FC] opacity-75"
                        : "border-[#E4E7EC] bg-white"
                }`}
              >
                <div className="flex items-center gap-2.5 border-b border-[#EDF0F3] p-4">
                  <span
                    className={`flex size-10 shrink-0 items-center justify-center rounded-full text-sm font-extrabold ${badgeTone}`}
                  >
                    {offer.company.name.trim().charAt(0).toUpperCase()}
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-bold text-[#14171F]">
                      {offer.company.name}
                    </p>
                    <p className="text-xs text-[#4B5563]">
                      {plural(offer.items.length, "товар", "товара", "товаров")}
                    </p>
                  </div>
                  {won ? (
                    <ProcPill tone="green">Выбрано</ProcPill>
                  ) : rejected ? (
                    <ProcPill tone="gray">Отклонено</ProcPill>
                  ) : isBestPrice ? (
                    <ProcPill tone="green">Лучшая цена</ProcPill>
                  ) : isFastest ? (
                    <ProcPill tone="blue">Быстрее всех</ProcPill>
                  ) : offer.is_changed ? (
                    <ProcPill tone="amber">Обновлено</ProcPill>
                  ) : null}
                </div>

                {first?.image_url ? (
                  <div className="relative h-36 w-full overflow-hidden bg-[#EEF1F5]">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={first.image_url}
                      alt=""
                      loading="lazy"
                      className="size-full object-cover"
                    />
                  </div>
                ) : null}

                <div className="flex flex-1 flex-col gap-3 p-4">
                  {first ? (
                    <div className="flex flex-col gap-1">
                      <span className="text-[11px] font-bold uppercase tracking-wider text-[#4B5563]">
                        {first.kind === "custom" ? "Свой товар" : "Из каталога"}
                      </span>
                      <p className="line-clamp-2 text-sm font-bold text-[#14171F]">
                        {first.name}
                      </p>
                      <p className="mt-1 text-xl font-extrabold tabular-nums text-[#14171F]">
                        {itemPriceText(first, money)}
                      </p>
                    </div>
                  ) : null}

                  <dl className="m-0 flex flex-col gap-2 border-t border-[#EDF0F3] pt-3 text-xs">
                    <div className="flex justify-between gap-2">
                      <dt className="text-[#4B5563]">Скидка клиенту</dt>
                      <dd className="m-0 font-bold text-[#14602F]">
                        {discount ?? "—"}
                      </dd>
                    </div>
                    <div className="flex justify-between gap-2">
                      <dt className="text-[#4B5563]">Вознаграждение</dt>
                      <dd className="m-0 font-bold text-[#0B4FB8]">
                        {reward ?? "—"}
                      </dd>
                    </div>
                    <div className="flex justify-between gap-2">
                      <dt className="text-[#4B5563]">Срок поставки</dt>
                      <dd
                        className={`m-0 font-bold ${
                          isFastest ? "text-[#14602F]" : "text-[#14171F]"
                        }`}
                      >
                        {offer.delivery_date
                          ? `до ${deadlineLabel(offer.delivery_date, year)}`
                          : "—"}
                      </dd>
                    </div>
                    {!onlyDiff && terms ? (
                      <div className="mt-1 border-t border-[#EDF0F3] pt-2">
                        <dt className="mb-0.5 text-[#4B5563]">Условия</dt>
                        <dd className="m-0 text-[#14171F]">{terms}</dd>
                      </div>
                    ) : null}
                    {!onlyDiff ? (
                      <div className="flex justify-between gap-2">
                        <dt className="text-[#4B5563]">Менеджер</dt>
                        <dd className="m-0 font-semibold text-[#14171F]">
                          {offer.manager_name}
                        </dd>
                      </div>
                    ) : null}
                  </dl>

                  {!closed ? (
                    <div className="mt-auto flex gap-2 border-t border-[#EDF0F3] pt-3">
                      {onAsk ? (
                        <button
                          type="button"
                          onClick={() => onAsk(offer)}
                          className={BTN_LINE}
                        >
                          Спросить
                        </button>
                      ) : null}
                      {won ? (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => onAct(offer, "unaccept")}
                          className={`${BTN_LINE} flex-1`}
                        >
                          Снять выбор
                        </button>
                      ) : rejected ? (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => onAct(offer, "unreject")}
                          className={`${BTN_LINE} flex-1`}
                        >
                          Вернуть
                        </button>
                      ) : (
                        <>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => onAct(offer, "reject")}
                            className={`${BTN_LINE} flex-1`}
                          >
                            Не подходит
                          </button>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => onAct(offer, "accept")}
                            className={`${BTN_PRIMARY} flex-1`}
                          >
                            Выбрать
                          </button>
                        </>
                      )}
                    </div>
                  ) : null}
                </div>
              </div>
            );
          })}
        </div>
      ) : null}
    </BottomSheet>
  );
}
