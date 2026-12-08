"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { usePhone } from "@/components/cabinet/usePhone";
import { useKeyboardInset } from "@/components/cabinet/useKeyboardInset";
import { Icon } from "@/components/icons";
import { SupportChat } from "@/components/support/SupportChat";
import { TicketRow } from "@/components/support/TicketRow";
import { ConfirmCloseSheet, ConfirmDeleteSheet } from "@/components/support/sheets";
import { ConnectionNotice, StatusChip } from "@/components/support/ui";
import { useSupportEvents, useSupportStatus } from "@/components/support/useSupportSocket";
import { useTicketChat } from "@/components/support/useTicketChat";
import {
  USER_BASE,
  closeTicket,
  createTicket,
  fetchTickets,
  uploadImage,
  type SupportMedia,
  type SupportMessage,
  type TicketListItem,
} from "@/lib/support";
import { tablistKeyDown } from "@/components/cabinet/tablist";

/**
 * Техподдержка кабинета — один экран на компанию и на специалиста.
 *
 * Разделять их незачем: ручки те же, роли те же, а различие ровно одно —
 * адрес, по которому экран смонтирован (`/support` против `/expert/support`).
 * Две копии этого файла разошлись бы ровно так, как разошлись в Jinja два
 * дашборда.
 *
 * Раскладка — та же, что у заказов: слева список, справа переписка. На
 * телефоне переписка занимает экран целиком поверх всего, включая нижнюю
 * панель: композер обязан стоять на низу экрана, а не над чужой полосой из
 * пяти кнопок. Возврат — стрелкой в шапке и системным «назад».
 */

/** Обновление списка после события: пачка сообщений не должна давать пачку запросов. */
const LIST_REFRESH_DEBOUNCE_MS = 400;
/** Резервный опрос, пока сокет закрыт. При открытом сокете опроса нет. */
const LIST_POLL_MS = 30_000;

type Tab = "active" | "closed";

export function SupportClient() {
  const [tab, setTab] = useState<Tab>("active");
  const [tickets, setTickets] = useState<TicketListItem[] | null>(null);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [listError, setListError] = useState(false);

  const [creating, setCreating] = useState(false);
  const [deleteFor, setDeleteFor] = useState<SupportMessage | null>(null);
  // Открытое обращение на телефоне держится над клавиатурой; на широком экране она не мешает.
  const phone = usePhone({ clientOnly: true });
  useKeyboardInset(phone && selectedId !== null);
  const [closing, setClosing] = useState(false);

  const status = useSupportStatus();

  const chat = useTicketChat({
    base: USER_BASE,
    ticketId: selectedId,
    // Чужие здесь — ответы поддержки: именно их считает непрочитанными
    // серверный счётчик автора обращения.
    peerRole: "admin",
    // Удалённый ответ поддержки исчезает целиком: плашка «Сообщение удалено»
    // говорила бы автору обращения, что ему что-то написали и передумали.
    hideDeletedFrom: "admin",
  });

  /* ---------------------------------------------------------------- список */

  const loadList = useCallback(async (which: Tab) => {
    const data = await fetchTickets(which);
    if (data === null) {
      setListError(true);
      return;
    }
    setListError(false);
    setTickets(data);
  }, []);

  useEffect(() => {
    setTickets(null);
    void loadList(tab);
  }, [tab, loadList]);

  // Список перечитывается целиком, а не правится по событию. Дешевле, чем
  // кажется (один запрос), и главное — честно: превью, время и счётчик
  // непрочитанного считает сервер, и собирать их здесь из кусочков события
  // значило бы завести второй, расходящийся с ним источник правды.
  const refreshTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const scheduleRefresh = useCallback(() => {
    if (refreshTimer.current) clearTimeout(refreshTimer.current);
    refreshTimer.current = setTimeout(() => void loadList(tab), LIST_REFRESH_DEBOUNCE_MS);
  }, [loadList, tab]);

  useEffect(() => {
    return () => {
      if (refreshTimer.current) clearTimeout(refreshTimer.current);
    };
  }, []);

  useSupportEvents((event) => {
    if (
      event.event === "message.created" ||
      event.event === "message.updated" ||
      event.event === "message.deleted" ||
      event.event === "ticket.updated" ||
      event.event === "unread.changed"
    ) {
      scheduleRefresh();
    }
  });

  useEffect(() => {
    if (status.state === "online") return;
    const timer = setInterval(() => void loadList(tab), LIST_POLL_MS);
    return () => clearInterval(timer);
  }, [status.state, tab, loadList]);

  /* ------------------------------------------------------- адрес и «назад» */

  // Открытое обращение живёт в адресе: перезагрузка возвращает туда же, а
  // системное «назад» на телефоне закрывает переписку, а не уносит из раздела.
  // Тот же приём, что у заказов с `?order=`.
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
    setSelectedId(id);
    const url = new URL(window.location.href);
    url.searchParams.set("ticket", String(id));
    window.history.pushState({ ticket: id }, "", url);
  }, []);

  const closeDetail = useCallback(() => {
    // `back`, а не `replaceState`: шаг в истории мы сами и положили, и
    // выбросить его надо тем же способом — иначе системное «назад» после
    // закрытия уводило бы обратно в ту же переписку.
    if (window.history.state?.ticket) {
      window.history.back();
      return;
    }
    // Шага нет — на страницу пришли прямой ссылкой с `?ticket=`. Тогда адрес
    // надо почистить руками, иначе список закроется, а F5 снова откроет ту же
    // переписку.
    const url = new URL(window.location.href);
    url.searchParams.delete("ticket");
    window.history.replaceState(null, "", url);
    setSelectedId(null);
  }, []);

  /* ------------------------------------------------------------ переписка */

  const selected = tickets?.find((item) => item.id === selectedId) ?? null;
  const ticket = chat.ticket;
  const isClosed = (ticket?.status ?? selected?.status) === "closed";

  async function onCloseTicket(): Promise<void> {
    if (selectedId === null) return;
    const ok = await closeTicket(USER_BASE, selectedId);
    if (ok) {
      chat.reload();
      void loadList(tab);
    }
  }

  /* --------------------------------------------------------------- разметка */

  return (
    <div className="flex min-h-0 flex-1 bg-background-light">
      {/* ── Список ───────────────────────────────────────────── */}
      <aside
        className={`flex min-h-0 w-full flex-col border-r border-gray-200 bg-white md:w-[320px] md:shrink-0 lg:w-[380px] ${
          selectedId !== null ? "hidden md:flex" : "flex"
        }`}
      >
        <div className="px-4 pb-2 pt-4">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <h1 className="text-[22px] font-bold leading-tight tracking-[-0.01em] text-neutral-text">
                Техподдержка
              </h1>
              <p className="mt-0.5 text-[11.5px] text-neutral-text-secondary">
                Отвечаем в рабочие дни, обычно в течение дня
              </p>
            </div>
            <button
              type="button"
              onClick={() => setCreating(true)}
              className="hidden shrink-0 items-center gap-1.5 rounded-lg bg-primary px-3 py-2 text-sm font-bold text-white transition-colors hover:bg-primary-dark md:flex"
            >
              <Icon name="add" className="text-lg" />
              Новое
            </button>
          </div>

          <div className="mt-3 flex gap-1 rounded-lg bg-[#f0f2f4] p-1" role="tablist"
      onKeyDown={tablistKeyDown}>
            {(
              [
                ["active", "Активные"],
                ["closed", "Закрытые"],
              ] as const
            ).map(([value, label]) => (
              <button
                key={value}
                type="button"
                role="tab"
                aria-selected={tab === value}
                onClick={() => setTab(value)}
                className={`min-h-10 flex-1 rounded-md px-3 py-1.5 text-sm font-bold transition-colors md:min-h-0 ${
                  tab === value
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
            <ListSkeleton />
          ) : listError ? (
            <p className="px-4 py-10 text-center text-sm text-neutral-text-secondary">
              Не удалось загрузить обращения.
            </p>
          ) : tickets.length === 0 ? (
            <div className="px-6 py-12 text-center">
              <Icon name="chat" className="text-4xl text-neutral-text-secondary/40" />
              <p className="mt-2 text-sm text-neutral-text-secondary">
                {tab === "active"
                  ? "Активных обращений нет. Если что-то не работает — напишите нам."
                  : "Закрытых обращений пока нет."}
              </p>
            </div>
          ) : (
            tickets.map((item) => (
              <TicketRow
                key={item.id}
                title={item.title}
                status={item.status}
                lastMessageAt={item.last_message_at}
                preview={item.last_message_preview}
                previewAuthor={item.last_message_author_role}
                mineRole="user"
                peerLabel="Поддержка"
                unread={item.unread_count}
                active={item.id === selectedId}
                onClick={() => openTicket(item.id)}
              />
            ))
          )}
        </div>

        {/* Круглая кнопка на телефоне: место в шапке там занято заголовком, а
            «новое обращение» — единственное действие этого экрана. Поднята над
            нижней панелью кабинета — та висит поверх содержимого. */}
        <button
          type="button"
          onClick={() => setCreating(true)}
          aria-label="Новое обращение"
          className="fixed bottom-[calc(var(--nav-bar-space)+1rem+var(--vv-bottom))] right-4 z-30 flex size-14 items-center justify-center rounded-full bg-primary text-white shadow-lg transition-colors hover:bg-primary-dark md:hidden"
        >
          <Icon name="add" className="text-3xl" />
        </button>
      </aside>

      {/* ── Переписка ────────────────────────────────────────── */}
      {selectedId === null ? (
        <section className="hidden flex-1 items-center justify-center md:flex">
          <div className="max-w-xs text-center">
            <Icon name="support_agent" className="text-5xl text-neutral-text-secondary/30" />
            <p className="mt-2 text-sm text-neutral-text-secondary">
              Выберите обращение слева или создайте новое.
            </p>
          </div>
        </section>
      ) : (
        /* На телефоне переписка — отдельный экран поверх всего, включая нижнюю
           панель (`z-50` против её `z-40`): композер обязан стоять на низу
           экрана. Низ — `--vv-bottom`, та же поправка, что у панели и шторок:
           без неё Chrome на iPhone, убрав свою полосу, оставлял поле ответа
           висеть на её высоте. На широком — обычная вторая колонка. */
        /* На телефоне обращение — слой во весь экран, и с клавиатурой он стоит на видимой
           области (`useKeyboardInset`, как шторка обсуждения заявки): иначе поле ввода уходило
           под клавиатуру. Без клавиатуры переменных нет, и слой от верха до низа экрана. */
        <section className="fixed inset-x-0 top-[var(--kb-top,0px)] bottom-[var(--vv-bottom)] z-50 flex h-[var(--kb-sheet-h)] flex-col bg-background-light md:static md:z-auto md:h-auto md:min-h-0 md:flex-1">
          <header className="flex items-center gap-2 border-b border-neutral-border bg-white px-2 py-2.5 pt-[calc(0.625rem+env(safe-area-inset-top))] md:px-4 md:pt-2.5">
            <button
              type="button"
              onClick={closeDetail}
              aria-label="Назад к списку"
              className="flex size-9 shrink-0 items-center justify-center rounded-lg text-neutral-text-secondary transition-colors hover:bg-gray-100 md:hidden"
            >
              <Icon name="arrow_back" className="text-2xl" />
            </button>

            <div className="min-w-0 flex-1">
              <h2 className="truncate text-[15px] font-bold leading-tight text-neutral-text">
                {ticket?.title ?? selected?.title ?? "Обращение"}
              </h2>
              <div className="mt-0.5 flex items-center gap-1.5 text-[11px] text-neutral-text-secondary">
                <span>№{selectedId}</span>
                <span aria-hidden="true">·</span>
                {ticket ? (
                  <span>
                    {ticket.assigned_to === null
                      ? "ожидает специалиста"
                      : "с вами работает поддержка"}
                  </span>
                ) : (
                  <span>загрузка…</span>
                )}
              </div>
            </div>

            {ticket ? <StatusChip status={ticket.status} /> : null}

            {ticket && ticket.status !== "closed" ? (
              /* Одна кнопка на обе ширины: на телефоне только значок 44px,
                 на широком экране рядом подпись. Раньше стояла `hidden md:flex`,
                 и с телефона закрыть обращение было нельзя вовсе. */
              <button
                type="button"
                onClick={() => setClosing(true)}
                aria-label="Вопрос решён"
                title="Вопрос решён"
                className="flex size-11 shrink-0 items-center justify-center gap-1 rounded-lg text-neutral-text-secondary transition-colors hover:bg-gray-50 md:size-auto md:border md:border-neutral-border md:px-3 md:py-1.5 md:text-xs md:font-bold"
              >
                <Icon name="check" className="text-2xl md:text-base" />
                <span className="hidden md:inline">Вопрос решён</span>
              </button>
            ) : null}
          </header>

          <ConnectionNotice state={status.state} reason={status.reason} />

          {chat.error ? (
            <p className="bg-error-bg px-4 py-2 text-xs text-error-text" role="alert">
              {chat.error}
            </p>
          ) : null}

          <SupportChat
            base={USER_BASE}
            ticketId={selectedId}
            chat={chat}
            peerName="Поддержка"
            placeholder="Сообщение"
            inputLabel="Сообщение в поддержку"
            closedNotice={isClosed ? "Обращение закрыто. Если вопрос вернулся — создайте новое." : null}
            onMarked={chat.acknowledgeRead}
            onDelete={setDeleteFor}
            atScreenBottom
          />
        </section>
      )}

      <NewTicketSheet
        open={creating}
        onClose={() => setCreating(false)}
        onCreated={(id) => {
          setCreating(false);
          setTab("active");
          void loadList("active");
          openTicket(id);
        }}
      />

      <ConfirmDeleteSheet
        open={deleteFor !== null}
        onCancel={() => setDeleteFor(null)}
        onConfirm={() => {
          if (deleteFor) void chat.remove(deleteFor.id);
          setDeleteFor(null);
        }}
      />

      <ConfirmCloseSheet
        open={closing}
        title="Вопрос решён?"
        note="Обращение закроется, писать в него больше будет нельзя. Если вопрос вернётся, понадобится создать новое."
        confirmLabel="Да, закрыть"
        onCancel={() => setClosing(false)}
        onConfirm={() => {
          setClosing(false);
          void onCloseTicket();
        }}
      />

    </div>
  );
}

function ListSkeleton() {
  return (
    <div aria-hidden="true">
      {[0, 1, 2, 3].map((i) => (
        <div key={i} className="border-b border-gray-100 px-4 py-3">
          <div className="h-4 w-2/3 rounded bg-gray-100" />
          <div className="mt-2 h-3 w-full rounded bg-gray-100" />
          <div className="mt-2 h-4 w-16 rounded-full bg-gray-100" />
        </div>
      ))}
    </div>
  );
}

/**
 * Новое обращение: тема, описание, фотографии.
 *
 * Тема отдельным полем, а не первой строкой сообщения: по ней обращение
 * находят в списке и в очереди поддержки, и вытаскивать её из текста значило бы
 * подписывать половину обращений словом «Здравствуйте».
 */
function NewTicketSheet({
  open,
  onClose,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  onCreated: (id: number) => void;
}) {
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [media, setMedia] = useState<SupportMedia[]>([]);
  const [uploading, setUploading] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (open) return;
    setTitle("");
    setBody("");
    setMedia([]);
    setError(null);
  }, [open]);

  const ready = title.trim().length > 0 && body.trim().length > 0 && uploading === 0 && !busy;

  async function submit(): Promise<void> {
    if (!ready) return;
    setBusy(true);
    setError(null);
    const result = await createTicket(
      title.trim(),
      body.trim(),
      media.map((item) => item.url),
    );
    setBusy(false);
    if (!result.ok) {
      setError(result.error);
      return;
    }
    onCreated(result.ticket.id);
  }

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title="Новое обращение"
      dismissible={!busy}
      footer={
        <button
          type="button"
          onClick={() => void submit()}
          disabled={!ready}
          className={`w-full rounded-lg px-4 py-3 text-sm font-bold transition-colors ${
            ready ? "bg-primary text-white hover:bg-primary-dark" : "bg-[#f0f2f4] text-neutral-text-secondary"
          }`}
        >
          {busy ? "Отправляем…" : "Отправить"}
        </button>
      }
    >
      <div className="flex flex-col gap-4">
        <label className="block">
          <span className="mb-1.5 block text-sm font-bold text-neutral-text">Тема</span>
          <input
            type="text"
            value={title}
            maxLength={200}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Коротко: о чём вопрос"
            className="block min-h-[46px] w-full rounded-lg border-none bg-[#f0f2f4] px-4 py-2.5 text-[15px] text-neutral-text transition-all placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary md:min-h-0 md:text-sm"
          />
        </label>

        <label className="block">
          <span className="mb-1.5 block text-sm font-bold text-neutral-text">Что случилось</span>
          <textarea
            value={body}
            rows={5}
            onChange={(e) => setBody(e.target.value)}
            placeholder="Опишите подробно: что делали, что ожидали увидеть и что получилось"
            className="block w-full resize-y rounded-lg border-none bg-[#f0f2f4] px-4 py-2.5 text-[15px] text-neutral-text transition-all placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary md:text-sm"
          />
        </label>

        <div>
          <span className="mb-1.5 block text-sm font-bold text-neutral-text">
            Фотографии{" "}
            <span className="font-normal text-neutral-text-secondary">— необязательно</span>
          </span>
          <div className="flex flex-wrap gap-2">
            {media.map((item, index) => (
              <div key={item.url} className="relative size-20">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={item.thumbnail_url ?? item.url}
                  alt=""
                  className="size-20 rounded-lg object-cover"
                />
                <button
                  type="button"
                  onClick={() => setMedia((prev) => prev.filter((_, i) => i !== index))}
                  aria-label="Убрать фотографию"
                  className="absolute -right-1 -top-1 flex size-8 items-center justify-center rounded-full bg-neutral-text text-white"
                >
                  <Icon name="close" className="text-[13px]" />
                </button>
              </div>
            ))}
            {Array.from({ length: uploading }).map((_, i) => (
              <div
                key={`up-${i}`}
                className="flex size-20 items-center justify-center rounded-lg bg-[#f0f2f4]"
              >
                <Icon name="progress_activity" className="animate-spin text-xl text-primary" />
              </div>
            ))}
            <button
              type="button"
              onClick={() => fileRef.current?.click()}
              className="flex size-20 flex-col items-center justify-center gap-1 rounded-lg border border-dashed border-neutral-border text-neutral-text-secondary transition-colors hover:bg-gray-50"
            >
              <Icon name="add_photo_alternate" className="text-2xl" />
              <span className="text-[11px]">Добавить</span>
            </button>
          </div>
          <input
            ref={fileRef}
            type="file"
            accept="image/jpeg,image/png,image/webp,image/gif"
            multiple
            hidden
            onChange={async (e) => {
              const files = Array.from(e.target.files ?? []);
              e.target.value = "";
              if (files.length === 0) return;
              setUploading((n) => n + files.length);
              for (const file of files) {
                const result = await uploadImage(file);
                setUploading((n) => n - 1);
                if (result.ok) setMedia((prev) => [...prev, result.media]);
                else setError(result.error);
              }
            }}
          />
        </div>

        {error ? (
          <p className="text-sm text-error-text" role="alert">
            {error}
          </p>
        ) : null}

        <p className="flex items-start gap-2 rounded-lg bg-primary/5 p-3 text-xs text-neutral-text-secondary">
          <Icon name="info" className="mt-px shrink-0 text-base text-primary" />
          Ответ придёт сюда же. Уведомление появится на значке раздела — на почту
          мы по обращениям не пишем.
        </p>
      </div>
    </BottomSheet>
  );
}
