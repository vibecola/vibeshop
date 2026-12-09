"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { tablistKeyDown } from "@/components/cabinet/tablist";
import { Icon } from "@/components/icons";
import { ChatThread } from "@/components/procurement-chat/ChatThread";
import { money, plural } from "@/lib/format";
import { motionMs, prefersReducedMotion } from "@/lib/motion";
import type {
  Offer,
  ProcurementMessage,
  ProcurementThreadSummary,
  ProjectRequest,
} from "@/lib/procurement";
import {
  agoLabel,
  deadlineLabel,
  offerTermsText,
  offerTotalText,
  REQUEST_TEXT_MAX,
  requestState,
  rewardText,
  sortOffers,
} from "@/lib/procurement-logic";

import { CategoryChip } from "./RequestBits";
import { InlineText } from "./InlineText";
import { OfferItemRow } from "./OfferCard";
import type { OfferActionName } from "./RequestSheets";
import { ProcPill, requestBadgeTone, RowMenu } from "./ui";
import { useRequestChat } from "./useRequestChat";
import { useThreadTyping } from "./useProcurementSignals";

/**
 * Панель заявки справа от списка (Project.dc.html): две вкладки, «Предложения» и «Чаты».
 * Чаты — список компаний, писавших по заявке или приславших предложение; из него открывается
 * ветка. На телефоне та же панель — шторка поверх страницы.
 */

export type PanelTab = "offers" | "chats";

/** Что открыто в панели: заявка, вкладка и, во вкладке «Чаты», ветка компании. */
export type PanelView = { requestId: number; tab: PanelTab; companyId: number | null };

/** Предложение показывает первые товары, остальные — по кнопке. */
const ITEMS_SHOWN = 3;

export type RequestActions = {
  onText: (text: string) => Promise<boolean>;
  onCategory: () => void;
  onSplit: () => void;
  onCompare: () => void;
  onClose: () => void;
  onReopen: () => void;
  onRemove: () => void;
};

/** Компания в списке чатов заявки: ветка, если переписка уже есть, и предложение, если пришло. */
export type ChatEntry = {
  companyId: number;
  name: string;
  logoUrl: string | null;
  thread: ProcurementThreadSummary | null;
  offer: Offer | null;
};

export function chatEntries(
  request: ProjectRequest,
  threads: Map<string, ProcurementThreadSummary>,
): ChatEntry[] {
  const byCompany = new Map<number, ChatEntry>();
  for (const thread of threads.values()) {
    if (thread.request_id !== request.id) continue;
    byCompany.set(thread.company_id, {
      companyId: thread.company_id,
      name: thread.company_name,
      logoUrl: thread.company_logo_url,
      thread,
      offer: null,
    });
  }
  for (const offer of request.offers) {
    const known = byCompany.get(offer.company.id);
    if (known) known.offer = offer;
    else
      byCompany.set(offer.company.id, {
        companyId: offer.company.id,
        name: offer.company.name,
        logoUrl: offer.company.logo_url,
        thread: null,
        offer,
      });
  }
  // Непрочитанные сверху, дальше свежая переписка, внизу компании, с которыми ещё не говорили.
  return [...byCompany.values()].sort((a, b) => {
    const unread = (b.thread?.unread_count ? 1 : 0) - (a.thread?.unread_count ? 1 : 0);
    if (unread) return unread;
    return (b.thread?.last_message_at ?? "").localeCompare(a.thread?.last_message_at ?? "");
  });
}

export function initialsOf(name: string): string {
  const parts = name.trim().split(/\s+/);
  if (parts.length >= 2) return `${parts[0].charAt(0)}${parts[1].charAt(0)}`.toUpperCase();
  return name.trim().slice(0, 2).toUpperCase() || "К";
}

const TIME_FMT = new Intl.DateTimeFormat("ru-RU", {
  timeZone: "Europe/Moscow",
  hour: "2-digit",
  minute: "2-digit",
});

function chatTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const ago = agoLabel(iso);
  return ago === "сегодня" ? TIME_FMT.format(date) : ago;
}

function Avatar({
  id,
  name,
  logoUrl,
  className,
}: {
  id: number;
  name: string;
  logoUrl: string | null;
  className: string;
}) {
  return (
    <span
      aria-hidden
      className={`flex shrink-0 items-center justify-center overflow-hidden font-bold ${requestBadgeTone(id)} ${className}`}
    >
      {logoUrl ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={logoUrl} alt="" className="size-full object-cover" />
      ) : (
        initialsOf(name)
      )}
    </span>
  );
}

export function RequestPanel({
  request,
  view,
  phone,
  editable,
  threads,
  newIds,
  busy,
  splitting,
  actions,
  onView,
  onClose,
  onAct,
  onHistory,
  onMessagesRead,
  onMessageSent,
}: {
  request: ProjectRequest;
  view: PanelView;
  /** Шторка вместо колонки. */
  phone: boolean;
  /** Проект открыт: решать по предложениям и править заявку можно. */
  editable: boolean;
  threads: Map<string, ProcurementThreadSummary>;
  newIds: Set<number>;
  busy: boolean;
  splitting: boolean;
  actions: RequestActions;
  onView: (view: PanelView) => void;
  onClose: () => void;
  onAct: (offer: Offer, action: OfferActionName) => void;
  onHistory: (offer: Offer) => void;
  onMessagesRead: (requestId: number, companyId: number, count: number) => void;
  onMessageSent: (msg: ProcurementMessage) => void;
}) {
  const sheet = usePanelSheet(phone, onClose);
  const box = useRef<HTMLElement>(null);
  const threadOpen = view.tab === "chats" && view.companyId !== null;

  // Панель стоит под шапкой проекта. На низком окне поле ввода открытой ветки уходило под
  // нижний край: доводим панель до видимой части один раз при открытии ветки.
  useLayoutEffect(() => {
    const panel = box.current;
    const scroller = panel?.closest("main");
    if (phone || !threadOpen || !panel || !scroller) return;
    const { top } = scroller.getBoundingClientRect();
    const visibleBottom = top + scroller.clientHeight;
    const rect = panel.getBoundingClientRect();
    if (rect.bottom > visibleBottom) scroller.scrollTop += Math.ceil(rect.bottom - visibleBottom);
    else if (rect.top < top) scroller.scrollTop -= Math.ceil(top - rect.top);
  }, [phone, threadOpen, view.companyId, request.id]);
  const closed = !editable || request.is_closed || Boolean(request.is_replaced);
  const state = requestState(request);
  const entries = chatEntries(request, threads);
  const unread = entries.reduce((sum, entry) => sum + (entry.thread?.unread_count ?? 0), 0);
  const offers = sortOffers(request.offers, newIds);
  const freshOffers = offers.filter(
    (offer) => offer.status === "sent" && (offer.is_new || newIds.has(offer.id)),
  ).length;
  // На телефоне переписка — своя шторка поверх заявки, и вкладка под ней не меняется: «назад»
  // возвращает туда, откуда открыли чат.
  const current =
    view.companyId !== null && (phone || view.tab === "chats")
      ? (entries.find((entry) => entry.companyId === view.companyId) ?? null)
      : null;
  // Пока шторка переписки уезжает, ей нужна та же компания: `current` к этому времени уже снят.
  const [lastChat, setLastChat] = useState<ChatEntry | null>(current);
  if (current && current.companyId !== lastChat?.companyId) setLastChat(current);
  const chatShown = current ?? lastChat;
  const closeChat = () => onView({ requestId: request.id, tab: view.tab, companyId: null });

  const tabs: { id: PanelTab; label: string; badge: number; muted: number }[] = [
    { id: "offers", label: "Предложения", badge: freshOffers, muted: offers.length },
    { id: "chats", label: "Чаты", badge: unread, muted: entries.length },
  ];

  const menuItems = [
    ...(request.offers.length > 1 ? [{ label: "Сравнить предложения", onClick: actions.onCompare }] : []),
    ...(closed
      ? []
      : [
          {
            label: "Разбить на отдельные заявки",
            hint: "Если в тексте несколько товаров",
            onClick: actions.onSplit,
          },
          { label: "Закрыть заявку", onClick: actions.onClose },
          ...(request.offers.length === 0
            ? [{ label: "Удалить", danger: true, onClick: actions.onRemove }]
            : []),
        ]),
    ...(editable && request.is_closed && !request.is_replaced
      ? [{ label: "Открыть заявку снова", onClick: actions.onReopen }]
      : []),
  ];

  const head = (
    <div className="flex flex-col gap-3 px-5 pt-[18px]">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0 flex-1 pt-1">
          {closed ? (
            <p className="[overflow-wrap:anywhere] text-lg font-bold leading-snug text-[#141821]">
              {request.text}
            </p>
          ) : (
            <InlineText
              value={request.text}
              onSave={actions.onText}
              ariaLabel="Текст заявки"
              maxLength={REQUEST_TEXT_MAX}
              disabled={busy}
              textClassName="text-lg font-bold leading-snug text-[#141821]"
            />
          )}
        </div>
        {menuItems.length > 0 ? (
          <RowMenu label={`Действия с заявкой: ${request.text}`} disabled={busy} items={menuItems} />
        ) : null}
        {phone ? null : (
          <button
            type="button"
            onClick={onClose}
            aria-label="Закрыть заявку в панели"
            className="flex size-11 shrink-0 items-center justify-center rounded-[10px] pointer-fine:size-10 text-[#5E6577] transition-colors md:hover:bg-[#F1F3F6]"
          >
            <Icon name="close" className="text-lg" />
          </button>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {request.category_name || !closed ? (
          <CategoryChip
            state={state === "determining" ? "pending" : request.category_id === null ? "missing" : "set"}
            name={request.category_name}
            onClick={closed ? undefined : actions.onCategory}
            disabled={busy}
            wrap
          />
        ) : null}
        {request.is_replaced ? <ProcPill tone="gray">Разделена</ProcPill> : null}
        {request.is_closed && !request.is_replaced ? <ProcPill tone="gray">Закрыта</ProcPill> : null}
        {splitting ? (
          <span role="status" className="text-xs font-semibold text-[#0B63E5]">
            Разбираем заявку…
          </span>
        ) : null}
      </div>
      <div
        role="tablist"
        aria-label="Разделы заявки"
        onKeyDown={tablistKeyDown}
        className="flex gap-5 border-b border-[#EEF0F3]"
      >
        {tabs.map((tab) => {
          const on = view.tab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={on}
              onClick={() => onView({ requestId: request.id, tab: tab.id, companyId: null })}
              className={`-mb-px flex h-11 pointer-fine:h-10 items-center gap-1.5 border-b-2 text-sm font-semibold transition-colors ${
                on ? "border-[#0B63E5] text-[#141821]" : "border-transparent text-[#5E6577] md:hover:text-[#141821]"
              }`}
            >
              {tab.label}
              {tab.badge > 0 ? (
                <span className="inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-[#0B63E5] px-1.5 text-[11px] font-bold tabular-nums text-white">
                  {tab.badge}
                </span>
              ) : tab.muted > 0 ? (
                <span className="text-xs font-medium tabular-nums text-[#8A90A0]">{tab.muted}</span>
              ) : null}
            </button>
          );
        })}
      </div>
    </div>
  );

  const body =
    view.tab === "offers" ? (
      <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto bg-[#FAFBFC] px-4 py-3.5">
        <div className="flex flex-wrap items-center justify-between gap-2 text-[13px] text-[#5E6577]">
          <span>
            {request.companies_count === null
              ? "Подбираем компании"
              : request.companies_count === 0
                ? "В категории пока нет компаний"
                : `Заявку получили ${plural(request.companies_count, "компания", "компании", "компаний")}`}
            {offers.length > 0 ? (
              <>
                {" "}· ответили <b className="text-[#141821]">{offers.length}</b>
              </>
            ) : null}
          </span>
          {offers.length > 1 ? <span>Сначала новые</span> : null}
        </div>
        {offers.length === 0 ? (
          <div className="rounded-[14px] border border-dashed border-[#D5D9E2] bg-white px-4 py-8 text-center">
            <p className="text-sm font-semibold text-[#141821]">Предложений пока нет</p>
            <p className="mt-1 text-[13px] text-[#5E6577]">
              {request.companies_count === 0
                ? "Компаний в этой категории пока нет. Попробуйте выбрать другую категорию."
                : "Здесь появятся ответы компаний на заявку."}
            </p>
          </div>
        ) : (
          offers.map((offer) => {
            const thread = threads.get(`${request.id}:${offer.company.id}`) ?? null;
            return (
              <OfferTile
                key={offer.id}
                offer={offer}
                fresh={offer.is_new || newIds.has(offer.id)}
                closed={closed}
                busy={busy}
                unread={thread?.unread_count ?? 0}
                messages={thread?.messages_count ?? 0}
                onAct={(action) => onAct(offer, action)}
                onHistory={() => onHistory(offer)}
                onChat={() =>
                  onView({ requestId: request.id, tab: phone ? view.tab : "chats", companyId: offer.company.id })
                }
              />
            );
          })
        )}
      </div>
    ) : current && !phone ? (
      <ChatView
        key={`${request.id}:${current.companyId}`}
        requestId={request.id}
        entry={current}
        closed={closed}
        liveCount={current.thread?.messages_count ?? 0}
        phone={phone}
        onBack={() => onView({ requestId: request.id, tab: "chats", companyId: null })}
        onMessagesRead={onMessagesRead}
        onMessageSent={onMessageSent}
      />
    ) : (
      <div className="min-h-0 flex-1 overflow-y-auto px-2 py-1.5">
        {entries.length === 0 ? (
          <p className="px-3 py-8 text-center text-[13px] text-[#5E6577]">
            Здесь появятся вопросы компаний по заявке. Написать компании можно, когда она ответит.
          </p>
        ) : (
          <ul className="m-0 list-none p-0">
            {entries.map((entry) => (
              <li key={entry.companyId}>
                <ChatRow
                  requestId={request.id}
                  entry={entry}
                  onOpen={() => onView({ requestId: request.id, tab: "chats", companyId: entry.companyId })}
                />
              </li>
            ))}
          </ul>
        )}
      </div>
    );

  if (phone) {
    // Переписка на телефоне — отдельная шторка во весь экран поверх заявки: выезжает снизу и
    // уезжает обратно по «назад». Текст заявки с правкой, меню, категория и вкладки остаются
    // в шторке заявки под ней: над перепиской им места нет. Шапка шторки и есть шапка чата.
    return (
      <>
        <BottomSheet open={sheet.open} onClose={sheet.close} title="Заявка" followKeyboard>
          {/* Шторка `followKeyboard` задаёт себе высоту, панель её заполняет: +2rem — отступы
              тела шторки, снятые `-my-4`. Шторка называет только «Заявка»: текст и категория
              стоят в шапке панели, где их можно править, и второй раз их не повторяем. */}
          <div className="-mx-4 -my-4 flex h-[calc(100%+2rem)] flex-col overflow-hidden bg-white [&>div:first-child]:pt-2 [.kb-open_&>div:first-child]:hidden">
            {head}
            {body}
          </div>
        </BottomSheet>
        <BottomSheet
          open={sheet.open && current !== null}
          onClose={sheet.close}
          title={chatShown?.name ?? "Чат"}
          subtitle={chatShown ? offerSummary(chatShown.offer) : undefined}
          onBack={closeChat}
          backLabel="Назад к заявке"
          followKeyboard
          fullScreen
        >
          <div className="-mx-4 -my-4 flex h-[calc(100%+2rem)] flex-col overflow-hidden bg-white">
            {chatShown ? (
              <ChatView
                key={`${request.id}:${chatShown.companyId}`}
                requestId={request.id}
                entry={chatShown}
                closed={closed}
                liveCount={chatShown.thread?.messages_count ?? 0}
                phone
                onBack={closeChat}
                onMessagesRead={onMessagesRead}
                onMessageSent={onMessageSent}
              />
            ) : null}
          </div>
        </BottomSheet>
      </>
    );
  }

  return (
    <section
      ref={box}
      aria-label={`Заявка: ${request.text}`}
      className="flex h-[min(780px,calc(var(--app-h)-3rem))] flex-col overflow-hidden rounded-2xl border border-[#E6E8EE] bg-white"
    >
      {head}
      {body}
    </section>
  );
}

function OfferTile({
  offer,
  fresh,
  closed,
  busy,
  unread,
  messages,
  onAct,
  onHistory,
  onChat,
}: {
  offer: Offer;
  fresh: boolean;
  closed: boolean;
  busy: boolean;
  unread: number;
  messages: number;
  onAct: (action: OfferActionName) => void;
  onHistory: () => void;
  onChat: () => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const [rewardShown, setRewardShown] = useState(false);
  const won = offer.status === "accepted";
  const rejected = offer.status === "rejected";
  const rest = offer.items.length - ITEMS_SHOWN;
  const shown = expanded || rest <= 0 ? offer.items : offer.items.slice(0, ITEMS_SHOWN);
  const count = plural(offer.items.length, "товар", "товара", "товаров");
  const total = offerTotalText(offer.items, money);
  const reward = rewardText(offer.reward_kind, offer.reward_value, money);
  const terms = offerTermsText(offer);
  const arrived = agoLabel(offer.created_at);

  return (
    <article
      data-offer-id={offer.id}
      aria-label={offer.company.name}
      className={`flex shrink-0 flex-col overflow-hidden rounded-[14px] border bg-white transition-[border-color,box-shadow] duration-base data-[offer-highlight]:border-[#0B63E5] data-[offer-highlight]:shadow-[0_0_0_3px_rgba(11,99,229,0.18)] ${
        won ? "border-[#7CC596]" : "border-[#E6E8EE]"
      } ${rejected ? "opacity-75" : ""}`}
    >
      <div className="flex items-center gap-2.5 px-3.5 pb-2.5 pt-3.5">
        <Avatar id={offer.company.id} name={offer.company.name} logoUrl={offer.company.logo_url} className="size-10 rounded-[10px] text-[13px]" />
        <div className="min-w-0 flex-1">
          <p className="truncate text-[15px] font-semibold text-[#141821]">{offer.company.name}</p>
          <p className="text-xs text-[#7A8193]">
            {count}
            {arrived ? ` · ${arrived}` : ""}
          </p>
        </div>
        {won ? (
          <ProcPill tone="green">Выбрано</ProcPill>
        ) : rejected ? (
          <ProcPill tone="gray">Отклонено</ProcPill>
        ) : offer.is_changed ? (
          <button
            type="button"
            onClick={onHistory}
            aria-label={`Изменено, история изменений: ${offer.company.name}`}
            className="shrink-0"
          >
            <ProcPill tone="amber">Изменено ›</ProcPill>
          </button>
        ) : fresh ? (
          <ProcPill tone="blue">Новое</ProcPill>
        ) : null}
      </div>

      {offer.changed_after_accept || offer.is_outdated ? (
        <div className="flex flex-wrap gap-1.5 px-3.5 pb-2">
          {offer.changed_after_accept ? <ProcPill tone="amber">Дополнено после выбора</ProcPill> : null}
          {offer.is_outdated ? <ProcPill tone="gray">Заявка обновлена</ProcPill> : null}
        </div>
      ) : null}

      <div className="divide-y divide-[#F0F2F5] border-t border-[#F0F2F5]">
        {shown.map((item, index) => (
          <OfferItemRow
            key={`${item.product_id ?? "c"}-${index}`}
            item={item}
            budget={null}
            quantityValue={null}
            link
          />
        ))}
      </div>
      {!expanded && rest > 0 ? (
        <button
          type="button"
          onClick={() => setExpanded(true)}
          className="h-11 pointer-fine:h-9 border-t border-[#F0F2F5] px-3.5 text-left text-[13px] font-semibold text-[#0B63E5] md:hover:bg-[#F7F9FC]"
        >
          Ещё {plural(rest, "товар", "товара", "товаров")}
        </button>
      ) : null}

      <div className="flex items-baseline justify-between gap-3 border-t border-[#EEF0F3] bg-[#F7F8FA] px-3.5 py-2.5">
        <span className="text-[13px] text-[#5E6577]">Итого · {count}</span>
        <span className="text-lg font-bold tabular-nums text-[#141821]">{total ?? "Цена по запросу"}</span>
      </div>

      <dl className="m-0 grid grid-cols-[110px_minmax(0,1fr)] gap-x-2 gap-y-1.5 px-3.5 py-2.5 text-[13px]">
        <dt className="text-[#5E6577]">Поставка</dt>
        <dd className="m-0 text-[#141821]">
          {offer.delivery_date ? `до ${deadlineLabel(offer.delivery_date, new Date().getFullYear())}` : "не указана"}
        </dd>
        {terms ? (
          <>
            <dt className="text-[#5E6577]">Условия</dt>
            <dd className="m-0 whitespace-pre-line [overflow-wrap:anywhere] text-[#141821]">{terms}</dd>
          </>
        ) : null}
        <dt className="text-[#5E6577]">Менеджер</dt>
        <dd className="m-0 [overflow-wrap:anywhere] text-[#141821]">
          {offer.manager_name} ·{" "}
          <a href={`tel:${offer.manager_phone}`} className="whitespace-nowrap font-semibold text-[#0B4FB8] hover:underline">
            {offer.manager_phone}
          </a>
        </dd>
        {reward ? (
          <>
            <dt className="text-[#5E6577]">Вознаграждение</dt>
            <dd className="m-0">
              {/* Скрыто по умолчанию: дизайнер может смотреть предложения при клиенте. */}
              {rewardShown ? <b className="mr-2 font-semibold text-[#17663A]">{reward}</b> : null}
              <button
                type="button"
                onClick={() => setRewardShown((value) => !value)}
                aria-expanded={rewardShown}
                className="text-[13px] font-semibold text-[#0B63E5] md:hover:text-[#0851BE]"
              >
                {rewardShown ? "Скрыть" : "Показать"}
              </button>
            </dd>
          </>
        ) : null}
      </dl>

      {won ? (
        <div className="mx-3.5 flex items-center gap-2 rounded-[10px] bg-[#E5F5EA] px-3 py-2.5 text-[13px] text-[#17663A]">
          <Icon name="check" className="shrink-0 text-base" />
          <span>
            <b>Выбрано.</b> Компания увидит ваш телефон
          </span>
        </div>
      ) : null}

      <div className="flex gap-2 px-3.5 pb-3.5 pt-3">
        <button
          type="button"
          onClick={onChat}
          aria-label={`Чат с ${offer.company.name}${unread ? `, новых: ${unread}` : ""}`}
          className="flex h-11 pointer-fine:h-10 shrink-0 items-center gap-1.5 rounded-[10px] border border-[#D5D9E2] bg-white px-2.5 text-[13px] font-semibold text-[#3A4050] transition-colors md:hover:bg-[#F4F5F8]"
        >
          <Icon name="chat" className="text-base" />
          {messages > 0 ? <span className="tabular-nums">{messages}</span> : null}
          {unread > 0 ? <span className="size-2 rounded-full bg-[#0B63E5]" /> : null}
        </button>
        {closed ? null : won ? (
          <button
            type="button"
            disabled={busy}
            onClick={() => onAct("unaccept")}
            className="h-11 pointer-fine:h-10 flex-1 rounded-[10px] border border-[#D5D9E2] bg-white text-sm font-semibold text-[#141821] transition-colors disabled:opacity-50 md:hover:bg-[#F4F5F8]"
          >
            Снять выбор
          </button>
        ) : rejected ? (
          <button
            type="button"
            disabled={busy}
            onClick={() => onAct("unreject")}
            className="h-11 pointer-fine:h-10 flex-1 rounded-[10px] border border-[#D5D9E2] bg-white text-sm font-semibold text-[#141821] transition-colors disabled:opacity-50 md:hover:bg-[#F4F5F8]"
          >
            Вернуть
          </button>
        ) : (
          <>
            <button
              type="button"
              disabled={busy}
              onClick={() => onAct("reject")}
              className="h-11 pointer-fine:h-10 flex-1 rounded-[10px] border border-[#D5D9E2] bg-white text-sm font-medium text-[#141821] transition-colors disabled:opacity-50 md:hover:bg-[#F4F5F8]"
            >
              Не подходит
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => onAct("accept")}
              className="h-11 pointer-fine:h-10 flex-1 rounded-[10px] bg-[#0B63E5] text-sm font-semibold text-white transition-colors disabled:opacity-50 md:hover:bg-[#0851BE]"
            >
              Выбрать
            </button>
          </>
        )}
      </div>
    </article>
  );
}

function ChatRow({
  requestId,
  entry,
  onOpen,
}: {
  requestId: number;
  entry: ChatEntry;
  onOpen: () => void;
}) {
  const typing = useThreadTyping(requestId, entry.companyId, "company").typing;
  const unread = entry.thread?.unread_count ?? 0;
  const preview = entry.thread
    ? `${entry.thread.last_sender_role === "designer" ? "Вы: " : ""}${entry.thread.last_message_text || "Вложение"}`
    : entry.offer
      ? "Прислала предложение. Напишите первым"
      : "";
  return (
    <button
      type="button"
      onClick={onOpen}
      className="flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left transition-colors md:hover:bg-[#F4F5F8]"
    >
      <Avatar id={entry.companyId} name={entry.name} logoUrl={entry.logoUrl} className="size-11 rounded-full text-[15px]" />
      <span className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="flex items-baseline gap-2">
          <span className={`min-w-0 flex-1 truncate text-[15px] text-[#141821] ${unread ? "font-bold" : "font-medium"}`}>
            {entry.name}
          </span>
          {entry.thread ? (
            <span className={`shrink-0 text-xs ${unread ? "text-[#0B63E5]" : "text-[#7A8193]"}`}>
              {chatTime(entry.thread.last_message_at)}
            </span>
          ) : null}
        </span>
        <span className="flex items-center gap-2">
          {typing ? (
            <span className="min-w-0 flex-1 text-sm italic text-[#0B63E5]">печатает…</span>
          ) : (
            <span className={`min-w-0 flex-1 truncate text-sm ${unread ? "text-[#3A4050]" : "text-[#7A8193]"}`}>
              {preview}
            </span>
          )}
          {unread > 0 ? (
            <span
              aria-label={`Непрочитанных: ${unread}`}
              className="inline-flex h-[22px] min-w-[22px] shrink-0 items-center justify-center rounded-full bg-[#0B63E5] px-1.5 text-xs font-bold tabular-nums text-white"
            >
              {unread}
            </span>
          ) : null}
        </span>
      </span>
    </button>
  );
}

/** Что компания прислала по заявке: подпись под её именем в шапке переписки. */
function offerSummary(offer: Offer | null): string {
  return offer
    ? `${plural(offer.items.length, "товар", "товара", "товаров")} в предложении`
    : "ещё без предложения";
}

function ChatView({
  requestId,
  entry,
  closed,
  liveCount,
  phone,
  onBack,
  onMessagesRead,
  onMessageSent,
}: {
  requestId: number;
  entry: ChatEntry;
  closed: boolean;
  liveCount: number;
  phone: boolean;
  onBack: () => void;
  onMessagesRead: (requestId: number, companyId: number, count: number) => void;
  onMessageSent: (msg: ProcurementMessage) => void;
}) {
  const chat = useRequestChat({
    requestId,
    companyId: entry.companyId,
    closed,
    liveCount,
    onMessagesRead,
    onMessageSent,
  });
  const status = chat.peerTyping ? "печатает…" : offerSummary(entry.offer);

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {/* На телефоне эту строку заменяет шапка шторки: вторая строка над перепиской. */}
      <div
        className={`${phone ? "hidden" : "flex"} items-center gap-2.5 border-b border-[#EEF0F3] px-3 py-2.5 [.kb-open_&]:hidden`}
      >
        <button
          type="button"
          onClick={onBack}
          aria-label="Назад к списку чатов"
          className="flex size-11 shrink-0 items-center justify-center rounded-lg pointer-fine:size-9 text-[#3A4050] transition-colors md:hover:bg-[#F1F3F6]"
        >
          <Icon name="arrow_back" className="text-lg" />
        </button>
        <Avatar id={entry.companyId} name={entry.name} logoUrl={entry.logoUrl} className="size-9 rounded-full text-[13px]" />
        <div className="min-w-0">
          <p className="truncate text-[15px] font-semibold text-[#141821]">{entry.name}</p>
          <p className={`text-xs ${chat.peerTyping ? "text-[#0B63E5]" : "text-[#7A8193]"}`}>{status}</p>
        </div>
      </div>
      <ChatThread
        messages={chat.messages}
        me="designer"
        peerName={entry.name}
        loading={chat.loading}
        closed={closed}
        peerTyping={chat.peerTyping}
        emptyText="Напишите компании, чтобы уточнить детали, наличие или доставку по этой заявке."
        placeholder="Сообщение"
        inputLabel={`Сообщение для ${entry.name}`}
        draft={chat.draft}
        onDraft={chat.typeDraft}
        replyTo={chat.replyTo}
        onReplyTo={chat.setReplyTo}
        sending={chat.sending}
        onSend={chat.send}
        uploadBase="/api/procurement"
        atScreenBottom={phone}
        hasOlder={chat.hasOlder}
        onLoadOlder={chat.loadOlder}
        onSaveEdit={chat.saveEdit}
        className="min-h-0 flex-1"
      />
    </div>
  );
}

/**
 * Панель на телефоне — шторка, а показывается она монтированием: родитель ставит заявку и
 * снимает её. Смонтированная сразу открытой, шторка появлялась бы рывком, поэтому она рождается
 * закрытой и открывается через два кадра, а на закрытии сперва уезжает и только потом отдаёт
 * `onClose`.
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

