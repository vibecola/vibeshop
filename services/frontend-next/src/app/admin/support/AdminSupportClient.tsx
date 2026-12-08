"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { usePhone } from "@/components/cabinet/usePhone";
import { useKeyboardInset } from "@/components/cabinet/useKeyboardInset";
import { Icon } from "@/components/icons";
import { SupportChat } from "@/components/support/SupportChat";
import { TicketRow } from "@/components/support/TicketRow";
import {
  ConfirmCloseSheet,
  ConfirmDeleteSheet,
  RevisionsSheet,
} from "@/components/support/sheets";
import {
  ConnectionNotice,
  KindBadge,
  StatusChip,
} from "@/components/support/ui";
import { useSupportEvents, useSupportStatus } from "@/components/support/useSupportSocket";
import { useTicketChat } from "@/components/support/useTicketChat";
import {
  ADMIN_BASE,
  assignTicket,
  claimTicket,
  closeTicket,
  fetchAdmins,
  fetchAdminTickets,
  fetchUnread,
  rewriteOfficial,
  saveNote,
  type AdminInfo,
  type AdminTicketDetail,
  type AdminTicketListItem,
  type SupportMessage,
  type UnreadCount,
} from "@/lib/support";
import { tablistKeyDown } from "@/components/cabinet/tablist";

/**
 * Очередь техподдержки — порт templates/admin/support.html и
 * admin_static/js/admin-support.js.
 *
 * Устройство то же, что у кабинетной стороны, и лента с композером — буквально
 * те же компоненты. Своего здесь ровно четыре вещи, и все четыре есть только у
 * администратора: разбивка бейджа, внутренняя заметка, история правок и
 * действия с самим обращением — взять, передать, закрыть.
 *
 * Кто чужой в переписке — автор обращения, а не «не я»: сообщение соседнего
 * администратора в счётчик непрочитанного не идёт, ровно как на сервере, где
 * счёт ведётся по `author_role`.
 */

const LIST_REFRESH_DEBOUNCE_MS = 400;
const LIST_POLL_MS = 30_000;

type Filter = "new" | "mine" | "all";

const FILTERS: [Filter, string][] = [
  ["new", "Новые"],
  ["mine", "Мои"],
  ["all", "Все"],
];

export function AdminSupportClient({ adminId }: { adminId: number }) {
  const [filter, setFilter] = useState<Filter>("new");
  const [tickets, setTickets] = useState<AdminTicketListItem[] | null>(null);
  const [listError, setListError] = useState(false);
  const [unread, setUnread] = useState<UnreadCount | null>(null);
  const [admins, setAdmins] = useState<AdminInfo[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);

  const [deleteFor, setDeleteFor] = useState<SupportMessage | null>(null);
  const [historyFor, setHistoryFor] = useState<SupportMessage | null>(null);
  // Открытое обращение на телефоне держится над клавиатурой; на широком экране она не мешает.
  const phone = usePhone({ clientOnly: true });
  const [transferring, setTransferring] = useState(false);
  const [closing, setClosing] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const status = useSupportStatus();

  const chat = useTicketChat<AdminTicketDetail>({
    base: ADMIN_BASE,
    ticketId: selectedId,
    peerRole: "user",
  });

  /* --------------------------------------------------------------- очередь */

  const loadList = useCallback(async (which: Filter) => {
    const data = await fetchAdminTickets(which);
    if (data === null) {
      setListError(true);
      return;
    }
    setListError(false);
    setTickets(data);
  }, []);

  const loadUnread = useCallback(async () => {
    const data = await fetchUnread(ADMIN_BASE);
    if (data) setUnread(data);
  }, []);

  useEffect(() => {
    setTickets(null);
    void loadList(filter);
  }, [filter, loadList]);

  useEffect(() => {
    void loadUnread();
    void fetchAdmins().then((data) => setAdmins(data ?? []));
  }, [loadUnread]);

  const refreshTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const scheduleRefresh = useCallback(() => {
    if (refreshTimer.current) clearTimeout(refreshTimer.current);
    refreshTimer.current = setTimeout(() => {
      void loadList(filter);
      void loadUnread();
    }, LIST_REFRESH_DEBOUNCE_MS);
  }, [filter, loadList, loadUnread]);

  useEffect(() => {
    return () => {
      if (refreshTimer.current) clearTimeout(refreshTimer.current);
    };
  }, []);

  useSupportEvents((event) => {
    // Администратору приходят события по ВСЕМ обращениям — очередь обязана
    // видеть чужие, иначе новое обращение появлялось бы только по F5.
    if (event.event === "unread.changed") {
      const count = event.data.count as number | undefined;
      if (typeof count === "number") {
        setUnread({
          count,
          new_tickets: event.data.new_tickets as number | undefined,
          unread_messages: event.data.unread_messages as number | undefined,
        });
      }
      scheduleRefresh();
      return;
    }
    if (
      event.event === "ticket.created" ||
      event.event === "ticket.updated" ||
      event.event === "message.created" ||
      event.event === "message.updated" ||
      event.event === "message.deleted"
    ) {
      scheduleRefresh();
    }
  });

  useEffect(() => {
    if (status.state === "online") return;
    const timer = setInterval(() => {
      void loadList(filter);
      void loadUnread();
    }, LIST_POLL_MS);
    return () => clearInterval(timer);
  }, [status.state, filter, loadList, loadUnread]);

  /* -------------------------------------------------------- адрес и «назад» */

  useEffect(() => {
    const fromUrl = () => {
      const raw = new URLSearchParams(window.location.search).get("ticket");
      const parsed = raw ? Number(raw) : NaN;
      setSelectedId(Number.isInteger(parsed) && parsed > 0 ? parsed : null);
    };
    fromUrl();
    window.addEventListener("popstate", fromUrl);
    return () => window.removeEventListener("popstate", fromUrl);
  }, []);

  const openTicket = useCallback((id: number) => {
    setActionError(null);
    setSelectedId(id);
    const url = new URL(window.location.href);
    url.searchParams.set("ticket", String(id));
    window.history.pushState({ ticket: id }, "", url);
  }, []);

  const closeDetail = useCallback(() => {
    if (window.history.state?.ticket) {
      window.history.back();
      return;
    }
    // Пришли прямой ссылкой с `?ticket=` — своего шага в истории нет, и адрес
    // чистится руками: иначе F5 снова открыл бы закрытое обращение.
    const url = new URL(window.location.href);
    url.searchParams.delete("ticket");
    window.history.replaceState(null, "", url);
    setSelectedId(null);
  }, []);

  /* ------------------------------------------------------------- обращение */

  const ticket = chat.ticket;
  const listRow = tickets?.find((item) => item.id === selectedId) ?? null;
  const assignedTo = ticket?.assigned_to ?? listRow?.assigned_to ?? null;
  const mine = assignedTo === adminId;
  useKeyboardInset(phone && selectedId !== null);
  const isClosed = (ticket?.status ?? listRow?.status) === "closed";

  async function onClaim(): Promise<void> {
    if (selectedId === null) return;
    setActionError(null);
    const result = await claimTicket(selectedId);
    if (!result.ok) {
      setActionError(result.error);
      // Обращение уже взяли: очередь обязана показать это сразу, иначе кнопка
      // «принять» останется на экране и человек нажмёт её ещё раз.
      if (result.taken) {
        chat.reload();
        void loadList(filter);
      }
      return;
    }
    chat.reload();
    void loadList(filter);
    void loadUnread();
  }

  async function onAssign(targetId: number): Promise<void> {
    if (selectedId === null) return;
    setTransferring(false);
    const failure = await assignTicket(selectedId, targetId);
    if (failure) {
      setActionError(failure);
      return;
    }
    setActionError(null);
    chat.reload();
    void loadList(filter);
    void loadUnread();
  }

  async function onClose(): Promise<void> {
    if (selectedId === null) return;
    const ok = await closeTicket(ADMIN_BASE, selectedId);
    if (!ok) {
      setActionError("Не удалось закрыть обращение");
      return;
    }
    setActionError(null);
    chat.reload();
    void loadList(filter);
  }

  /**
   * Почему композера может не быть. Отвечать в обращении разрешено только его
   * исполнителю (`_require_assignee` на сервере), и подменять эту проверку
   * клиентской подсказкой нельзя: поле, из которого отправка вернёт 403, — это
   * поле, обещающее то, чего не будет. Поэтому вместо него стоит либо кнопка
   * «принять в работу», либо строка «ведёт такой-то». Закрытое обращение и своё — у самого
   * мессенджера: строка «закрыто» и поле ввода.
   */
  const notMineFooter = (() => {
    if (isClosed || mine) return undefined;
    if (assignedTo === null) {
      return (
        <div className="border-t border-neutral-border bg-white p-4">
          <button
            type="button"
            onClick={() => void onClaim()}
            className="flex w-full items-center justify-center gap-2 rounded-lg bg-primary px-4 py-3 text-sm font-bold text-white transition-colors hover:bg-primary-dark"
          >
            <Icon name="task_alt" className="text-lg" />
            Принять в работу
          </button>
          <p className="mt-2 text-center text-xs text-neutral-text-secondary">
            Пока обращение никем не занято, автор не видит вторых галочек: читать
            его пока некому.
          </p>
        </div>
      );
    }
    return (
      <div className="flex items-center justify-center gap-2 border-t border-neutral-border bg-background-light px-4 py-4 text-sm text-neutral-text-secondary">
        <Icon name="lock" className="text-base" />
        Ведёт {ticket?.assignee_name ?? "другой администратор"} — отвечать может только он.
      </div>
    );
  })();

  /* --------------------------------------------------------------- разметка */

  return (
    <div className="flex min-h-0 flex-1 bg-background-light">
      <aside
        className={`flex min-h-0 w-full flex-col border-r border-gray-200 bg-white md:w-[340px] md:shrink-0 lg:w-[400px] ${
          selectedId !== null ? "hidden md:flex" : "flex"
        }`}
      >
        <div className="px-4 pb-2 pt-4">
          <h1 className="text-[22px] font-bold leading-tight tracking-[-0.01em] text-neutral-text">
            Тех. поддержка
          </h1>
          {/* Разбивка, а не одно число: «новое обращение» и «ответили в моём» —
              разные поводы открыть раздел, и суммой они неразличимы. Оба числа
              персональные: чужое прочтение чужого обращения на них не влияет. */}
          <div className="mt-1 flex flex-wrap items-center gap-2 text-[11.5px]">
            {unread?.new_tickets ? (
              <span className="inline-flex items-center gap-1 rounded-full bg-error-bg px-2 py-0.5 font-bold text-error-text">
                {unread.new_tickets} новых
              </span>
            ) : null}
            {unread?.unread_messages ? (
              <span className="inline-flex items-center gap-1 rounded-full bg-primary/10 px-2 py-0.5 font-bold text-primary">
                {unread.unread_messages} непрочитанных
              </span>
            ) : null}
            {!unread?.new_tickets && !unread?.unread_messages ? (
              <span className="text-neutral-text-secondary">Всё разобрано</span>
            ) : null}
          </div>

          <div className="mt-3 flex gap-1 rounded-lg bg-[#f0f2f4] p-1" role="tablist"
      onKeyDown={tablistKeyDown}>
            {FILTERS.map(([value, label]) => (
              <button
                key={value}
                type="button"
                role="tab"
                aria-selected={filter === value}
                onClick={() => setFilter(value)}
                className={`min-h-10 flex-1 rounded-md px-3 py-1.5 text-sm font-bold transition-colors md:min-h-0 ${
                  filter === value
                    ? "bg-white text-neutral-text shadow-sm"
                    : "text-neutral-text-secondary"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        <div className="custom-scrollbar min-h-0 flex-1 overflow-y-auto">
          {tickets === null ? (
            <QueueSkeleton />
          ) : listError ? (
            <p className="px-4 py-10 text-center text-sm text-neutral-text-secondary">
              Не удалось загрузить очередь.
            </p>
          ) : tickets.length === 0 ? (
            <p className="px-6 py-12 text-center text-sm text-neutral-text-secondary">
              {filter === "new"
                ? "Новых обращений нет."
                : filter === "mine"
                  ? "У вас нет обращений в работе."
                  : "Обращений нет."}
            </p>
          ) : (
            tickets.map((item) => (
              <TicketRow
                key={item.id}
                title={item.title}
                status={item.status}
                lastMessageAt={item.last_message_at}
                preview={item.last_message_preview}
                previewAuthor={item.last_message_author_role}
                mineRole="admin"
                peerLabel={item.author_name || "Автор"}
                unread={item.unread_count}
                active={item.id === selectedId}
                onClick={() => openTicket(item.id)}
                author={{ name: item.author_name, kind: item.author_kind }}
                assignee={
                  item.assigned_to === null
                    ? null
                    : item.assigned_to === adminId
                      ? "ведёте вы"
                      : (admins.find((a) => a.id === item.assigned_to)?.name ?? "занято")
                }
              />
            ))
          )}
        </div>
      </aside>

      {selectedId === null ? (
        <section className="hidden flex-1 items-center justify-center md:flex">
          <div className="max-w-xs text-center">
            <Icon name="support_agent" className="text-5xl text-neutral-text-secondary/30" />
            <p className="mt-2 text-sm text-neutral-text-secondary">
              Выберите обращение из очереди.
            </p>
          </div>
        </section>
      ) : (
        /* На телефоне обращение — слой во весь экран, с клавиатурой — на видимой области
           (`useKeyboardInset`), как у кабинета. */
        <section className="fixed inset-x-0 top-[var(--kb-top,0px)] bottom-[var(--vv-bottom)] z-50 flex h-[var(--kb-sheet-h)] flex-col bg-background-light md:static md:z-auto md:h-auto md:min-h-0 md:flex-1">
          <header className="border-b border-neutral-border bg-white px-2 py-2.5 pt-[calc(0.625rem+env(safe-area-inset-top))] md:px-4 md:pt-2.5">
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={closeDetail}
                aria-label="Назад к очереди"
                className="flex size-9 shrink-0 items-center justify-center rounded-lg text-neutral-text-secondary transition-colors hover:bg-gray-100 md:hidden"
              >
                <Icon name="arrow_back" className="text-2xl" />
              </button>

              <div className="min-w-0 flex-1">
                <h2 className="truncate text-[15px] font-bold leading-tight text-neutral-text">
                  {ticket?.title ?? listRow?.title ?? "Обращение"}
                </h2>
                <div className="mt-0.5 flex items-center gap-1.5 overflow-hidden whitespace-nowrap text-[11px] text-neutral-text-secondary">
                  <span className="truncate">
                    {ticket?.author_name ?? listRow?.author_name ?? "—"}
                  </span>
                  {ticket ? <KindBadge kind={ticket.author_kind} /> : null}
                  <span aria-hidden="true">·</span>
                  <span className="truncate">
                    {assignedTo === null
                      ? "никем не занято"
                      : mine
                        ? "ведёте вы"
                        : `ведёт ${ticket?.assignee_name ?? "другой администратор"}`}
                  </span>
                </div>
              </div>

              {ticket ? <StatusChip status={ticket.status} /> : null}

              {mine && !isClosed ? (
                /* Одни кнопки на обе ширины: на телефоне только значки 44px,
                   на широком экране рядом подписи. Раньше блок был
                   `hidden md:flex`, и с телефона нельзя было ни передать, ни
                   закрыть обращение. */
                <div className="flex shrink-0 gap-0.5 md:gap-2">
                  <button
                    type="button"
                    onClick={() => setTransferring(true)}
                    aria-label="Передать"
                    title="Передать другому администратору"
                    className="flex size-11 items-center justify-center gap-1 rounded-lg text-neutral-text-secondary transition-colors hover:bg-gray-50 md:size-auto md:border md:border-neutral-border md:px-3 md:py-1.5 md:text-xs md:font-bold"
                  >
                    <Icon name="manage_accounts" className="text-2xl md:text-base" />
                    <span className="hidden md:inline">Передать</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setClosing(true)}
                    aria-label="Закрыть обращение"
                    title="Закрыть обращение"
                    className="flex size-11 items-center justify-center gap-1 rounded-lg text-neutral-text-secondary transition-colors hover:bg-gray-50 md:size-auto md:border md:border-neutral-border md:px-3 md:py-1.5 md:text-xs md:font-bold"
                  >
                    <Icon name="check" className="text-2xl md:text-base" />
                    <span className="hidden md:inline">Закрыть</span>
                  </button>
                </div>
              ) : null}
            </div>
          </header>

          {ticket ? (
            <NotePanel
              ticketId={ticket.id}
              note={ticket.internal_note}
              editable={mine && !isClosed}
              assigneeName={ticket.assignee_name}
              onSaved={(note) =>
                chat.setTicket((prev) => (prev ? { ...prev, internal_note: note } : prev))
              }
            />
          ) : null}

          <ConnectionNotice state={status.state} reason={status.reason} />

          {chat.error || actionError ? (
            <p className="bg-error-bg px-4 py-2 text-xs text-error-text" role="alert">
              {actionError ?? chat.error}
            </p>
          ) : null}

          <SupportChat
            base={ADMIN_BASE}
            ticketId={selectedId}
            chat={chat}
            peerName={ticket?.author_name ?? "Автор"}
            placeholder="Сообщение"
            inputLabel="Ответ автору обращения"
            closedNotice={isClosed ? "Обращение закрыто." : null}
            footer={notMineFooter}
            // Отмечать прочитанным может любой администратор, даже заглянувший: это ЕГО
            // позиция чтения. На галочки автора она не влияет — их двигает только исполнитель.
            onMarked={() => {
              chat.acknowledgeRead();
              void loadUnread();
            }}
            onDelete={setDeleteFor}
            onHistory={setHistoryFor}
            onRewrite={rewriteOfficial}
            atScreenBottom
          />
        </section>
      )}

      <TransferSheet
        open={transferring}
        admins={admins.filter((item) => item.id !== adminId)}
        onClose={() => setTransferring(false)}
        onPick={(id) => void onAssign(id)}
      />

      <RevisionsSheet message={historyFor} onClose={() => setHistoryFor(null)} />

      {/* Удалять можно только своё, поэтому текст предупреждения один:
          пользователь не увидит ни сообщения, ни плашки на его месте. */}
      <ConfirmDeleteSheet
        open={deleteFor !== null}
        note="Пользователь не увидит ни сообщения, ни следа от него — оно просто исчезнет из переписки. Пометка «Сообщение удалено» останется только здесь, у администраторов. Вернуть текст будет нельзя."
        onCancel={() => setDeleteFor(null)}
        onConfirm={() => {
          if (deleteFor) void chat.remove(deleteFor.id);
          setDeleteFor(null);
        }}
      />

      <ConfirmCloseSheet
        open={closing}
        title="Закрыть обращение?"
        note="Обращение уйдёт из работы, ответить в нём больше будет нельзя. Если вопрос вернётся, автору придётся создать новое."
        confirmLabel="Закрыть"
        onCancel={() => setClosing(false)}
        onConfirm={() => {
          setClosing(false);
          void onClose();
        }}
      />

    </div>
  );
}

function QueueSkeleton() {
  return (
    <div aria-hidden="true">
      {[0, 1, 2, 3, 4].map((i) => (
        <div key={i} className="border-b border-gray-100 px-4 py-3">
          <div className="h-4 w-2/3 rounded bg-gray-100" />
          <div className="mt-2 h-3 w-1/2 rounded bg-gray-100" />
          <div className="mt-2 h-3 w-full rounded bg-gray-100" />
        </div>
      ))}
    </div>
  );
}

/**
 * Внутренняя заметка — единственное во всём чате, чего автор обращения не
 * видит. Отсюда и оформление: жёлтая полоса поверх ленты, а не поле рядом с
 * ней; спутать её с ответом нельзя.
 *
 * Править может только исполнитель — так же, как отвечать. Остальным она
 * доступна на чтение с замком: заметка нужна тому, кто примет обращение
 * следующим, и прятать её от него значило бы обесценить саму заметку.
 */
function NotePanel({
  ticketId,
  note,
  editable,
  assigneeName,
  onSaved,
}: {
  ticketId: number;
  note: string;
  editable: boolean;
  assigneeName: string | null;
  onSaved: (note: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState(note);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setDraft(note);
  }, [note, ticketId]);

  if (!note && !editable) return null;

  async function save(): Promise<void> {
    setBusy(true);
    const failure = await saveNote(ticketId, draft);
    setBusy(false);
    if (failure) {
      setError(failure);
      return;
    }
    setError(null);
    onSaved(draft);
    setOpen(false);
  }

  return (
    <div className="border-b border-amber-200 bg-amber-50">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center gap-2 px-4 py-2 text-left"
      >
        <Icon
          name={editable ? "sticky_note_2" : "lock"}
          className="shrink-0 text-base text-amber-700"
        />
        <span className="min-w-0 flex-1 truncate text-xs text-amber-900">
          {note || "Внутренняя заметка — её видят только администраторы"}
        </span>
        {!editable ? (
          <span className="shrink-0 text-[11px] text-amber-700">только чтение</span>
        ) : null}
        <Icon
          name="keyboard_arrow_down"
          className={`shrink-0 text-base text-amber-700 transition-transform ${open ? "rotate-180" : ""}`}
        />
      </button>

      {open ? (
        <div className="px-4 pb-3">
          {editable ? (
            <>
              <textarea
                value={draft}
                rows={3}
                onChange={(e) => setDraft(e.target.value)}
                placeholder="Что важно знать тому, кто откроет обращение следующим"
                className="block w-full resize-y rounded-lg border border-amber-200 bg-white px-3 py-2 text-sm text-neutral-text placeholder:text-amber-700/50 focus:outline-none focus:ring-2 focus:ring-amber-400"
              />
              {error ? (
                <p className="mt-1 text-xs text-error-text" role="alert">
                  {error}
                </p>
              ) : null}
              <div className="mt-2 flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => {
                    setDraft(note);
                    setOpen(false);
                  }}
                  className="min-h-10 rounded-lg px-3 py-1.5 text-xs font-bold text-amber-800 md:min-h-0"
                >
                  Отмена
                </button>
                <button
                  type="button"
                  onClick={() => void save()}
                  disabled={busy}
                  className="min-h-10 rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-bold text-white transition-colors hover:bg-amber-700 disabled:opacity-60 md:min-h-0"
                >
                  {busy ? "Сохраняем…" : "Сохранить"}
                </button>
              </div>
            </>
          ) : (
            <>
              <p className="whitespace-pre-wrap break-words text-sm text-amber-900">
                {note}
              </p>
              <p className="mt-1 text-[11px] text-amber-700">
                Править может только исполнитель
                {assigneeName ? ` — ${assigneeName}` : ""}.
              </p>
            </>
          )}
        </div>
      ) : null}
    </div>
  );
}

/** Передача обращения другому администратору. Себе передать нельзя — себя нет в списке. */
function TransferSheet({
  open,
  admins,
  onClose,
  onPick,
}: {
  open: boolean;
  admins: AdminInfo[];
  onClose: () => void;
  onPick: (id: number) => void;
}) {
  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title="Передать обращение"
      subtitle="Новый исполнитель увидит всю переписку непрочитанной"
    >
      {admins.length === 0 ? (
        <p className="text-sm text-neutral-text-secondary">
          Других администраторов нет.
        </p>
      ) : (
        <div className="flex flex-col">
          {admins.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => onPick(item.id)}
              className="flex items-center gap-3 rounded-xl px-3 py-3 text-left text-[15px] text-neutral-text transition-colors hover:bg-gray-50"
            >
              <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary">
                <Icon name="person" className="text-lg" />
              </span>
              {item.name}
            </button>
          ))}
        </div>
      )}
    </BottomSheet>
  );
}
