"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { PageColumn } from "@/components/cabinet/PageColumn";
import { announceProcurementRead } from "@/components/cabinet/useProcurementUnread";
import {
  EmptyCard,
  ErrorCard,
  RowsSkeleton,
} from "@/components/expert-procurement/ui";
import { useProcurementSignals, useThreadTyping } from "@/components/expert-procurement/useProcurementSignals";
import { Lightbox } from "@/components/expert-projects/editor/Lightbox";
import { ChatThread } from "@/components/procurement-chat/ChatThread";
import { Icon, type IconName } from "@/components/icons";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import { money, plural } from "@/lib/format";
import { sendProcurementTyping } from "@/lib/support-socket";
import { mergeLatest, prependOlder, type ProcurementMessage, type ProjectFile, type UploadedFile } from "@/lib/procurement";
import {
  loadCompanyRequest,
  editCompanyRequestMessage,
  loadCompanyRequestMessages,
  markCompanyRequestMessagesRead,
  ProcurementError,
  sendCompanyRequestMessage,
  withdrawOffer,
  type CompanyRequest,
  COMPANY_API,
} from "@/lib/procurement-company";
import { outcomeView, telHref } from "@/lib/procurement-company-logic";
import { deadlineLabel } from "@/lib/procurement-logic";

import { OfferForm } from "./OfferForm";
import { OfferSummary } from "./OfferSummary";
import { Avatar } from "./OutcomeBanner";

/**
 * Заявка дизайнера глазами компании, две колонки на десктопе: слева сама
 * заявка (текст, факты, файлы, дизайнер), справа конструктор предложения
 * или отправленное предложение.
 */
export function RequestClient({
  requestId,
  initial,
  editing = false,
  listHref,
  detailHref,
  editHref,
}: {
  editing?: boolean;
  listHref: string;
  detailHref: string;
  editHref: string;
  /** `null` — номер в адресе не номер: сразу «Заявка не найдена». */
  requestId: number | null;
  /** Заявка, прочитанная сервером: экран открывается сразу с ней. */
  initial: CompanyRequest | null;
}) {
  const [request, setRequest] = useState<CompanyRequest | null>(initial);
  const [error, setError] = useState<ProcurementError | null>(
    requestId === null ? new ProcurementError("Заявка не найдена", 404) : null,
  );
  const router = useRouter();
  const [leftTab, setLeftTab] = useState<"task" | "chat">("task");
  const [messages, setMessages] = useState<ProcurementMessage[]>([]);
  const unreadIds = useMemo(() => new Set(messages.filter(isUnread).map((message) => message.id)), [messages]);
  const [hasOlder, setHasOlder] = useState(false);
  const [unreadChat, setUnreadChat] = useState(initial?.unread_messages_count ?? 0);
  const [chatError, setChatError] = useState<string | null>(null);
  const [chatLoading, setChatLoading] = useState(true);
  const [divider, setDivider] = useState<{ id: number; count: number } | null>(null);
  const lastReadId = useRef(0);
  const markPending = useRef(false);
  const markRequestedId = useRef(0);
  const messageLoad = useRef(0);
  const [chatDraft, setChatDraft] = useState("");
  const [sendingChat, setSendingChat] = useState(false);
  const [replyTo, setReplyTo] = useState<{ text: string; who: string } | null>(null);
  // Своя компания в ветке: её id приходит в ответе на чтение обсуждения и нужен сигналу
  // «печатает…» (ветка — пара «заявка × компания»).
  const [threadCompanyId, setThreadCompanyId] = useState<number | null>(null);
  const designerTyping = useThreadTyping(requestId, threadCompanyId, "designer");
  const seenMessages = useRef(-1);
  const served = useRef(initial !== null && initial.my_offer?.status !== "accepted");
  const counter = useRef(0);
  const confirm = useConfirm();
  const toast = useToast();
  const [withdrawing, setWithdrawing] = useState(false);

  const clearTyping = designerTyping.clear;
  const loadMessages = useCallback(async () => {
    if (requestId === null) return;
    const attempt = ++messageLoad.current;
    try {
      const res = await loadCompanyRequestMessages(requestId, undefined, false);
      if (attempt !== messageLoad.current) return;
      const first = seenMessages.current < 0;
      const markLocally = (message: ProcurementMessage) =>
        isUnread(message) && message.id <= lastReadId.current
          ? { ...message, read_at: new Date().toISOString() }
          : message;
      let page = res.messages.map(markLocally);
      let hasMore = Boolean(res.has_more);

      // Первое непрочитанное может быть за пределами последней страницы.
      if (first) {
        while (hasMore && page[0] && page.filter(isUnread).length < res.unread_count) {
          const older = await loadCompanyRequestMessages(requestId, page[0].id, false);
          if (attempt !== messageLoad.current) return;
          page = prependOlder(page, older.messages.map(markLocally));
          hasMore = Boolean(older.has_more && older.messages.length);
        }
        setHasOlder(hasMore);
      }

      setMessages((prev) => {
        const last = page.at(-1)?.id ?? 0;
        return [...mergeLatest(prev, page), ...prev.filter((message) => message.id > last)];
      });
      const total = res.total ?? page.length;
      if (total > seenMessages.current) clearTyping();
      seenMessages.current = total;
      setThreadCompanyId(res.company_id);
      const unread = page.filter(isUnread);
      setUnreadChat(res.unread_count);
      const oldest = unread[0];
      if (oldest) {
        setDivider((current) => current && current.id <= oldest.id
          ? current
          : { id: oldest.id, count: Math.max(unread.length, res.unread_count) });
      }
      setChatError(null);
    } catch (failure) {
      if (attempt === messageLoad.current) setChatError((failure as Error).message);
    } finally {
      if (attempt === messageLoad.current) setChatLoading(false);
    }
  }, [clearTyping, requestId]);

  useEffect(() => { void loadMessages(); }, [loadMessages]);

  const markMessagesSeen = useCallback(async (throughId: number) => {
    if (requestId === null) return;
    markRequestedId.current = Math.max(markRequestedId.current, throughId);
    if (markPending.current || lastReadId.current >= markRequestedId.current) return;
    markPending.current = true;
    try {
      while (lastReadId.current < markRequestedId.current) {
        const through = markRequestedId.current;
        await markCompanyRequestMessagesRead(requestId, through);
        lastReadId.current = through;
        const now = new Date().toISOString();
        setMessages((current) => current.map((message) =>
          message.id <= through && isUnread(message) ? { ...message, read_at: now } : message,
        ));
        announceProcurementRead();
        void loadMessages();
      }
    } catch (failure) {
      toast((failure as Error).message, "error");
    } finally {
      markPending.current = false;
    }
  }, [loadMessages, requestId, toast]);

  async function loadOlderMessages() {
    const first = messages[0];
    if (requestId === null || !first) return;
    try {
      const res = await loadCompanyRequestMessages(requestId, first.id, false);
      setMessages((prev) => prependOlder(prev, res.messages.map((message) =>
        isUnread(message) && message.id <= lastReadId.current
          ? { ...message, read_at: new Date().toISOString() }
          : message,
      )));
      setHasOlder(Boolean(res.has_more));
    } catch (failure) {
      toast((failure as Error).message, "error");
    }
  }

  async function saveChatEdit(message: ProcurementMessage, text: string): Promise<boolean> {
    if (requestId === null) return false;
    try {
      const saved = await editCompanyRequestMessage(requestId, message.id, text);
      setMessages((prev) => prev.map((item) => (item.id === saved.id ? saved : item)));
      return true;
    } catch (failure) {
      toast((failure as Error).message, "error");
      return false;
    }
  }

  async function handleSendChat(files: UploadedFile[]): Promise<boolean> {
    const text = chatDraft.trim();
    if ((!text && files.length === 0) || sendingChat || requestId === null) return false;
    setSendingChat(true);
    try {
      const created = await sendCompanyRequestMessage(requestId, {
        text,
        quote_text: replyTo?.text ?? null,
        quote_sender: replyTo?.who ?? null,
        files,
      });
      setMessages((prev) => prev.some((message) => message.id === created.id)
        ? prev
        : [...prev, created].sort((a, b) => a.id - b.id),
      );
      seenMessages.current = Math.max(seenMessages.current, 0) + 1;
      setChatDraft("");
      setReplyTo(null);
      return true;
    } catch (failure) {
      toast((failure as Error).message, "error");
      return false;
    } finally {
      setSendingChat(false);
    }
  }

  const load = useCallback(async () => {
    if (requestId === null) return;
    const id = ++counter.current;
    try {
      const next = await loadCompanyRequest(requestId);
      announceProcurementRead();
      if (id !== counter.current) return;
      setRequest(next);
      setError(null);
    } catch (failure) {
      if (id !== counter.current) return;
      const err = failure as ProcurementError;
      if (err.status === 403 || err.status === 404) {
        setRequest(null);
      } else {
        setRequest((prev) => prev && { ...prev, contact: { ...prev.contact, phone: null } });
      }
      setError(err);
    }
  }, [requestId]);

  // Серверная отрисовка тоже отмечает заявку прочитанной.
  useEffect(() => {
    if (requestId !== null) announceProcurementRead();
  }, [requestId]);

  useEffect(() => {
    if (requestId === null || served.current) return;
    served.current = true;
    void load();
  }, [load, requestId]);

  useProcurementSignals((id) => {
    if (id !== null && id !== requestId) return;
    void load();
    // Сигнал мог быть и о сообщении дизайнера: без этого оно появлялось только после
    // переключения вкладок.
    void loadMessages();
  });

  if (!request) {
    const missing = error?.status === 404 || error?.status === 422;
    return (
      <PageColumn width="narrow">
        <RequestBackLink href={listHref}>Заявки от дизайнеров</RequestBackLink>
        {missing ? (
          <EmptyCard title="Заявка не найдена" />
        ) : error ? (
          <ErrorCard text={error.message} onRetry={() => void load()} />
        ) : (
          <RowsSkeleton />
        )}
      </PageColumn>
    );
  }

  const open = request.status === "open";
  const offer = request.my_offer;
  const outcome = request.outcome;
  const outcomePill = outcomeView(outcome);
  const status = outcome === "won"
    ? { label: "Дизайнер выбрал вас", tone: "green" }
    : outcomePill ?? { label: offer ? "Предложение отправлено" : open ? "Нет предложения" : "Заявка закрыта", tone: "gray" };
  const accepted = offer?.status === "accepted";
  const saved = () => {
    if (editing) router.replace(detailHref);
    router.refresh();
    void load();
  };
  const cancelEdit = () => router.replace(detailHref);

  async function withdraw() {
    const ok = await confirm({
      title: "Отозвать предложение?",
      message:
        "Дизайнер больше не увидит его. Ответить заново можно, пока заявка открыта.",
      confirmLabel: "Отозвать",
      cancelLabel: "Оставить",
      danger: true,
    });
    if (!ok) return;
    setWithdrawing(true);
    try {
      await withdrawOffer(requestId as number);
      toast("Предложение отозвано", "success");
      announceProcurementRead();
      await load();
    } catch (failure) {
      toast((failure as Error).message, "error");
      // Отказ мог значить «вас уже выбрали»: экран догоняет сервер.
      void load();
    } finally {
      setWithdrawing(false);
    }
  }

  const published = publishedLabel(request.created_at);
  const showForm = open && (!offer || editing);

  return (
    <PageColumn width="wide" gap={false} className={`@container/request max-w-[1260px]! gap-2 min-[760px]:px-10! ${showForm ? "max-md:pb-0!" : ""}`}>
      <RequestBackLink href={listHref}>Заявки от дизайнеров</RequestBackLink>

      <header className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 flex-1">
          <div className="mb-2.5 flex flex-wrap items-center gap-2.5 text-[13px] text-proc-muted">
            <span className="rounded-[10px] bg-proc-tint px-2.5 py-0.5 font-semibold text-proc-accent">
              {request.category_name ?? "Заявка"}
            </span>
            {published ? <span>Опубликована {published}</span> : null}
          </div>
          <h1 className="text-[32px] font-bold leading-[1.15] tracking-[-0.02em] text-proc-ink [overflow-wrap:anywhere]">
            {request.title || request.text}
          </h1>
        </div>

        <span className={`rounded-[12px] px-3 py-1 text-[13px] font-semibold ${
          status.tone === "green" ? "bg-proc-success text-proc-success-ink" : "bg-proc-neutral text-proc-secondary"
        }`}>
          {status.label}
        </span>
      </header>

      <div className="mt-4 grid items-start gap-6 @min-[844px]/request:grid-cols-[minmax(380px,460px)_minmax(0,1fr)]">
        <div className={`min-w-0 ${
          showForm ? "@min-[844px]/request:sticky @min-[844px]/request:top-6" : ""
        }`}>
          <LeftRequestCard
            request={request}
            tab={leftTab}
            onTabChange={(nextTab) => {
              if (nextTab === "chat" && leftTab !== "chat") {
                const oldest = messages.find(isUnread);
                setDivider(oldest ? { id: oldest.id, count: Math.max(unreadChat, unreadIds.size) } : null);
                void loadMessages();
              }
              setLeftTab(nextTab);
            }}
            messages={messages}
            compact={showForm}
            loading={chatLoading}
            error={chatError}
            onRetry={() => void loadMessages()}
            hasOlder={hasOlder}
            onLoadOlder={loadOlderMessages}
            unreadChat={unreadChat}
            divider={divider}
            unreadIds={unreadIds}
            onMessagesSeen={markMessagesSeen}
            chatDraft={chatDraft}
            sendingChat={sendingChat}
            replyTo={replyTo}
            designerTyping={designerTyping.typing}
            onChatDraft={(value) => {
              setChatDraft(value);
              if (value.trim() && threadCompanyId !== null && requestId !== null && request.status === "open") {
                sendProcurementTyping(requestId, threadCompanyId);
              }
            }}
            onReplyTo={setReplyTo}
            onSendChat={handleSendChat}
            onSaveEdit={saveChatEdit}
          />
        </div>

        <div className="flex min-w-0 flex-col gap-4">
          {error ? <ErrorCard text={error.message} onRetry={() => void load()} /> : null}
          {showForm ? (
            <OfferForm
              key={offer ? `edit-${offer.id}` : "new"}
              request={request}
              onSaved={saved}
              onCancel={editing ? cancelEdit : undefined}
              cancelHref={editing ? detailHref : undefined}
            />
          ) : offer ? (
            <OfferSummary
              offer={offer}
              past={!open && !accepted}
              action={open ? (
                <div className="flex flex-wrap gap-2.5">
                  {accepted ? null : (
                    <button
                      type="button"
                      onClick={() => void withdraw()}
                      disabled={withdrawing}
                      className={SECONDARY_BUTTON}
                    >
                      <Icon name="undo" className="text-lg" />
                      {withdrawing ? "Отзываем…" : "Отозвать"}
                    </button>
                  )}
                  <Link prefetch={false} href={editHref} className={PRIMARY_BUTTON}>
                    <Icon name="edit" className="text-lg" />
                    Изменить предложение
                  </Link>
                </div>
              ) : undefined}
            />
          ) : (
            <EmptyCard
              title="Приём предложений завершён"
              text="Дизайнер больше не принимает предложения по этой заявке."
            />
          )}
        </div>
      </div>
    </PageColumn>
  );
}

const FOCUS = "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-proc-accent";
const BUTTON = `inline-flex min-h-11 items-center justify-center gap-2 rounded-[12px] px-4 text-sm font-semibold transition-colors active:scale-[0.98] ${FOCUS}`;
const PRIMARY_BUTTON = `${BUTTON} bg-proc-accent text-white hover:bg-proc-accent/90`;
const SECONDARY_BUTTON = `${BUTTON} border border-proc-border bg-proc-card text-proc-ink hover:bg-proc-neutral disabled:opacity-50`;

function RequestBackLink({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <Link
      prefetch={false}
      href={href}
      className={`inline-flex min-h-11 items-center gap-2 self-start text-sm font-semibold text-proc-secondary hover:underline active:text-proc-accent ${FOCUS}`}
    >
      <Icon name="chevron_left" className="text-lg" />
      {children}
    </Link>
  );
}

function isUnread(message: ProcurementMessage) {
  return message.sender_role === "designer" && message.read_at === null;
}

const PUBLISHED = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric",
  month: "long",
  timeZone: "Europe/Moscow",
});
const PUBLISHED_YEAR = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric",
  month: "long",
  year: "numeric",
  timeZone: "Europe/Moscow",
});

function publishedLabel(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const sameYear = date.getFullYear() === new Date().getFullYear();
  return (sameYear ? PUBLISHED : PUBLISHED_YEAR)
    .format(date)
    .replace(/\s*г\.$/, "");
}

function LeftRequestCard({
  request,
  tab,
  onTabChange,
  messages,
  compact,
  loading,
  error,
  onRetry,
  hasOlder,
  onLoadOlder,
  unreadChat,
  divider,
  unreadIds,
  onMessagesSeen,
  chatDraft,
  sendingChat,
  replyTo,
  designerTyping,
  onChatDraft,
  onReplyTo,
  onSendChat,
  onSaveEdit,
}: {
  request: CompanyRequest;
  tab: "task" | "chat";
  onTabChange: (tab: "task" | "chat") => void;
  messages: ProcurementMessage[];
  compact: boolean;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  hasOlder: boolean;
  onLoadOlder: () => Promise<void>;
  unreadChat: number;
  divider: { id: number; count: number } | null;
  unreadIds: ReadonlySet<number>;
  onMessagesSeen: (throughId: number) => void;
  chatDraft: string;
  sendingChat: boolean;
  replyTo: { text: string; who: string } | null;
  designerTyping: boolean;
  onChatDraft: (value: string) => void;
  onReplyTo: (reply: { text: string; who: string } | null) => void;
  onSendChat: (files: UploadedFile[]) => Promise<boolean>;
  onSaveEdit: (message: ProcurementMessage, text: string) => Promise<boolean>;
}) {
  const designer = request.contact.name ?? request.specialist.full_name;
  const chosen = request.my_offer?.status === "accepted";
  const phone = chosen ? request.contact.phone : null;
  const unreadLabel = (count: number) => plural(count, "новое сообщение", "новых сообщения", "новых сообщений");

  return (
    <section
      aria-label="Заявка и дизайнер"
      className="flex flex-col overflow-hidden rounded-[18px] border border-proc-border bg-proc-card text-proc-ink"
    >
      <div className="flex flex-col gap-4 border-b border-proc-divider p-4 md:px-5 md:pt-5">
        <div className="flex items-center gap-3.5">
          <Avatar url={request.specialist.avatar_url} name={designer} />
          <div className="min-w-0 flex-1">
            <p className="text-base font-bold [overflow-wrap:anywhere]">
              {designer}{" "}
              <span className="text-[13px] font-normal text-proc-muted">· дизайнер</span>
            </p>
            {phone ? (
              <a
                href={telHref(phone)}
                aria-label={`Позвонить дизайнеру: ${phone}`}
                className={`inline-flex min-h-11 items-center gap-1.5 rounded-lg text-[13px] font-semibold text-proc-accent hover:underline ${FOCUS}`}
              >
                <Icon name="call" className="text-base" />
                {phone}
              </a>
            ) : chosen ? null : (
              <p className="mt-0.5 text-[13px] text-proc-muted">Телефон откроется после выбора</p>
            )}
          </div>
        </div>

        <div
          role="tablist"
          aria-label="Разделы карточки заявки"
          className="grid grid-cols-2 gap-1 rounded-[12px] bg-proc-neutral p-1"
          onKeyDown={(event) => {
            if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
            event.preventDefault();
            const nextTab = event.key === "Home" ? "task" : event.key === "End" ? "chat" : tab === "task" ? "chat" : "task";
            onTabChange(nextTab);
            event.currentTarget.querySelector<HTMLButtonElement>(`#request-tab-${nextTab}`)?.focus();
          }}
        >
          {(["task", "chat"] as const).map((id) => (
            <button
              key={id}
              id={`request-tab-${id}`}
              type="button"
              role="tab"
              aria-controls={`request-panel-${id}`}
              aria-selected={tab === id}
              tabIndex={tab === id ? 0 : -1}
              onClick={() => onTabChange(id)}
              className={`flex min-h-11 items-center justify-center gap-2 rounded-[9px] text-sm font-semibold transition-colors active:scale-[0.98] ${FOCUS} ${
                tab === id ? "bg-proc-card text-proc-ink shadow-sm" : "text-proc-secondary hover:bg-proc-card/60"
              }`}
            >
              {id === "task" ? "Задача" : "Обсуждение"}
              {id === "chat" && unreadChat > 0 ? (
                <span
                  aria-label={unreadLabel(unreadChat)}
                  className="rounded-[10px] bg-proc-tint px-2 py-0.5 text-xs font-semibold tabular-nums text-proc-accent"
                >
                  {unreadChat > 99 ? "99+" : unreadChat}
                </span>
              ) : null}
            </button>
          ))}
        </div>
      </div>

      <div id="request-panel-task" role="tabpanel" aria-labelledby="request-tab-task" hidden={tab !== "task"}>
        {tab === "task" ? (
          <>
            <div className="p-4 md:p-5">
              <h2 className="mb-1.5 text-[13px] font-semibold text-proc-muted">Задача от дизайнера</h2>
              <p className="whitespace-pre-line text-base leading-snug [overflow-wrap:anywhere]">{request.text}</p>
            </div>

            <dl className="m-0 grid grid-cols-2 gap-2.5 border-t border-proc-divider p-4 md:p-5">
              <Fact icon="category" label="Категория">{request.category_name ?? "Не указана"}</Fact>
              <Fact icon="location_on" label="Город">{request.city_name ?? "Не указан"}</Fact>
              <Fact icon="payments" label="Бюджет">
                {request.budget_kopecks ? `до ${money(request.budget_kopecks)}` : "Не указан"}
              </Fact>
              <Fact icon="event" label="Нужно к">
                {request.deadline ? deadlineLabel(request.deadline, new Date().getFullYear()) : "Без срока"}
              </Fact>
            </dl>
            <RequestFiles files={request.files} />
          </>
        ) : null}
      </div>

      <div id="request-panel-chat" role="tabpanel" aria-labelledby="request-tab-chat" hidden={tab !== "chat"}>
        {tab === "chat" ? (
          <>
            {error ? <ErrorCard text={error} onRetry={onRetry} /> : null}
            <div className={`flex flex-col ${compact ? "h-[448px]" : "h-[492px]"}`}>
              <ChatThread
                messages={messages}
                me="company"
                peerName={designer}
                loading={loading}
                closed={request.status !== "open"}
                peerTyping={designerTyping}
                emptyText={error ? "" : "Уточните детали у дизайнера до или после отправки предложения."}
                placeholder="Сообщение"
                inputLabel="Сообщение дизайнеру"
                draft={chatDraft}
                onDraft={onChatDraft}
                replyTo={replyTo}
                onReplyTo={onReplyTo}
                sending={sendingChat}
                onSend={onSendChat}
                uploadBase={COMPANY_API}
                onSaveEdit={onSaveEdit}
                hasOlder={hasOlder}
                onLoadOlder={onLoadOlder}
                unreadFromId={divider?.id}
                unreadLabel={divider ? unreadLabel(divider.count) : undefined}
                unreadIds={unreadIds}
                onMessagesSeen={onMessagesSeen}
                multiline
              />
            </div>
          </>
        ) : null}
      </div>
    </section>
  );
}

/**
 * Файлы дизайнера в карточке заявки. Фото открываются тем же просмотром, что у дизайнера
 * и в своих позициях предложения (`Lightbox`: листается, закрывается жестом и Escape), а не
 * ссылкой в новой вкладке, где фото терялось среди вкладок. PDF показывает браузер: в
 * просмотр фотографий он не помещается.
 */
function RequestFiles({ files }: { files: ProjectFile[] }) {
  const images = files.filter((file) => file.kind === "image");
  const pdfs = files.filter((file) => file.kind === "pdf");
  const [viewing, setViewing] = useState<number | null>(null);
  if (files.length === 0) return null;

  return (
    <div className="flex flex-col gap-3 border-t border-proc-divider p-4 md:p-5">
      <h3 className="text-[13px] font-bold text-proc-ink">
        Файлы от дизайнера
        <span className="ml-1.5 font-normal text-proc-muted">{files.length}</span>
      </h3>
      {images.length > 0 ? (
        <ul className="m-0 grid list-none grid-cols-3 gap-2 p-0 sm:grid-cols-4">
          {images.map((file, index) => (
            <li key={file.id}>
              <button
                type="button"
                onClick={() => setViewing(index)}
                className="group relative block aspect-square w-full overflow-hidden rounded-[12px] bg-proc-neutral ring-1 ring-proc-border focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-proc-accent"
              >
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={file.thumbnail_url ?? file.url}
                  alt={file.original_name}
                  loading="lazy"
                  className="size-full object-cover transition-transform duration-base ease-out group-hover:scale-105"
                />
                <span className="sr-only">Открыть {file.original_name}</span>
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      <Lightbox
        state={viewing === null ? null : { images: images.map((file) => file.url), index: viewing }}
        onIndexChange={setViewing}
        onClose={() => setViewing(null)}
      />
      {pdfs.length > 0 ? (
        <ul className="m-0 flex list-none flex-col gap-1.5 p-0">
          {pdfs.map((file) => (
            <li key={file.id}>
              <a
                href={file.url}
                target="_blank"
                rel="noreferrer"
                className="flex items-center gap-3 rounded-[12px] border border-proc-border bg-proc-card px-3 py-2.5 transition-colors hover:bg-proc-neutral"
              >
                <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-proc-error-ring text-[10px] font-extrabold text-proc-error">
                  PDF
                </span>
                <span className="min-w-0 flex-1 truncate text-sm font-semibold text-proc-ink">
                  {file.original_name}
                </span>
                <span className="shrink-0 text-xs tabular-nums text-proc-muted">
                  {sizeLabel(file.size_bytes)}
                </span>
              </a>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

function sizeLabel(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1).replace(".", ",")} МБ`;
  return `${Math.max(1, Math.round(bytes / 1024))} КБ`;
}

function Fact({
  icon,
  label,
  children,
}: {
  icon: IconName;
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex min-w-0 flex-col gap-0.5 rounded-[12px] bg-proc-page px-3 py-2.5">
      <dt className="flex items-center gap-1 text-[11px] font-medium text-proc-muted">
        <Icon name={icon} className="shrink-0 text-sm text-proc-muted" />
        {label}
      </dt>
      <dd className="m-0 text-sm font-bold text-proc-ink [overflow-wrap:anywhere]">
        {children}
      </dd>
    </div>
  );
}
