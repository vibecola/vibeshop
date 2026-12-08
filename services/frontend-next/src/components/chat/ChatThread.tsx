"use client";

import { Fragment, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { primeKeyboard } from "@/components/cabinet/useKeyboardInset";
import { Lightbox } from "@/components/expert-projects/editor/Lightbox";
import { Icon } from "@/components/icons";
import { DaySeparator, SystemLine, Ticks, TypingDots, UnreadSeparator } from "@/components/support/ui";
import { useToast } from "@/components/ui/Toast";
import { haptic } from "@/lib/haptics";
import { motionMs } from "@/lib/motion";

import { chatPreview, type ChatAction, type ChatFile, type ChatMessage, type ChatQuote } from "./types";

/**
 * Общий мессенджер кабинета: обсуждение заявки комплектации (обе стороны), а дальше и
 * переписка с поддержкой. Он не знает ни заявок, ни обращений: сообщения приходят в общей
 * форме (`types.ts`), а что в переписке можно — отвечать, править, прикладывать PDF, какие
 * ещё пункты в меню — решает экран через пропсы. Отвечать можно, только если передан
 * `onReplyTo`, править — если передан `onSaveEdit`. Вторая копия мессенджера — это вторая
 * копия каждой правки жестов, клавиатуры и вложений, и они уже расходились.
 *
 * Ведёт себя как мессенджер:
 * - **смахнуть сообщение влево** — ответить на него: пузырь едет за пальцем, справа
 *   проявляется стрелка, на пороге — такт `tick`, отпустил — цитата и фокус в поле;
 * - **подержать** (или правая кнопка мыши) — меню прямо под сообщением, как в Telegram:
 *   фон размывается, сообщение «поднимается» над ним, и если оно с меню не помещается,
 *   плавно съезжает так, чтобы были видны целиком и оно, и все пункты (`MessageMenu`);
 * - на мыши те же «Ответить» и «Изменить» появляются кнопками при наведении;
 * - **правка** подставляет текст в поле с полосой «Редактирование»; Escape или крестик отменяют;
 * - **скрепка** открывает системный выбор (на телефоне — «Фото», «Камера», «Файлы»): файл
 *   грузится сразу при выборе (`upload` экрана) и уходит вместе с сообщением. Фото без
 *   подписи — тоже сообщение. Что можно приложить, говорит `accept`.
 *
 * Лента прижата к низу (`flex-col-reverse`): новое сообщение всегда на виду, прокручивать
 * к нему не нужно.
 */


/** Сколько держать палец до меню. Дольше `HOLD_MS` переноса (250 мс): там «взять», здесь «спросить». */
const LONG_PRESS_MS = 450;
/** Сдвиг, после которого жест считается смахиванием, а не нажатием или прокруткой. */
const SWIPE_SLOP = 8;
/** Порог «ответить» и предел, дальше которого пузырь за пальцем не едет. */
const SWIPE_REPLY = 56;
const SWIPE_MAX = 72;
/** PDF больше этого не принимают ручки загрузки (`FileInitRequest.size_bytes`). */
const MAX_PDF_BYTES = 50 * 1024 * 1024;

/** Вложение до отправки: грузится сразу при выборе, в сообщение уходит готовым. */
type Draft = {
  id: number;
  name: string;
  kind: "image" | "pdf";
  /** Локальное превью фото, пока ответа сервера нет. */
  preview: string | null;
  uploaded: ChatFile | null;
};

const DAY_FMT = new Intl.DateTimeFormat("ru-RU", { timeZone: "Europe/Moscow", day: "numeric", month: "short" });
const TIME_FMT = new Intl.DateTimeFormat("ru-RU", { timeZone: "Europe/Moscow", hour: "2-digit", minute: "2-digit" });

function timeLabel(iso: string, timeOnly = false): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const today = timeOnly || DAY_FMT.format(date) === DAY_FMT.format(new Date());
  return today ? TIME_FMT.format(date) : `${DAY_FMT.format(date).replace(".", "")}, ${TIME_FMT.format(date)}`;
}

export function ChatThread({
  messages,
  peerName,
  loading = false,
  closedNotice = null,
  footer,
  peerTyping,
  emptyText,
  placeholder,
  inputLabel,
  inputId,
  draft,
  onDraft,
  replyTo = null,
  onReplyTo,
  sending,
  onSend,
  onSaveEdit,
  upload,
  accept = "image/*,application/pdf",
  maxFiles = 10,
  extraActions,
  unreadFromId = null,
  unreadLabel,
  unreadIds,
  onMessagesSeen,
  multiline = false,
  daySeparators = false,
  onBottomSeen,
  hasOlder = false,
  onLoadOlder,
  onTyping,
  composerTop,
  composerButton,
  atScreenBottom = false,
  className = "",
}: {
  messages: ChatMessage[];
  peerName: string;
  loading?: boolean;
  /** Писать нельзя (заявка закрыта): вместо поля — эта строка. `null` — писать можно. */
  closedNotice?: string | null;
  /**
   * Низ вместо поля ввода, когда писать нельзя по другой причине: у админа обращение ведёт
   * другой, и на месте поля — «Принять в работу». С ним писать и править нельзя.
   */
  footer?: React.ReactNode;
  peerTyping: boolean;
  emptyText: string;
  placeholder: string;
  inputLabel: string;
  /** `id` поля ввода: на странице может стоять не один мессенджер. */
  inputId: string;
  draft: string;
  onDraft: (value: string) => void;
  replyTo?: ChatQuote | null;
  /** Ответы с цитатой. Не передан — ни смахивания, ни пункта «Ответить». */
  onReplyTo?: (quote: ChatQuote | null) => void;
  sending: boolean;
  /** Отправить черновик с готовыми вложениями; `true` — ушло, и вложения снимаются с поля. */
  onSend: (files: ChatFile[]) => Promise<boolean>;
  /** Сохранить правку своего сообщения; `true` — сохранилось. Не передан — править нельзя. */
  onSaveEdit?: (message: ChatMessage, text: string) => Promise<boolean>;
  /** Загрузить выбранный файл туда, где его ждёт сервер экрана. */
  upload: (file: File) => Promise<ChatFile>;
  /** Что предлагает системный выбор: фото и PDF или только фото. */
  accept?: string;
  maxFiles?: number;
  /** Пункты меню сообщения сверх общих: удалить, история правок. */
  extraActions?: (message: ChatMessage) => ChatAction[];
  /** Черта «Непрочитанные» перед этим сообщением. */
  unreadFromId?: number | null;
  unreadLabel?: string;
  unreadIds?: ReadonlySet<number>;
  /** Последнее непрочитанное сообщение, которое оказалось в видимой области. */
  onMessagesSeen?: (throughId: number) => void;
  multiline?: boolean;
  /** Разделители дней между сообщениями. */
  daySeparators?: boolean;
  /**
   * Низ ленты виден, и вкладка открыта: можно отмечать прочитанным до `lastId`. Зовётся
   * снова на новом сообщении и на возврате во вкладку; дебаунс и запрос — у экрана.
   */
  onBottomSeen?: (lastId: number) => void;
  /** Есть сообщения старше первого в `messages`: лента догрузит их, когда долистают до верха. */
  hasOlder?: boolean;
  /** Догрузить страницу старше первого сообщения; лента ждёт ответа и не просит дважды. */
  onLoadOlder?: () => Promise<void>;
  /** Человек печатает (не в правке): сигнал «печатает…» собеседнику. */
  onTyping?: () => void;
  /** Над строкой поля: например, вариант текста от нейросети у админа. */
  composerTop?: React.ReactNode;
  /** Кнопка экрана между полем и «Отправить»: например, «Переписать» у админа. */
  composerButton?: React.ReactNode;
  /** Поле стоит у самого низа экрана (шторка чата на телефоне): отодвинуть от скруглённых углов. */
  atScreenBottom?: boolean;
  className?: string;
}) {
  const inputRef = useRef<HTMLInputElement | HTMLTextAreaElement>(null);
  const unreadRef = useRef<HTMLDivElement>(null);
  const placed = useRef(false);
  const previousLast = useRef(0);
  const atLatest = useRef(true);
  const [newMessages, setNewMessages] = useState(false);
  const [editing, setEditing] = useState<ChatMessage | null>(null);
  const [editText, setEditText] = useState("");
  const [menu, setMenu] = useState<{ message: ChatMessage; rect: DOMRect } | null>(null);
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [viewing, setViewing] = useState<{ images: string[]; index: number } | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const nextDraft = useRef(0);
  const toast = useToast();

  // Превью фото — объектные адреса браузера: без отзыва держат файл в памяти вкладки.
  const previews = useRef(new Set<string>());
  useEffect(() => {
    const owned = previews.current;
    return () => owned.forEach((url) => URL.revokeObjectURL(url));
  }, []);
  function dropPreview(url: string | null) {
    if (!url) return;
    URL.revokeObjectURL(url);
    previews.current.delete(url);
  }

  const acceptsPdf = accept.includes("pdf");

  async function attach(list: FileList | null) {
    const picked = Array.from(list ?? []);
    if (picked.length === 0) return;
    const room = maxFiles - drafts.length;
    if (picked.length > room) toast(`В одном сообщении до ${maxFiles} файлов`, "error");
    for (const file of picked.slice(0, Math.max(0, room))) {
      const pdf = file.type === "application/pdf" || /\.pdf$/i.test(file.name);
      if ((pdf && !acceptsPdf) || (!pdf && !file.type.startsWith("image/"))) {
        toast(acceptsPdf ? "Можно приложить фото или PDF" : "Можно приложить только фото", "error");
        continue;
      }
      if (pdf && file.size > MAX_PDF_BYTES) {
        toast("PDF больше 50 МБ не загрузить", "error");
        continue;
      }
      const id = ++nextDraft.current;
      const preview = pdf ? null : URL.createObjectURL(file);
      if (preview) previews.current.add(preview);
      setDrafts((prev) => [...prev, { id, name: file.name, kind: pdf ? "pdf" : "image", preview, uploaded: null }]);
      try {
        const uploaded = await upload(file);
        setDrafts((prev) => prev.map((d) => (d.id === id ? { ...d, uploaded } : d)));
      } catch (failure) {
        dropPreview(preview);
        setDrafts((prev) => prev.filter((d) => d.id !== id));
        toast((failure as Error).message, "error");
      }
    }
  }

  function removeDraft(draft: Draft) {
    dropPreview(draft.preview);
    setDrafts((prev) => prev.filter((d) => d.id !== draft.id));
  }

  function openPhotos(files: ChatFile[], url: string) {
    const images = files.filter((file) => file.kind === "image").map((file) => file.url);
    setViewing({ images, index: Math.max(0, images.indexOf(url)) });
  }

  const canWrite = !closedNotice && !footer;
  const canReply = canWrite && Boolean(onReplyTo);
  // С удалённым и ещё не отправленным сообщением делать нечего: ни ответить, ни править.
  const live = (message: ChatMessage) => !message.deleted && message.status !== "sending" && !message.system;
  const canEditMessage = (message: ChatMessage) =>
    canWrite && Boolean(onSaveEdit) && message.mine && live(message) && (message.editable ?? true);

  // Отметка «прочитано»: низ ленты в поле зрения и вкладка открыта. Наблюдатель следит за
  // меткой в конце ленты; сам запрос (и его дебаунс) — у экрана.
  const listRef = useRef<HTMLDivElement>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const [atBottom, setAtBottom] = useState(true);
  const lastId = messages.reduce((max, message) => (message.id > max ? message.id : max), 0);
  useEffect(() => {
    const sentinel = bottomRef.current;
    if (!onBottomSeen || !sentinel) return;
    const observer = new IntersectionObserver(([entry]) => setAtBottom(entry.isIntersecting), {
      root: listRef.current,
      rootMargin: "0px 0px 40px 0px",
    });
    observer.observe(sentinel);
    return () => observer.disconnect();
  }, [onBottomSeen]);
  const onBottomSeenRef = useRef(onBottomSeen);
  onBottomSeenRef.current = onBottomSeen;
  useEffect(() => {
    if (!onBottomSeenRef.current || lastId <= 0 || !atBottom) return;
    const run = () => {
      if (document.visibilityState === "visible") onBottomSeenRef.current?.(lastId);
    };
    run();
    document.addEventListener("visibilitychange", run);
    return () => document.removeEventListener("visibilitychange", run);
  }, [lastId, atBottom]);

  // Отрицательный scrollTop у ленты с flex-col-reverse: 0 — последние сообщения.
  useLayoutEffect(() => {
    const list = listRef.current;
    if (!onMessagesSeen || !list || lastId <= 0) return;
    if (!placed.current) {
      const divider = unreadRef.current;
      if (divider) {
        list.scrollTop += divider.getBoundingClientRect().top - list.getBoundingClientRect().top - 12;
      }
      atLatest.current = list.scrollTop >= -12;
      placed.current = true;
    } else if (lastId > previousLast.current) {
      if (atLatest.current) list.scrollTop = 0;
      else setNewMessages(true);
    }
    previousLast.current = lastId;
  }, [lastId, onMessagesSeen, unreadFromId]);

  useEffect(() => {
    const list = listRef.current;
    if (!list || !onMessagesSeen || !unreadIds?.size) return;
    const visible = new Set<number>();
    const markVisible = () => {
      if (visible.size && document.visibilityState === "visible") {
        onMessagesSeen(Math.max(...visible));
      }
    };
    const observer = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        const id = Number((entry.target as HTMLElement).dataset.chatUnread);
        if (entry.isIntersecting) visible.add(id);
        else visible.delete(id);
      }
      markVisible();
    }, { threshold: 1 });
    // Отслеживаем начало пузыря: длинный текст может быть выше всей ленты.
    list.querySelectorAll("[data-chat-unread]").forEach((marker) => observer.observe(marker));
    document.addEventListener("visibilitychange", markVisible);
    return () => {
      observer.disconnect();
      document.removeEventListener("visibilitychange", markVisible);
    };
  }, [onMessagesSeen, unreadIds]);

  // Старшие сообщения — листанием вверх. Метка стоит над первым сообщением; лента
  // `flex-col-reverse` держит расстояние от низа, поэтому догруженное сверху ничего не сдвигает.
  // Наблюдатель пересоздаётся с новым первым сообщением: если и после догрузки метка видна
  // (короткая страница на высоком экране), просим ещё, а не ждём прокрутки, которой не будет.
  const topRef = useRef<HTMLDivElement>(null);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const loadingOlderRef = useRef(false);
  const onLoadOlderRef = useRef(onLoadOlder);
  onLoadOlderRef.current = onLoadOlder;
  const firstId = messages[0]?.id ?? 0;
  useEffect(() => {
    const sentinel = topRef.current;
    if (!hasOlder || !sentinel || !onLoadOlderRef.current) return;
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (!entry.isIntersecting || loadingOlderRef.current || !onLoadOlderRef.current) return;
        loadingOlderRef.current = true;
        setLoadingOlder(true);
        void onLoadOlderRef.current().finally(() => {
          loadingOlderRef.current = false;
          setLoadingOlder(false);
        });
      },
      { root: listRef.current, rootMargin: "300px 0px 0px 0px" },
    );
    observer.observe(sentinel);
    return () => observer.disconnect();
  }, [hasOlder, firstId]);

  // Правку закрывает и закрытие переписки: сохранить её уже нельзя.
  useEffect(() => {
    if (!canWrite) setEditing(null);
  }, [canWrite]);

  function focusInput() {
    requestAnimationFrame(() => {
      primeKeyboard();
      inputRef.current?.focus();
    });
  }

  // Касание поля ставит фокус само, а не отдаёт его браузеру: перед фокусом шторка встаёт
  // над будущей клавиатурой (`primeKeyboard`), и iOS не сдвигает экран, чтобы показать поле.
  // Свой сдвиг iOS анимирует сама, страница за ним не успевает, и верх чата дёргался.
  const touchStart = useRef<{ x: number; y: number } | null>(null);
  function onInputTouchEnd(event: React.TouchEvent<HTMLInputElement | HTMLTextAreaElement>) {
    const start = touchStart.current;
    touchStart.current = null;
    const input = event.currentTarget;
    if (!start || document.activeElement === input) return;
    const touch = event.changedTouches[0];
    // Палец поехал — это прокрутка, а не нажатие.
    if (!touch || Math.hypot(touch.clientX - start.x, touch.clientY - start.y) > 10) return;
    event.preventDefault();
    primeKeyboard();
    input.focus({ preventScroll: true });
  }

  function reply(message: ChatMessage) {
    if (!onReplyTo) return;
    setEditing(null);
    onReplyTo({ text: chatPreview(message), who: message.mine ? "Вы" : peerName });
    focusInput();
  }

  function edit(message: ChatMessage) {
    onReplyTo?.(null);
    setEditing(message);
    setEditText(message.text);
    focusInput();
  }

  function cancelEdit() {
    setEditing(null);
    setEditText("");
  }

  async function copy(message: ChatMessage) {
    try {
      await navigator.clipboard.writeText(message.text);
      toast("Скопировано", "success");
    } catch {
      toast("Не получилось скопировать", "error");
    }
  }

  async function submit() {
    if (editing) {
      const text = editText.trim();
      if (!text || sending) return;
      if (text === editing.text || !onSaveEdit) return cancelEdit();
      if (await onSaveEdit(editing, text)) cancelEdit();
      return;
    }
    if (uploading || sending || (!draft.trim() && ready.length === 0)) return;
    if (await onSend(ready)) {
      drafts.forEach((d) => dropPreview(d.preview));
      setDrafts([]);
    }
  }

  const value = editing ? editText : draft;
  const ready = drafts.flatMap((d) => (d.uploaded ? [d.uploaded] : []));
  const uploading = drafts.some((d) => !d.uploaded);
  const canSend = editing
    ? Boolean(editText.trim()) && !sending
    : (Boolean(draft.trim()) || ready.length > 0) && !uploading && !sending;

  const composerProps = {
    id: inputId,
    ref: (node: HTMLInputElement | HTMLTextAreaElement | null) => { inputRef.current = node; },
    onTouchStart: (event: React.TouchEvent<HTMLInputElement | HTMLTextAreaElement>) => {
      const touch = event.touches[0];
      touchStart.current = touch ? { x: touch.clientX, y: touch.clientY } : null;
    },
    onTouchEnd: multiline ? undefined : onInputTouchEnd,
    value,
    onChange: (event: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
      if (editing) return setEditText(event.target.value);
      onDraft(event.target.value);
      onTyping?.();
    },
    onKeyDown: (event: React.KeyboardEvent<HTMLInputElement | HTMLTextAreaElement>) => {
      if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
        event.preventDefault();
        void submit();
      } else if (event.key === "Escape" && (editing || replyTo)) {
        event.preventDefault();
        if (editing) cancelEdit();
        else onReplyTo?.(null);
      }
    },
    placeholder: editing ? "Новый текст сообщения" : placeholder,
    autoComplete: "off",
    enterKeyHint: "send" as const,
    maxLength: 2000,
    className: multiline
      ? "min-h-11 max-h-36 min-w-0 flex-1 resize-none rounded-[22px] border-0 bg-proc-neutral px-4 py-2.5 text-base text-proc-ink [field-sizing:content] placeholder:text-proc-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-proc-accent md:text-sm"
      : "h-10 min-w-0 flex-1 rounded-full border border-[#DCE3EE] bg-[#F5F6F8] px-4 text-base text-[#14171F] placeholder:text-[#6B7280] focus:border-[#0B63E5] focus:bg-white focus:outline-none md:text-sm",
  };

  return (
    <div className={`flex min-h-0 flex-1 flex-col ${className}`}>
      {/* Пальцем текст ленты не выделяется и системное меню iOS не всплывает: удержание —
          это наше меню. Копировать есть в нём. Мышью выделять можно как обычно. Поле ввода
          вне ленты: `user-select: none` на нём в Safari ломает курсор. */}
      <div className="relative flex min-h-0 flex-1 flex-col">
        <div
          ref={listRef}
          tabIndex={onMessagesSeen ? 0 : undefined}
          role={onMessagesSeen ? "region" : undefined}
          aria-label={onMessagesSeen ? "Переписка" : undefined}
          onScroll={onMessagesSeen ? (event) => {
            atLatest.current = event.currentTarget.scrollTop >= -12;
            if (atLatest.current) setNewMessages(false);
          } : undefined}
          className="flex min-h-0 flex-1 flex-col-reverse overflow-y-auto overscroll-contain [-webkit-touch-callout:none] focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-proc-accent pointer-coarse:select-none"
        >
          <div className="flex flex-col gap-2 px-4 py-3.5">
            {hasOlder && messages.length > 0 ? (
              <div ref={topRef} className="flex h-6 items-center justify-center text-xs text-[#4B5563]">
                {loadingOlder ? (
                  <>
                    <Icon name="progress_activity" className="animate-spin text-base" />
                    <span className="sr-only">Загружаем более ранние сообщения</span>
                  </>
                ) : null}
              </div>
            ) : null}
            {loading && messages.length === 0 ? (
              <p className="py-6 text-center text-xs text-[#4B5563]">Загружаем переписку…</p>
            ) : messages.length === 0 ? (
              <p className="py-6 text-center text-xs text-[#4B5563]">{emptyText}</p>
            ) : (
              messages.map((message, index) => {
                const previous = messages[index - 1];
                const newDay = daySeparators && message.createdAt.slice(0, 10) !== previous?.createdAt.slice(0, 10);
                return (
                  <Fragment key={message.id}>
                    {newDay ? <DaySeparator iso={message.createdAt} /> : null}
                    {message.id === unreadFromId ? (
                      unreadLabel ? (
                        <div ref={unreadRef} className="my-1 flex items-center gap-3 text-xs font-semibold text-proc-accent">
                          <span className="h-px flex-1 bg-proc-accent/25" />
                          {unreadLabel}
                          <span className="h-px flex-1 bg-proc-accent/25" />
                        </div>
                      ) : <UnreadSeparator />
                    ) : null}
                    {unreadIds?.has(message.id) ? (
                      <span data-chat-unread={message.id} aria-hidden="true" className="-mb-2 h-px" />
                    ) : null}
                    {message.system ? (
                      <SystemLine text={message.text} />
                    ) : message.deleted ? (
                      <div className={`flex ${message.mine ? "justify-end" : "justify-start"}`}>
                        <div className="max-w-[84%] rounded-[18px] border border-dashed border-[#D0D5DD] px-3 py-2 text-xs italic text-[#4B5563]">
                          Сообщение удалено
                        </div>
                      </div>
                    ) : (
                      <Bubble
                        message={message}
                        procurement={multiline}
                        editingNow={editing?.id === message.id}
                        canReply={canReply && live(message)}
                        canEdit={canEditMessage(message)}
                        interactive={live(message)}
                        onReply={() => reply(message)}
                        onEdit={() => edit(message)}
                        onOpenPhoto={(url) => openPhotos(message.files, url)}
                        lifted={menu?.message.id === message.id}
                        onMenu={(rect) => setMenu({ message, rect })}
                      />
                    )}
                  </Fragment>
                );
              })
            )}
            {peerTyping ? <TypingDots who={peerName} /> : null}
            <div ref={bottomRef} aria-hidden className="h-px" />
          </div>
        </div>
        {newMessages ? (
          <button
            type="button"
            onClick={() => {
              if (listRef.current) listRef.current.scrollTop = 0;
              setNewMessages(false);
            }}
            className="absolute bottom-3 left-1/2 inline-flex min-h-11 -translate-x-1/2 items-center gap-1 whitespace-nowrap rounded-full border border-proc-border bg-proc-card px-3 text-[13px] font-semibold text-proc-accent shadow-sm hover:bg-proc-tint focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-proc-accent"
          >
            Новые сообщения
            <Icon name="arrow_downward" className="text-base" />
          </button>
        ) : null}
      </div>

      {footer && !closedNotice ? (
        footer
      ) : closedNotice ? (
        <div className="flex items-center gap-2 border-t border-[#EDF0F3] px-4 py-3.5 text-[13px] text-[#4B5563]">
          <Icon name="lock" className="shrink-0 text-base" />
          {closedNotice}
        </div>
      ) : (
        /* У самого низа экрана (`atScreenBottom`) поле отодвинуто от скруглённых углов на зону
           «домой», как в Telegram. Зона берётся из `env()`, а не из `--safe-bottom`: в
           установленном приложении та обнулена ради нижней панели кабинета, а шторка чата
           панель накрывает, и поле ввода оказывалось прямо на скруглении. С клавиатурой зону
           закрывает она сама (`--kb-inset`), и остаётся обычный зазор. Чат на странице стоит
           над нижней панелью, и отступ там был бы пустой полосой. */
        <div
          className={`flex flex-col gap-1.5 border-t ${
            multiline ? "border-proc-divider px-4 py-3.5 md:px-5" : "border-[#EDF0F3] px-2 pt-2 sm:px-3"
          } ${
            atScreenBottom
              ? "pb-[max(0.5rem,calc(env(safe-area-inset-bottom,0px)-var(--kb-inset,0px)))]"
              : multiline ? "" : "pb-2"
          }`}
        >
          {editing || replyTo ? (
            <div className="flex items-center gap-2 rounded-[10px] bg-[#F1F5FB] py-1 pl-2.5 pr-1 text-xs text-[#14171F]">
              <Icon name={editing ? "edit" : "undo"} className="shrink-0 text-sm text-[#0B63E5]" />
              <span className="flex min-w-0 flex-1 flex-col">
                <span className="font-bold text-[#0B4FB8]">
                  {editing ? "Редактирование" : `Ответ: ${replyTo?.who}`}
                </span>
                <span className="truncate text-[#374151]">{editing ? chatPreview(editing) : replyTo?.text}</span>
              </span>
              <button
                type="button"
                onClick={() => (editing ? cancelEdit() : onReplyTo?.(null))}
                aria-label={editing ? "Отменить правку" : "Отменить ответ"}
                className="flex size-8 shrink-0 items-center justify-center rounded-lg text-[#4B5563] hover:bg-[#E4E7EC]"
              >
                <Icon name="close" className="text-base" />
              </button>
            </div>
          ) : null}

          {composerTop}

          {drafts.length > 0 && !editing ? (
            <ul aria-label="Вложения" className="flex gap-2 overflow-x-auto px-1 pt-1">
              {drafts.map((d) => (
                <li key={d.id} className="relative shrink-0">
                  {d.kind === "image" ? (
                    /* eslint-disable-next-line @next/next/no-img-element */
                    <img
                      src={d.preview ?? d.uploaded?.thumbnail_url ?? d.uploaded?.url ?? ""}
                      alt={d.name}
                      className={`size-14 rounded-[10px] object-cover ${d.uploaded ? "" : "opacity-50"}`}
                    />
                  ) : (
                    <span
                      className={`flex h-14 w-28 items-center gap-1.5 rounded-[10px] border border-[#DCE3EE] bg-[#F5F6F8] px-2 text-[11px] leading-tight text-[#14171F] ${
                        d.uploaded ? "" : "opacity-50"
                      }`}
                    >
                      <Icon name="picture_as_pdf" className="shrink-0 text-xl text-[#D92D20]" />
                      <span className="line-clamp-2 break-all">{d.name}</span>
                    </span>
                  )}
                  {d.uploaded ? null : (
                    <span className="absolute inset-0 flex items-center justify-center" aria-label="Загружается">
                      <span className="size-5 animate-spin rounded-full border-2 border-[#0B63E5] border-t-transparent" />
                    </span>
                  )}
                  <button
                    type="button"
                    onClick={() => removeDraft(d)}
                    aria-label={`Убрать ${d.name}`}
                    className="absolute -right-1.5 -top-1.5 flex size-5 items-center justify-center rounded-full bg-[#14171F] text-white"
                  >
                    <Icon name="close" className="text-[13px]" />
                  </button>
                </li>
              ))}
            </ul>
          ) : null}

          <div className="flex items-end gap-1.5">
            {editing ? null : (
              <>
                <button
                  type="button"
                  onClick={() => fileRef.current?.click()}
                  disabled={drafts.length >= maxFiles}
                  aria-label={acceptsPdf ? "Приложить фото или файл" : "Приложить фото"}
                  className={`flex shrink-0 items-center justify-center rounded-full transition-[background-color,scale] duration-fast ease-out active:scale-[0.94] disabled:opacity-40 ${
                    multiline ? "size-11 text-proc-muted hover:bg-proc-neutral focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-proc-accent" : "size-10 text-[#4B5563] hover:bg-[#F1F3F6]"
                  }`}
                >
                  <Icon name="attach_file" className="rotate-45 text-[22px]" />
                </button>
                {/* Системный выбор: на телефоне сам предлагает «Фото», «Камера» и «Файлы». */}
                <input
                  ref={fileRef}
                  type="file"
                  accept={accept}
                  multiple
                  hidden
                  onChange={(event) => {
                    void attach(event.target.files);
                    event.target.value = "";
                  }}
                />
              </>
            )}
            <label className="sr-only" htmlFor={inputId}>
              {inputLabel}
            </label>
            {/* 16px на телефоне: меньший шрифт поля iOS увеличивает при фокусе, и экран съезжает. */}
            {multiline ? <textarea {...composerProps} rows={1} /> : <input {...composerProps} />}
            {composerButton}
            <button
              type="button"
              onClick={() => void submit()}
              disabled={!canSend}
              aria-label={editing ? "Сохранить правку" : "Отправить сообщение"}
              className={`flex shrink-0 items-center justify-center rounded-full text-white transition-[background-color,scale] duration-fast ease-out active:scale-[0.94] ${
                multiline ? "size-11 bg-proc-accent hover:bg-proc-accent/90 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-proc-accent disabled:bg-proc-neutral disabled:text-proc-muted" : "size-10 bg-[#0B63E5] hover:bg-[#0956C9] disabled:bg-[#DCE6F5] disabled:text-[#5B6B85]"
              }`}
            >
              <Icon name={editing ? "check" : "send"} className="text-lg" />
            </button>
          </div>
        </div>
      )}

      <Lightbox state={viewing} onIndexChange={(index) => setViewing((v) => (v ? { ...v, index } : v))} onClose={() => setViewing(null)} />

      {menu ? (
        <MessageMenu
          key={menu.message.id}
          message={menu.message}
          rect={menu.rect}
          mine={menu.message.mine}
          procurement={multiline}
          onClose={() => setMenu(null)}
          actions={[
            ...(canReply ? [{ icon: "undo" as const, label: "Ответить", run: () => reply(menu.message) }] : []),
            ...(menu.message.text
              ? [{ icon: "content_copy" as const, label: "Копировать", run: () => void copy(menu.message) }]
              : []),
            ...(canEditMessage(menu.message)
              ? [{ icon: "edit" as const, label: "Изменить", run: () => edit(menu.message) }]
              : []),
            ...(extraActions?.(menu.message) ?? []),
          ]}
        />
      ) : null}
    </div>
  );
}

type MenuItem = ChatAction;

/** Зазор между сообщением и меню под ним. */
const MENU_GAP = 8;

/**
 * Меню сообщения в духе мессенджеров: поверх всего экрана размытый фон, на нём копия
 * пузыря на том же месте, что и настоящий (тот на время прячется), и пункты прямо под ней.
 *
 * Если пузырь с меню не помещается между краями экрана, копия плавно съезжает, пока не
 * станут видны оба целиком. Слишком длинное сообщение не толкает меню за край: его копия
 * укорачивается и прокручивается внутри. Края берутся замером невидимой рамки с теми же
 * безопасными зонами и `--vv-bottom`, что у остального кабинета, а не числом в скрипте.
 *
 * Слой уходит порталом в `<body>`: шторка с обсуждением на телефоне сдвинута `translate`,
 * и `fixed` внутри неё отмерялся бы от шторки, а не от экрана. Клавиши (Tab, Escape) меню
 * гасит у себя: иначе ловушка фокуса шторки под ним вернула бы фокус в неё.
 */
function MessageMenu({
  message,
  rect,
  mine,
  procurement,
  actions,
  onClose,
}: {
  message: ChatMessage;
  rect: DOMRect;
  mine: boolean;
  procurement: boolean;
  actions: MenuItem[];
  onClose: () => void;
}) {
  const frameRef = useRef<HTMLDivElement>(null);
  const bubbleRef = useRef<HTMLDivElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const [place, setPlace] = useState<{ shift: number; maxHeight: number | null; left: number } | null>(null);
  const [closing, setClosing] = useState(false);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  // Фон и пункты срабатывают, только если нажатие на них и началось. Отпускание того же
  // пальца, что открыл меню удержанием, приходит щелчком в точку под ним, а там уже другое:
  // сообщение у низа экрана съехало вверх, освобождая место меню, и под пальцем оказывались
  // фон (меню закрывалось) или пункт (срабатывал сам, чаще всего «Изменить»).
  const downOnBackdrop = useRef(false);
  const downOnMenu = useRef(false);

  // Выделение, которое iOS успела начать до меню, гасим: иначе синяя рамка висит под размытием.
  useEffect(() => {
    window.getSelection()?.removeAllRanges();
  }, []);

  useLayoutEffect(() => {
    const frame = frameRef.current?.getBoundingClientRect();
    const menuNode = menuRef.current;
    const bubbleNode = bubbleRef.current;
    if (!frame || !menuNode || !bubbleNode) return;
    // Замер заодно фиксирует исходное положение: переход поедет от него.
    const menuH = menuNode.offsetHeight;
    const menuW = menuNode.offsetWidth;
    const bubbleH = bubbleNode.offsetHeight;
    const room = frame.height - menuH - MENU_GAP;
    const height = Math.min(bubbleH, room);
    let top = rect.top;
    if (top + height + MENU_GAP + menuH > frame.bottom) top = frame.bottom - menuH - MENU_GAP - height;
    if (top < frame.top) top = frame.top;
    // Меню под своим краем пузыря: у своих справа, у чужих слева — и не за край экрана.
    const wanted = mine ? rect.right - menuW : rect.left;
    const left = Math.max(frame.left, Math.min(wanted, frame.right - menuW));
    setPlace({ shift: top - rect.top, maxHeight: height < bubbleH ? height : null, left });
    menuNode.querySelector<HTMLElement>("[role=menuitem]")?.focus({ preventScroll: true });
  }, [rect, mine]);

  function close(then?: () => void) {
    if (closing) return;
    setClosing(true);
    window.setTimeout(() => {
      onCloseRef.current();
      then?.();
    }, motionMs("fast"));
  }

  // Поворот экрана или клавиатура меняют раскладку под копией: проще закрыть, чем догонять.
  useEffect(() => {
    const shut = () => onCloseRef.current();
    window.addEventListener("resize", shut);
    return () => window.removeEventListener("resize", shut);
  }, []);

  const shown = place !== null && !closing;
  const shift = shown ? place.shift : 0;

  return createPortal(
    <div
      // Меню открывается под пальцем, который ещё не отпущен, и следом удержание iOS выделяло
      // то, что теперь под ним: пункт «Ответить» или текст копии сообщения.
      className="fixed inset-0 z-[80] select-none [-webkit-touch-callout:none]"
      onKeyDown={(event) => {
        event.stopPropagation();
        if (event.key === "Escape") {
          event.preventDefault();
          close();
          return;
        }
        const items = Array.from(menuRef.current?.querySelectorAll<HTMLElement>("[role=menuitem]") ?? []);
        const at = items.indexOf(document.activeElement as HTMLElement);
        const step = event.key === "ArrowDown" || (event.key === "Tab" && !event.shiftKey) ? 1
          : event.key === "ArrowUp" || (event.key === "Tab" && event.shiftKey) ? -1 : 0;
        if (step && items.length) {
          event.preventDefault();
          items[(at + step + items.length) % items.length].focus();
        }
      }}
    >
      <div
        aria-hidden
        onPointerDown={() => {
          downOnBackdrop.current = true;
        }}
        onClick={() => {
          if (downOnBackdrop.current) close();
          downOnBackdrop.current = false;
        }}
        onContextMenu={(event) => {
          event.preventDefault();
          close();
        }}
        className={`absolute inset-0 bg-[#0B1220]/30 backdrop-blur-md transition-opacity ease-out ${
          shown ? "opacity-100 duration-base" : "opacity-0 duration-fast"
        }`}
      />
      {/* Рамка допустимого: безопасные зоны и низ экрана из переменных каркаса. */}
      <div
        ref={frameRef}
        aria-hidden
        className="pointer-events-none fixed inset-x-3 top-[max(0.75rem,env(safe-area-inset-top))] bottom-[calc(max(0.75rem,var(--safe-bottom,0px))_+_var(--vv-bottom,0px)_+_var(--kb-inset,0px))]"
      />
      <div
        style={{
          top: rect.top,
          left: rect.left,
          width: rect.width,
          translate: `0 ${shift}px`,
          transition: "translate var(--duration-base) var(--ease-settle)",
        }}
        className="pointer-events-none fixed"
      >
        <div
          ref={bubbleRef}
          style={place?.maxHeight ? { maxHeight: place.maxHeight } : undefined}
          className={`pointer-events-auto overflow-y-auto overscroll-contain shadow-[0_12px_32px_rgba(16,24,40,0.22)] ${bubbleClass(mine, procurement)}`}
        >
          <BubbleBody message={message} mine={mine} timeOnly={procurement} />
        </div>
        <div
          ref={menuRef}
          role="menu"
          onPointerDown={() => {
            downOnMenu.current = true;
          }}
          aria-label="Действия с сообщением"
          style={{ marginLeft: place ? place.left - rect.left : 0 }}
          className={`pointer-events-auto mt-2 flex w-56 origin-top flex-col overflow-hidden rounded-[16px] bg-white/95 py-1 shadow-[0_16px_40px_rgba(16,24,40,0.24)] backdrop-blur-lg transition-[opacity,scale] ease-settle ${
            shown ? "scale-100 opacity-100 duration-base" : "scale-90 opacity-0 duration-fast"
          } ${mine ? "origin-top-right" : "origin-top-left"}`}
        >
          {actions.map((action, index) => (
            <button
              key={action.label}
              type="button"
              role="menuitem"
              onClick={(event) => {
                // `detail === 0` — нажали с клавиатуры: указателя не было вовсе.
                if (!downOnMenu.current && event.detail !== 0) return;
                downOnMenu.current = false;
                close(action.run);
              }}
              className={`flex min-h-12 items-center gap-3 px-4 text-left text-[15px] font-semibold text-[#14171F] outline-none transition-colors hover:bg-[#F1F5FB] focus-visible:bg-[#F1F5FB] ${
                index > 0 ? "border-t border-[#EDF0F3]" : ""
              }`}
            >
              <Icon name={action.icon} className="text-xl text-[#0B63E5]" />
              {action.label}
            </button>
          ))}
        </div>
      </div>
    </div>,
    document.body,
  );
}

function bubbleClass(mine: boolean, procurement: boolean): string {
  if (procurement) {
    return `flex flex-col gap-1 rounded-2xl px-3.5 py-2.5 ${
      mine ? "bg-proc-accent text-white" : "bg-proc-neutral text-proc-ink"
    }`;
  }

  return `flex flex-col gap-1 px-3 py-2 ${
    mine
      ? "rounded-[18px_18px_6px_18px] bg-[#0B63E5] text-white"
      : "rounded-[18px_18px_18px_6px] border border-[#E4E7EC] bg-white text-[#14171F]"
  }`;
}

/** Содержимое пузыря: одно на ленту и на копию в меню (у копии фото не открываются). */
function BubbleBody({
  message,
  mine,
  timeOnly,
  onOpenPhoto,
}: {
  message: ChatMessage;
  mine: boolean;
  timeOnly: boolean;
  onOpenPhoto?: (url: string) => void;
}) {
  const files = message.files;
  const photos = files.filter((file) => file.kind === "image");
  const docs = files.filter((file) => file.kind !== "image");
  return (
    <>
      {message.quote ? (
        <span
          className={`rounded-[8px] border-l-2 px-2 py-1 text-xs leading-snug ${
            mine ? "border-white/60 bg-white/15 text-white" : "border-[#0B63E5] bg-[#F1F5FB] text-[#14171F]"
          }`}
        >
          <strong className="block">{message.quote.who}</strong>
          <span className="line-clamp-2">{message.quote.text}</span>
        </span>
      ) : null}
      {photos.length > 0 ? (
        <span className={`grid gap-1 ${photos.length > 1 ? "grid-cols-2" : ""}`}>
          {photos.map((file) => (
            <button
              key={file.url}
              type="button"
              onClick={onOpenPhoto ? () => onOpenPhoto(file.url) : undefined}
              tabIndex={onOpenPhoto ? undefined : -1}
              aria-label={`Открыть фото ${file.original_name}`}
              className={`block overflow-hidden rounded-[12px] bg-black/5 ${
                // Рамка задана до загрузки фото: иначе лента прыгала бы на каждой картинке.
                photos.length > 1 ? "aspect-square w-28 max-w-full" : "aspect-[4/3] w-56 max-w-full"
              }`}
            >
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={file.thumbnail_url ?? file.url}
                alt=""
                loading="lazy"
                draggable={false}
                className="size-full object-cover"
              />
            </button>
          ))}
        </span>
      ) : null}
      {docs.map((file) => (
        <a
          key={file.url}
          href={file.url}
          target="_blank"
          rel="noopener"
          className={`flex min-w-0 items-center gap-2 rounded-[10px] px-2 py-1.5 text-[13px] leading-tight ${
            mine ? "bg-white/15 text-white" : "bg-[#F1F5FB] text-[#14171F]"
          }`}
        >
          <Icon name="picture_as_pdf" className={`shrink-0 text-xl ${mine ? "text-white" : "text-[#D92D20]"}`} />
          <span className="min-w-0 truncate">{file.original_name}</span>
        </a>
      ))}
      {message.text ? (
        <span className="whitespace-pre-line text-sm leading-snug [overflow-wrap:anywhere]">{message.text}</span>
      ) : null}
      <span className={`self-end text-[11px] tabular-nums ${mine ? "text-[#D6E4FB]" : "text-[#6B7280]"}`}>
        {message.edited ? "изменено · " : ""}
        {timeLabel(message.createdAt, timeOnly)}
        {message.status === "sending" ? (
          <Icon name="schedule" title="Отправляется" className="ml-1 align-[-2px] text-[13px]" />
        ) : message.status ? (
          <span className="ml-1 inline-flex align-[-2px] text-white">
            <Ticks state={message.status} />
          </span>
        ) : null}
      </span>
    </>
  );
}

/**
 * Пузырь с жестами. Смахивание и удержание — только пальцем (`pointerType` не `mouse`): у мыши
 * для того же кнопки при наведении и правая кнопка. Вертикальную прокрутку отдаём браузеру
 * (`touch-action: pan-y`), горизонталь — наша.
 */
function Bubble({
  message,
  procurement,
  editingNow,
  lifted,
  canReply,
  canEdit,
  interactive,
  onReply,
  onEdit,
  onOpenPhoto,
  onMenu,
}: {
  message: ChatMessage;
  procurement: boolean;
  editingNow: boolean;
  /** Сообщение сейчас «поднято» в меню: на месте остаётся пустота под его копией. */
  lifted: boolean;
  canReply: boolean;
  canEdit: boolean;
  /** Меню и жесты: у сообщения в пути их нет. */
  interactive: boolean;
  onReply: () => void;
  onEdit: () => void;
  onOpenPhoto: (url: string) => void;
  onMenu: (rect: DOMRect) => void;
}) {
  const mine = message.mine;
  const [dx, setDx] = useState(0);
  const bubbleRef = useRef<HTMLDivElement>(null);
  const openMenu = () => {
    const node = bubbleRef.current;
    if (node && interactive) onMenu(node.getBoundingClientRect());
  };
  const gesture = useRef<{
    id: number;
    x: number;
    y: number;
    axis: "x" | "y" | null;
    armed: boolean;
    hold: ReturnType<typeof setTimeout> | null;
    held: boolean;
  } | null>(null);

  function end(apply: boolean) {
    const g = gesture.current;
    if (!g) return;
    if (g.hold) clearTimeout(g.hold);
    if (apply && g.armed && canReply) onReply();
    gesture.current = null;
    setDx(0);
  }

  return (
    <div
      className={`group relative flex items-center gap-1.5 ${mine ? "flex-row-reverse" : ""}`}
      onContextMenu={(event) => {
        // Правая кнопка мыши и долгое нажатие на Android приходят сюда же: своё меню вместо
        // системного, иначе поверх пузыря встаёт меню выделения текста.
        event.preventDefault();
        openMenu();
      }}
    >
      {/* Стрелка «ответить», проявляется из-под пузыря при смахивании. */}
      <span
        aria-hidden
        className={`pointer-events-none absolute right-1 top-1/2 flex size-8 -translate-y-1/2 items-center justify-center rounded-full bg-[#EAF2FE] text-[#0B63E5] transition-[opacity,scale] duration-fast ease-out ${
          dx < -SWIPE_SLOP ? "opacity-100" : "opacity-0"
        } ${dx <= -SWIPE_REPLY ? "scale-110" : "scale-90"}`}
      >
        <Icon name="undo" className="text-base" />
      </span>

      <div
        ref={bubbleRef}
        onPointerDown={(event) => {
          if (event.pointerType === "mouse") return;
          const hold = setTimeout(() => {
            if (gesture.current && gesture.current.axis === null) {
              gesture.current.held = true;
              haptic("tick");
              openMenu();
            }
          }, LONG_PRESS_MS);
          gesture.current = { id: event.pointerId, x: event.clientX, y: event.clientY, axis: null, armed: false, hold, held: false };
        }}
        onPointerMove={(event) => {
          const g = gesture.current;
          if (!g || g.id !== event.pointerId || g.held) return;
          const mx = event.clientX - g.x;
          const my = event.clientY - g.y;
          if (g.axis === null) {
            if (Math.abs(mx) < SWIPE_SLOP && Math.abs(my) < SWIPE_SLOP) return;
            if (g.hold) clearTimeout(g.hold);
            g.axis = Math.abs(mx) > Math.abs(my) && mx < 0 && canReply ? "x" : "y";
            if (g.axis === "x") event.currentTarget.setPointerCapture(event.pointerId);
          }
          if (g.axis !== "x") return;
          const next = Math.max(-SWIPE_MAX, Math.min(0, mx));
          const armed = next <= -SWIPE_REPLY;
          if (armed && !g.armed) haptic("tick");
          g.armed = armed;
          setDx(next);
        }}
        onPointerUp={() => end(true)}
        onPointerCancel={() => end(false)}
        style={{
          translate: dx ? `${dx}px 0` : undefined,
          transition: dx ? "none" : "translate var(--duration-base) var(--ease-settle)",
        }}
        className={`${procurement ? "max-w-[78%]" : "max-w-[84%]"} touch-pan-y [-webkit-touch-callout:none] pointer-coarse:select-none ${bubbleClass(mine, procurement)} ${
          editingNow ? "ring-2 ring-[#9FC3F7] ring-offset-1" : ""
        } ${lifted ? "opacity-0" : ""}`}
      >
        <BubbleBody message={message} mine={mine} timeOnly={procurement} onOpenPhoto={onOpenPhoto} />
      </div>

      {canReply || canEdit ? (
        <span className="flex shrink-0 gap-0.5 opacity-0 transition-opacity duration-fast group-hover:opacity-100 group-focus-within:opacity-100 pointer-coarse:hidden">
          {canReply ? (
            <button
              type="button"
              onClick={onReply}
              aria-label="Ответить на сообщение"
              className="flex size-8 items-center justify-center rounded-lg text-[#4B5563] hover:bg-[#EEF1F5]"
            >
              <Icon name="undo" className="text-base" />
            </button>
          ) : null}
          {canEdit ? (
            <button
              type="button"
              onClick={onEdit}
              aria-label="Изменить сообщение"
              className="flex size-8 items-center justify-center rounded-lg text-[#4B5563] hover:bg-[#EEF1F5]"
            >
              <Icon name="edit" className="text-base" />
            </button>
          ) : null}
        </span>
      ) : null}
    </div>
  );
}
