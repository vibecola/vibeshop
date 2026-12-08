"use client";

import Link from "next/link";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { usePhone } from "@/components/cabinet/usePhone";
import { Icon } from "@/components/icons";
import { money, plural } from "@/lib/format";
import { motionMs, prefersReducedMotion } from "@/lib/motion";
import {
  loadOfferHistory,
  editRequestMessage,
  loadRequestMessages,
  mergeLatest,
  prependOlder,
  sendRequestMessage,
  type Offer,
  type OfferItem,
  type OfferRevision,
  type ProcurementMessage,
  type UploadedFile,
} from "@/lib/procurement";
import {
  changeLine,
  deadlineLabel,
  discountText,
  itemPriceText,
  offerTermsText,
  offerTotalText,
  revisionTitle,
  rewardText,
} from "@/lib/procurement-logic";

import { ChatThread } from "@/components/procurement-chat/ChatThread";
import { useSupportEvents } from "@/components/support/useSupportSocket";
import { useToast } from "@/components/ui/Toast";
import { sendProcurementTyping } from "@/lib/support-socket";

import { CustomCover, CustomItemDetails } from "./CustomItemDetails";
import type { OfferActionName } from "./OffersBlock";
import { BTN_LINE, BTN_PRIMARY, ProcPill, requestBadgeTone } from "./ui";
import { useThreadTyping } from "./useProcurementSignals";

export type PanelTab = "offer" | "history" | "chat";

export type ActivePanelTarget = {
  requestId: number;
  requestNum: number;
  requestText: string;
  companyId: number;
  companyName: string;
  companyLogoUrl: string | null;
  offer: Offer | null;
  closed: boolean;
  tab: PanelTab;
};

const DAY_FMT = new Intl.DateTimeFormat("ru-RU", {
  timeZone: "Europe/Moscow",
  day: "numeric",
  month: "short",
});
const TIME_FMT = new Intl.DateTimeFormat("ru-RU", {
  timeZone: "Europe/Moscow",
  hour: "2-digit",
  minute: "2-digit",
});

function formatTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return `${DAY_FMT.format(date).replace(".", "")}, ${TIME_FMT.format(date)}`;
}

function initialsOf(name: string): string {
  const parts = name.trim().split(/\s+/);
  if (parts.length >= 2) {
    return `${parts[0].charAt(0)}${parts[1].charAt(0)}`.toUpperCase();
  }
  return name.trim().slice(0, 2).toUpperCase() || "К";
}

/**
 * Боковая панель предложения и обсуждения (ProjectV2.dc.html / MDOffer.dc.html):
 * три вкладки — «Предложение», «Изменения» и «Обсуждение» (личный чат с компанией по заявке).
 * На телефоне открывается выезжающей снизу шторкой.
 */
export function OfferDiscussionPanel({
  target,
  liveCount = 0,
  onClose,
  onTabChange,
  onAct,
  onMessagesRead,
  onMessageSent,
  busy,
}: {
  target: ActivePanelTarget;
  /**
   * Сколько сообщений в ветке по последней сводке проекта. Выросло — компания написала,
   * пока панель открыта: ветка перечитывается, а не ждёт, пока её откроют заново.
   */
  liveCount?: number;
  onClose: () => void;
  onTabChange: (tab: PanelTab) => void;
  onAct: (offer: Offer, action: OfferActionName) => void;
  onMessagesRead?: (requestId: number, companyId: number, count: number) => void;
  onMessageSent?: (msg: ProcurementMessage) => void;
  busy: boolean;
}) {
  const isPhone = usePhone({ clientOnly: true });
  const sheet = usePanelSheet(isPhone, onClose);
  const { offer, companyId, companyName, companyLogoUrl, requestId, requestNum, requestText, closed } =
    target;
  const activeTab: PanelTab = offer ? target.tab : "chat";
  const desktopPanel = useRef<HTMLElement>(null);

  useLayoutEffect(() => {
    const panel = desktopPanel.current;
    const scroller = panel?.closest("main");
    if (isPhone || activeTab !== "chat" || !panel || !scroller) return;

    const { top } = scroller.getBoundingClientRect();
    const visibleBottom = top + scroller.clientHeight;
    const { top: panelTop, bottom: panelBottom } = panel.getBoundingClientRect();

    // Панель расположена под шапкой проекта. На низком окне доводим её
    // до видимого края один раз при открытии ветки.
    if (panelBottom > visibleBottom) {
      scroller.scrollTop += Math.ceil(panelBottom - visibleBottom);
    } else if (panelTop < top) {
      scroller.scrollTop -= Math.ceil(top - panelTop);
    }
  }, [activeTab, companyId, isPhone, requestId]);

  const avatarTone = requestBadgeTone(companyId);

  const [revisions, setRevisions] = useState<OfferRevision[] | null>(null);
  const [revError, setRevError] = useState<string | null>(null);
  const [messages, setMessages] = useState<ProcurementMessage[]>([]);
  const [loadingChat, setLoadingChat] = useState(false);
  const [hasOlder, setHasOlder] = useState(false);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [replyTo, setReplyTo] = useState<{ text: string; who: string } | null>(null);
  // «Компания печатает…» в этой ветке; точки снимаются, как только пришла её реплика.
  const peer = useThreadTyping(requestId, companyId, "company");
  const toast = useToast();
  const onMessagesReadRef = useRef(onMessagesRead);
  onMessagesReadRef.current = onMessagesRead;

  useEffect(() => {
    setReplyTo(null);
    setDraft("");
  }, [requestId, companyId]);

  useEffect(() => {
    if (!offer) {
      setRevisions(null);
      return;
    }
    let stale = false;
    setRevisions(null);
    setRevError(null);
    loadOfferHistory(offer.id).then(
      (res) => {
        if (!stale) setRevisions(res.revisions);
      },
      (err: Error) => {
        if (!stale) setRevError(err.message);
      },
    );
    return () => {
      stale = true;
    };
  }, [offer]);

  // Своя отметка, а не `messages.length`: эффект чтения не должен зависеть от того, что он же
  // и записывает. Совпало со сводкой — читать нечего.
  const loadedCount = useRef(-1);
  const [reloadTick, setReloadTick] = useState(0);
  useEffect(() => {
    if (loadedCount.current >= 0 && liveCount > loadedCount.current) {
      setReloadTick((tick) => tick + 1);
    }
  }, [liveCount]);

  useEffect(() => {
    loadedCount.current = -1;
  }, [requestId, companyId]);

  // Компания поправила сообщение: число реплик то же, и `liveCount` правку не заметит.
  useSupportEvents((event) => {
    if (event.event !== "procurement.request.changed") return;
    if (event.data.request_id === requestId && event.data.reason === "message_edited") {
      setReloadTick((tick) => tick + 1);
    }
  });

  useEffect(() => {
    let stale = false;
    // Скелет только на первом чтении ветки: перечитывание по сигналу не гасит ленту.
    if (loadedCount.current < 0) setLoadingChat(true);
    loadRequestMessages(requestId, companyId)
      .then((res) => {
        if (stale) return;
        // Приходит последняя страница. Первое чтение ветки берёт её как есть; перечитывание по
        // сигналу кладёт её поверх загруженного, и догруженное листанием вверх не пропадает.
        const first = loadedCount.current < 0;
        setMessages((prev) => (first ? res.messages : mergeLatest(prev, res.messages)));
        if (first) setHasOlder(Boolean(res.has_more));
        const total = res.total ?? res.messages.length;
        if (total > loadedCount.current && !first) peer.clear();
        loadedCount.current = total;
        onMessagesReadRef.current?.(requestId, companyId, total);
      })
      .catch(() => {
        if (!stale && loadedCount.current < 0) {
          setMessages([]);
          setHasOlder(false);
        }
      })
      .finally(() => {
        if (!stale) setLoadingChat(false);
      });
    return () => {
      stale = true;
    };
  }, [requestId, companyId, reloadTick]);

  async function loadOlder() {
    const first = messages[0];
    if (!first) return;
    try {
      const res = await loadRequestMessages(requestId, companyId, first.id);
      setMessages((prev) => prependOlder(prev, res.messages));
      setHasOlder(Boolean(res.has_more));
    } catch (failure) {
      toast((failure as Error).message, "error");
    }
  }

  async function saveEdit(message: ProcurementMessage, text: string): Promise<boolean> {
    try {
      const saved = await editRequestMessage(requestId, companyId, message.id, text);
      setMessages((prev) => prev.map((item) => (item.id === saved.id ? saved : item)));
      return true;
    } catch (failure) {
      toast((failure as Error).message, "error");
      return false;
    }
  }

  function typeDraft(value: string) {
    setDraft(value);
    // Пустое поле — не «печатает»: стёр текст, значит передумал.
    if (value.trim() && !closed) sendProcurementTyping(requestId, companyId);
  }

  async function handleSend(files: UploadedFile[]): Promise<boolean> {
    const text = draft.trim();
    if ((!text && files.length === 0) || sending) return false;
    setSending(true);
    try {
      const created = await sendRequestMessage(requestId, companyId, {
        text,
        quote_text: replyTo?.text ?? null,
        quote_sender: replyTo?.who ?? null,
        files,
      });
      setMessages((prev) => [...prev, created]);
      loadedCount.current = Math.max(loadedCount.current, 0) + 1;
      setDraft("");
      setReplyTo(null);
      onMessageSent?.(created);
      return true;
    } catch (failure) {
      // Черновик и вложения остаются в поле: отправить можно ещё раз, ничего не выбирая заново.
      toast((failure as Error).message, "error");
      return false;
    } finally {
      setSending(false);
    }
  }

  const tabs: { id: PanelTab; label: string; count: number }[] = offer
    ? [
        { id: "offer", label: "Предложение", count: 0 },
        {
          id: "history",
          label: "Изменения",
          count: revisions ? revisions.length : offer.changes_count,
        },
        { id: "chat", label: "Обсуждение", count: messages.length },
      ]
    : [{ id: "chat", label: "Обсуждение", count: messages.length }];

  const totalText = offer
    ? offerTotalText(offer.items, money) ??
      (offer.items[0] ? itemPriceText(offer.items[0], money) : null)
    : null;
  const won = offer?.status === "accepted";
  const rejected = offer?.status === "rejected";

  const content = (
    <div className="flex h-full min-h-0 flex-col bg-white">
      <header className="flex flex-col gap-3 border-b border-[#EDF0F3] px-4 pt-4">
        <div className="flex items-center gap-2.5">
          <span
            className={`flex size-10 shrink-0 items-center justify-center overflow-hidden rounded-full text-[13px] font-extrabold ${avatarTone}`}
          >
            {companyLogoUrl ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={companyLogoUrl} alt="" className="size-full object-cover" />
            ) : (
              initialsOf(companyName)
            )}
          </span>
          <div className="min-w-0 flex-1">
            <p className="truncate text-base font-bold text-[#14171F]">{companyName}</p>
            <p className="truncate text-xs text-[#4B5563]">
              {requestText}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Закрыть панель предложения"
            className="flex size-10 shrink-0 items-center justify-center rounded-[10px] text-[#374151] transition-colors hover:bg-[#EEF1F5]"
          >
            <Icon name="close" className="text-lg" />
          </button>
        </div>

        <div role="tablist" aria-label="Разделы предложения" className="grid grid-cols-3 gap-0.5">
          {tabs.map((tab) => {
            const on = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={on}
                onClick={() => onTabChange(tab.id)}
                className={`flex h-[42px] min-w-0 items-center justify-center gap-1 border-b-2 px-1.5 text-[13px] font-bold transition-colors ${
                  on
                    ? "border-[#0B63E5] text-[#0B63E5]"
                    : "border-transparent text-[#374151] hover:text-[#14171F]"
                }`}
              >
                <span className="truncate">{tab.label}</span>
                {tab.count > 0 ? (
                  <span
                    className={`inline-flex h-[18px] min-w-[18px] shrink-0 items-center justify-center rounded-full px-1 text-[11px] font-bold tabular-nums ${
                      on ? "bg-[#0B63E5] text-white" : "bg-[#E9EDF3] text-[#374151]"
                    }`}
                  >
                    {tab.count}
                  </span>
                ) : null}
              </button>
            );
          })}
        </div>
      </header>

      {activeTab === "offer" && offer ? (
        <OfferDetailsTab
          offer={offer}
          onGoHistory={() => onTabChange("history")}
        />
      ) : null}

      {activeTab === "history" && offer ? (
        <HistoryTab revisions={revisions} error={revError} />
      ) : null}

      {activeTab === "chat" ? (
        <ChatThread
          messages={messages}
          me="designer"
          peerName={companyName}
          loading={loadingChat}
          closed={closed}
          peerTyping={peer.typing}
          emptyText="Напишите компании, чтобы уточнить детали, наличие или доставку по этой заявке."
          placeholder="Сообщение"
          inputLabel={`Сообщение для ${companyName}`}
          draft={draft}
          onDraft={typeDraft}
          replyTo={replyTo}
          onReplyTo={setReplyTo}
          sending={sending}
          onSend={handleSend}
          uploadBase="/api/procurement"
          hasOlder={hasOlder}
          onLoadOlder={loadOlder}
          onSaveEdit={saveEdit}
          className="min-h-0 flex-1"
        />
      ) : null}

      {/* Во «Обсуждении» низ отдан полю ввода: на телефоне место и так впритык. Выбрать и
          отклонить можно на вкладке «Предложение» и в карточке предложения на экране. */}
      {offer && !closed && activeTab !== "chat" ? (
        <footer className="flex items-center gap-2 border-t border-[#EDF0F3] bg-white p-3 sm:px-4">
          {won ? (
            <button
              type="button"
              disabled={busy}
              onClick={() => onAct(offer, "unaccept")}
              className="flex h-12 flex-1 items-center justify-center gap-2 rounded-[14px] border border-[#A9D8B6] bg-[#E1F5E6] px-4 text-[15px] font-bold text-[#14602F] transition-colors hover:bg-[#D2EEDA] disabled:opacity-50"
            >
              <Icon name="check" className="text-base" />
              Выбрано · снять выбор
            </button>
          ) : rejected ? (
            <button
              type="button"
              disabled={busy}
              onClick={() => onAct(offer, "unreject")}
              className={`${BTN_LINE} h-12 flex-1`}
            >
              Вернуть предложение
            </button>
          ) : (
            <>
              <button
                type="button"
                disabled={busy}
                onClick={() => onAct(offer, "reject")}
                className="h-12 rounded-[14px] border border-[#DCE3EE] bg-white px-4 text-sm font-semibold text-[#14171F] transition-colors hover:bg-[#EEF1F5] disabled:opacity-50"
              >
                Отклонить
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => onAct(offer, "accept")}
                className="flex h-12 flex-1 items-center justify-center gap-1.5 rounded-[14px] bg-[#0B63E5] px-4 text-[15px] font-bold text-white transition-colors hover:bg-[#0956C9] disabled:opacity-50"
              >
                Выбрать{totalText ? ` · ${totalText}` : ""}
              </button>
            </>
          )}
        </footer>
      ) : null}
    </div>
  );

  if (isPhone) {
    return (
      <BottomSheet
        open={sheet.open}
        onClose={sheet.close}
        title={companyName}
        subtitle={requestText}
        followKeyboard
      >
        {/* Шторка `followKeyboard` задаёт себе высоту (до верхней зоны, а с клавиатурой — над
            ней), и обсуждение её заполняет: +2rem — отступы тела шторки, снятые `-my-4`. */}
        <div className="-mx-4 -my-4 flex h-[calc(100%+2rem)] flex-col overflow-hidden bg-white">
          {/* Одна вкладка — не выбор, а лишняя строка. С клавиатурой человек пишет в обсуждении,
              и ряд вкладок прячется, чтобы отдать место переписке. */}
          <div className={`border-b border-[#EDF0F3] px-3 pt-2 [.kb-open_&]:hidden ${tabs.length < 2 ? "hidden" : ""}`}>
            <div role="tablist" aria-label="Разделы предложения" className="grid grid-cols-3 gap-0.5">
              {tabs.map((tab) => {
                const on = activeTab === tab.id;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    role="tab"
                    aria-selected={on}
                    onClick={() => onTabChange(tab.id)}
                    className={`flex h-[42px] min-w-0 items-center justify-center gap-1 border-b-2 px-1 text-[13px] font-bold transition-colors ${
                      on
                        ? "border-[#0B63E5] text-[#0B63E5]"
                        : "border-transparent text-[#374151] hover:text-[#14171F]"
                    }`}
                  >
                    <span className="truncate">{tab.label}</span>
                    {tab.count > 0 ? (
                      <span
                        className={`inline-flex h-[18px] min-w-[18px] shrink-0 items-center justify-center rounded-full px-1 text-[11px] font-bold tabular-nums ${
                          on ? "bg-[#0B63E5] text-white" : "bg-[#E9EDF3] text-[#374151]"
                        }`}
                      >
                        {tab.count}
                      </span>
                    ) : null}
                  </button>
                );
              })}
            </div>
          </div>

          {activeTab === "offer" && offer ? (
            <OfferDetailsTab
              offer={offer}
              onGoHistory={() => onTabChange("history")}
            />
          ) : null}

          {activeTab === "history" && offer ? (
            <HistoryTab revisions={revisions} error={revError} />
          ) : null}

          {activeTab === "chat" ? (
            <ChatThread
              messages={messages}
              me="designer"
              peerName={companyName}
              loading={loadingChat}
              closed={closed}
              peerTyping={peer.typing}
              emptyText="Напишите компании, чтобы уточнить детали, наличие или доставку по этой заявке."
              placeholder="Сообщение"
              inputLabel={`Сообщение для ${companyName}`}
              draft={draft}
              onDraft={typeDraft}
              replyTo={replyTo}
              onReplyTo={setReplyTo}
              sending={sending}
              onSend={handleSend}
              uploadBase="/api/procurement"
              atScreenBottom
              hasOlder={hasOlder}
              onLoadOlder={loadOlder}
              onSaveEdit={saveEdit}
            />
          ) : null}

          {/* Во «Обсуждении» низ отдан полю ввода: на телефоне место и так впритык. Выбрать и
          отклонить можно на вкладке «Предложение» и в карточке предложения на экране. */}
      {offer && !closed && activeTab !== "chat" ? (
            <footer className="flex items-center gap-2 border-t border-[#EDF0F3] bg-white p-3">
              {won ? (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => onAct(offer, "unaccept")}
                  className="flex h-12 flex-1 items-center justify-center gap-2 rounded-[14px] border border-[#A9D8B6] bg-[#E1F5E6] px-4 text-[15px] font-bold text-[#14602F] transition-colors hover:bg-[#D2EEDA] disabled:opacity-50"
                >
                  <Icon name="check" className="text-base" />
                  Выбрано · снять выбор
                </button>
              ) : rejected ? (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => onAct(offer, "unreject")}
                  className={`${BTN_LINE} h-12 flex-1`}
                >
                  Вернуть предложение
                </button>
              ) : (
                <>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => onAct(offer, "reject")}
                    className="h-12 rounded-[14px] border border-[#DCE3EE] bg-white px-4 text-sm font-semibold text-[#14171F] transition-colors hover:bg-[#EEF1F5] disabled:opacity-50"
                  >
                    Отклонить
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => onAct(offer, "accept")}
                    className="flex h-12 flex-1 items-center justify-center gap-1.5 rounded-[14px] bg-[#0B63E5] px-4 text-[15px] font-bold text-white transition-colors hover:bg-[#0956C9] disabled:opacity-50"
                  >
                    Выбрать{totalText ? ` · ${totalText}` : ""}
                  </button>
                </>
              )}
            </footer>
          ) : null}
        </div>
      </BottomSheet>
    );
  }

  return (
    <section
      ref={desktopPanel}
      aria-label={`Предложение от ${companyName}`}
      className="flex h-[min(780px,calc(var(--app-h)-3rem))] flex-col overflow-hidden rounded-[22px] border border-[#E4E7EC] bg-white shadow-[0_1px_2px_rgba(16,24,40,0.04)]"
    >
      {content}
    </section>
  );
}

/**
 * Панель на телефоне — шторка, а показывается она монтированием: родитель ставит цель и
 * снимает её. `BottomSheet` выезжает переходом с `open: false` на `true`, а смонтированная
 * сразу открытой она появлялась рывком, без движения. Поэтому шторка рождается закрытой и
 * открывается через два кадра (как выезд сайдбара в `CabinetChrome`), а на закрытии сперва
 * уезжает вниз и только потом отдаёт `onClose`, иначе размонтирование обрубило бы движение.
 */
function usePanelSheet(isPhone: boolean, onClose: () => void) {
  const [open, setOpen] = useState(false);
  const timer = useRef<number | null>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;

  useEffect(() => {
    if (!isPhone) return;
    if (prefersReducedMotion()) {
      setOpen(true);
      return;
    }
    let inner = 0;
    const outer = requestAnimationFrame(() => {
      inner = requestAnimationFrame(() => setOpen(true));
    });
    return () => {
      cancelAnimationFrame(outer);
      cancelAnimationFrame(inner);
    };
  }, [isPhone]);

  useEffect(
    () => () => {
      if (timer.current !== null) window.clearTimeout(timer.current);
    },
    [],
  );

  const close = useCallback(() => {
    if (!isPhone || prefersReducedMotion()) {
      closeRef.current();
      return;
    }
    setOpen(false);
    if (timer.current !== null) return;
    // Шторка уезжает за `duration-slow`: столько же ждём, прежде чем снять её с экрана.
    timer.current = window.setTimeout(() => {
      timer.current = null;
      closeRef.current();
    }, motionMs("slow"));
  }, [isPhone]);

  return { open, close };
}

function OfferDetailsTab({
  offer,
  onGoHistory,
}: {
  offer: Offer;
  onGoHistory: () => void;
}) {
  const first = offer.items[0];
  const discount = first ? discountText(first, money) : null;
  const reward = rewardText(offer.reward_kind, offer.reward_value, money);
  const terms = offerTermsText(offer);
  const totalText =
    offerTotalText(offer.items, money) ??
    (first ? itemPriceText(first, money) : "По запросу");
  const grossKopecks = offer.items.reduce(
    (sum, item) => sum + (item.price_kopecks ?? item.final_price_kopecks ?? 0),
    0,
  );
  const year = new Date().getFullYear();

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3.5 overflow-y-auto p-4">
      {offer.changed_after_accept ? (
        <div className="flex flex-col gap-1.5 rounded-[14px] bg-[#FFF1DC] p-3 text-[13px] leading-snug text-[#5C3A00]">
          <strong className="text-sm font-bold">Изменено после вашего выбора</strong>
          <span>Компания обновила условия или состав после того, как вы выбрали предложение.</span>
          <button
            type="button"
            onClick={onGoHistory}
            className="mt-1 self-start rounded-lg bg-white px-2.5 py-1.5 text-xs font-bold text-[#5C3A00] shadow-2xs hover:bg-[#FFF9F0]"
          >
            Сравнить со снимком
          </button>
        </div>
      ) : null}

      <div className="flex flex-col gap-2.5">
        {offer.items.map((item, idx) => (
          <PanelItemCard key={`${item.product_id ?? "c"}-${idx}`} item={item} />
        ))}
      </div>

      <dl className="m-0 grid grid-cols-[130px_1fr] gap-x-2.5 gap-y-2.5 text-sm">
        {grossKopecks > 0 ? (
          <>
            <dt className="text-[#4B5563]">Цена</dt>
            <dd className="m-0 font-semibold tabular-nums text-[#14171F]">
              {money(grossKopecks)}
            </dd>
          </>
        ) : null}
        <dt className="text-[#4B5563]">Скидка</dt>
        <dd className="m-0 font-semibold text-[#14602F]">
          {discount ? `−${discount}` : "Без скидки"}
        </dd>
        <dt className="text-[#4B5563]">Итоговая цена</dt>
        <dd className="m-0 text-lg font-extrabold tabular-nums text-[#14171F]">
          {totalText}
        </dd>
        {reward ? (
          <>
            <dt className="text-[#4B5563]">Ваша комиссия</dt>
            <dd className="m-0 font-bold text-[#0B4FB8]">{reward}</dd>
          </>
        ) : null}
        {offer.delivery_date ? (
          <>
            <dt className="text-[#4B5563]">Срок поставки</dt>
            <dd className="m-0 font-semibold text-[#14171F]">
              до {deadlineLabel(offer.delivery_date, year)}
            </dd>
          </>
        ) : null}
        {terms ? (
          <>
            <dt className="text-[#4B5563]">Доставка и сервис</dt>
            <dd className="m-0 whitespace-pre-line leading-snug text-[#14171F]">
              {terms}
            </dd>
          </>
        ) : null}
        {offer.comment ? (
          <>
            <dt className="text-[#4B5563]">Комментарий</dt>
            <dd className="m-0 whitespace-pre-line leading-snug text-[#14171F]">
              {offer.comment}
            </dd>
          </>
        ) : null}
      </dl>

      <div className="mt-auto flex items-center gap-2.5 rounded-[14px] bg-[#F7F9FC] p-3 text-[13px] leading-snug text-[#374151]">
        <Icon name="lock" className="shrink-0 text-base text-[#374151]" />
        <span>
          Менеджер: <strong className="font-bold">{offer.manager_name}</strong> ·{" "}
          <a
            href={`tel:${offer.manager_phone}`}
            className="font-bold text-[#0B63E5] hover:underline"
          >
            {offer.manager_phone}
          </a>
          .{" "}
          {offer.status === "accepted"
            ? "У компании также открыт ваш номер."
            : "Ваш телефон откроется компании только после выбора предложения."}
        </span>
      </div>
    </div>
  );
}

function PanelItemCard({ item }: { item: OfferItem }) {
  const custom = item.kind === "custom";
  const filesCount = item.files.length;
  const photosCount = item.files.filter((f) => f.kind === "image").length;
  const pdfsCount = filesCount - photosCount;
  const filesLabel = [
    photosCount > 0 ? `${plural(photosCount, "фото", "фото", "фото")}` : null,
    pdfsCount > 0 ? `${pdfsCount} PDF` : null,
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <div className="flex gap-3 rounded-[14px] border border-[#EDF0F3] p-3">
      {custom ? (
        <CustomCover
          files={item.files}
          className="size-16 shrink-0 rounded-[12px] bg-[#EEF1F5]"
        />
      ) : item.image_url ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={item.image_url}
          alt=""
          loading="lazy"
          className="size-16 shrink-0 rounded-[12px] bg-[#EEF1F5] object-cover"
        />
      ) : (
        <span className="flex size-16 shrink-0 items-center justify-center rounded-[12px] bg-[#EEF1F5] text-[#6B7280]">
          <Icon name="image" className="text-xl" />
        </span>
      )}
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <span className="text-[11px] font-bold uppercase tracking-wider text-[#4B5563]">
          {custom
            ? `Свой товар${item.price_from ? " · цена от" : ""}`
            : "Из каталога"}
        </span>
        {!custom && item.is_live && item.product_id ? (
          <Link
            prefetch={false}
            href={`/expert/catalog/${item.product_id}`}
            className="text-sm font-bold leading-snug text-[#14171F] hover:text-[#0B63E5]"
          >
            {item.name}
          </Link>
        ) : (
          <span className="text-sm font-bold leading-snug text-[#14171F]">
            {item.name}
          </span>
        )}
        <div className="flex flex-wrap items-center gap-2 text-xs text-[#4B5563]">
          <span className="font-bold text-[#14171F]">
            {itemPriceText(item, money)}
          </span>
          {filesLabel ? <span>· {filesLabel}</span> : null}
          {!item.is_live ? (
            <ProcPill tone="gray">Снят с продажи</ProcPill>
          ) : null}
        </div>
        {custom ? (
          <CustomItemDetails description={item.description} files={item.files} />
        ) : null}
      </div>
    </div>
  );
}

function HistoryTab({
  revisions,
  error,
}: {
  revisions: OfferRevision[] | null;
  error: string | null;
}) {
  if (error) {
    return <div className="p-4 text-sm text-[#4B5563]">{error}</div>;
  }
  if (!revisions) {
    return (
      <div className="flex-1 p-4">
        <div className="h-36 animate-pulse rounded-2xl bg-[#F1F3F6]" />
      </div>
    );
  }
  if (revisions.length === 0) {
    return (
      <div className="p-4 text-sm text-[#4B5563]">
        Изменений по предложению пока не было.
      </div>
    );
  }
  return (
    <ol className="m-0 flex min-h-0 flex-1 list-none flex-col overflow-y-auto p-4">
      {revisions.map((rev, index) => {
        const isLast = index === revisions.length - 1;
        const dotColor =
          rev.kind === "updated"
            ? "bg-[#E07B00]"
            : rev.kind === "sent"
              ? "bg-[#0B63E5]"
              : "bg-[#8A94A3]";
        return (
          <li key={rev.id} className="flex gap-3">
            <span className="flex shrink-0 flex-col items-center">
              <span className={`mt-1 size-3 rounded-full ${dotColor}`} />
              {!isLast ? (
                <span className="min-h-6 w-0.5 flex-1 bg-[#E4E7EC]" />
              ) : null}
            </span>
            <div className="flex min-w-0 flex-1 flex-col gap-1 pb-4">
              <span className="text-xs text-[#4B5563]">
                {formatTime(rev.created_at)}
              </span>
              <span className="text-sm font-bold text-[#14171F]">
                {revisionTitle(rev.kind, isLast)}
              </span>
              {rev.changes.length === 0 ? (
                <span className="text-[13px] text-[#374151]">
                  {plural(rev.items.length, "товар", "товара", "товаров")}
                </span>
              ) : (
                rev.changes.map((change, cIdx) => {
                  const line = changeLine(change, money);
                  return (
                    <span
                      key={cIdx}
                      className="text-[13px] leading-snug text-[#374151]"
                    >
                      {line.heading}:{" "}
                      {line.was && line.now
                        ? `${line.was} → ${line.now}`
                        : (line.now ?? line.was)}
                    </span>
                  );
                })
              )}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

