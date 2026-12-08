"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ChatThread } from "@/components/chat/ChatThread";
import type { ChatAction, ChatFile, ChatMessage } from "@/components/chat/types";
import { Icon } from "@/components/icons";
import { markRead, uploadImage, type AiResult, type SupportMessage } from "@/lib/support";

import type { useTicketChat } from "./useTicketChat";

/**
 * Переписка обращения в поддержку — на общем мессенджере (`components/chat`), том же, что у
 * обсуждения заявок: те же пузыри, меню удержанием, скрепка, клавиатура на телефоне. Здесь
 * только перевод сообщений обращения в общую форму и то, чего у заявок нет:
 *
 * - отправка в пути (часы), галочки «дошло / прочитано», черта «Непрочитанные», дни;
 * - удалённое сообщение — серая плашка; «Удалить» и «История правок» — пунктами меню;
 * - отметка «прочитано», только когда низ ленты на виду и вкладка открыта (дебаунс тут);
 * - у админа кнопка «Переписать официально» и вариант нейросети над полем.
 *
 * Ответов с цитатой у обращений нет (сервер их не хранит), поэтому смахивания нет. Вложения —
 * только фото: так их принимает ручка поддержки.
 */

/** Не чаще одного запроса на новый максимум id, и не сразу — вдруг пролистнули мимо. */
const MARK_READ_DEBOUNCE_MS = 500;

/** Что мессенджеру нужно от `useTicketChat`: без самого обращения, у кабинета и админки оно разное. */
type Chat = Pick<
  ReturnType<typeof useTicketChat>,
  | "messages"
  | "pending"
  | "peerLastReadId"
  | "unreadFromId"
  | "typing"
  | "loading"
  | "setError"
  | "send"
  | "edit"
  | "notifyTyping"
>;

function photo(media: { url: string; thumbnail_url: string | null }): ChatFile {
  return { url: media.url, thumbnail_url: media.thumbnail_url, kind: "image", original_name: "Фото" };
}

export function SupportChat({
  base,
  ticketId,
  chat,
  peerName,
  placeholder,
  inputLabel,
  closedNotice = null,
  footer,
  onMarked,
  onDelete,
  onHistory,
  onRewrite,
  atScreenBottom = false,
}: {
  /** `/api/support` автора или `/api/admin/support`: куда слать отметку «прочитано». */
  base: string;
  ticketId: number;
  chat: Chat;
  /** Кто собеседник: подпись «печатает…». */
  peerName: string;
  placeholder: string;
  inputLabel: string;
  closedNotice?: string | null;
  /** Вместо поля ввода: у админа «Принять в работу» или «ведёт такой-то». */
  footer?: React.ReactNode;
  /** Отметка дошла до сервера: экран гасит бейджи. */
  onMarked: () => void;
  /** Спросить и удалить: вопрос (шторка) — у экрана, текст предупреждения у сторон разный. */
  onDelete: (message: SupportMessage) => void;
  /** История правок — только у админа. */
  onHistory?: (message: SupportMessage) => void;
  /** «Переписать официально» — только у админа. */
  onRewrite?: (text: string) => Promise<AiResult>;
  atScreenBottom?: boolean;
}) {
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [proposal, setProposal] = useState<string | null>(null);
  const [rewriting, setRewriting] = useState(false);

  // Черновик принадлежит обращению: на соседнем его быть не должно.
  useEffect(() => {
    setDraft("");
    setProposal(null);
  }, [ticketId]);

  const byId = useMemo(() => new Map(chat.messages.map((message) => [message.id, message])), [chat.messages]);
  const items = useMemo<ChatMessage[]>(() => {
    const read = chat.peerLastReadId;
    const sent = chat.messages.map(
      (message): ChatMessage => ({
        id: message.id,
        mine: message.is_mine,
        text: message.body,
        files: message.media.map(photo),
        createdAt: message.created_at,
        edited: message.is_edited,
        deleted: message.is_deleted,
        system: message.author_role === "system",
        status: message.is_mine ? (read !== null && message.id <= read ? "read" : "sent") : undefined,
        // У сообщения из одних фото править нечего: пустое тело сервер не примет.
        editable: message.body.trim().length > 0,
      }),
    );
    const pending = chat.pending.map(
      (item): ChatMessage => ({
        id: item.tempId,
        mine: true,
        text: item.body,
        files: item.imageUrls.map((url) => photo({ url, thumbnail_url: null })),
        createdAt: item.createdAt,
        status: "sending",
      }),
    );
    return [...sent, ...pending];
  }, [chat.messages, chat.pending, chat.peerLastReadId]);

  // Докуда отметка уже ушла. Сброс на смене обращения — до самой отметки: иначе новое
  // сравнилось бы со счётчиком прошлой переписки и при меньших номерах не отметилось никогда.
  const sentUpTo = useRef(0);
  const markTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => {
    sentUpTo.current = 0;
    return () => clearTimeout(markTimer.current);
  }, [ticketId]);
  const onMarkedRef = useRef(onMarked);
  onMarkedRef.current = onMarked;
  const onBottomSeen = useCallback(
    (lastId: number) => {
      if (lastId <= sentUpTo.current) return;
      clearTimeout(markTimer.current);
      markTimer.current = setTimeout(() => {
        if (document.visibilityState !== "visible" || lastId <= sentUpTo.current) return;
        const previous = sentUpTo.current;
        sentUpTo.current = lastId;
        void markRead(base, ticketId, lastId).then((confirmed) => {
          if (confirmed === null) {
            // До сервера не дошли: без отката метки повторной попытки не будет вовсе.
            if (sentUpTo.current === lastId) sentUpTo.current = previous;
            return;
          }
          onMarkedRef.current();
        });
      }, MARK_READ_DEBOUNCE_MS);
    },
    [base, ticketId],
  );

  async function send(files: ChatFile[]): Promise<boolean> {
    setSending(true);
    const ok = await chat.send(draft.trim(), files.map((file) => file.url));
    setSending(false);
    if (ok) {
      setDraft("");
      setProposal(null);
    }
    return ok;
  }

  async function rewrite() {
    const source = draft.trim();
    if (!onRewrite || rewriting || !source) return;
    setRewriting(true);
    const result = await onRewrite(source);
    setRewriting(false);
    if (!result.ok) {
      // Текст в поле не трогаем: черновик человека дороже ответа нейросети.
      chat.setError(result.error);
      return;
    }
    setProposal(result.text);
  }

  const extraActions = (message: ChatMessage): ChatAction[] => {
    const original = byId.get(message.id);
    if (!original) return [];
    const actions: ChatAction[] = [];
    if (onHistory && original.is_edited) {
      actions.push({ icon: "history", label: "История правок", run: () => onHistory(original) });
    }
    if (original.is_mine && !original.is_deleted) {
      actions.push({ icon: "delete", label: "Удалить", run: () => onDelete(original) });
    }
    return actions;
  };

  return (
    <ChatThread
      key={ticketId}
      messages={items}
      peerName={peerName}
      loading={chat.loading}
      closedNotice={closedNotice}
      footer={footer}
      peerTyping={chat.typing}
      emptyText="Сообщений пока нет."
      placeholder={placeholder}
      inputLabel={inputLabel}
      inputId={`support-input-${ticketId}`}
      draft={draft}
      onDraft={setDraft}
      sending={sending}
      onSend={send}
      onSaveEdit={(message, text) => chat.edit(message.id, text)}
      upload={async (file) => {
        const result = await uploadImage(file);
        if (!result.ok) throw new Error(result.error);
        return photo(result.media);
      }}
      accept="image/jpeg,image/png,image/webp,image/gif"
      extraActions={extraActions}
      unreadFromId={chat.unreadFromId}
      daySeparators
      onBottomSeen={onBottomSeen}
      onTyping={chat.notifyTyping}
      atScreenBottom={atScreenBottom}
      composerTop={
        proposal !== null ? (
          <div className="rounded-[10px] bg-[#F1F5FB] px-3 py-2">
            <p className="flex items-center gap-2 text-xs text-[#4B5563]">
              <Icon name="star_shine" className="shrink-0 text-base text-[#0B63E5]" />
              Нейросеть предлагает. Ваш текст останется, пока вы не нажмёте «Заменить».
            </p>
            <p className="mt-1.5 max-h-40 overflow-y-auto whitespace-pre-wrap text-sm leading-snug text-[#14171F]">
              {proposal}
            </p>
            <div className="mt-2 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setProposal(null)}
                className="rounded-lg px-3 py-1.5 text-xs font-bold text-[#4B5563] hover:bg-[#E4E7EC]"
              >
                Отклонить
              </button>
              <button
                type="button"
                onClick={() => {
                  setDraft(proposal);
                  setProposal(null);
                }}
                className="flex items-center gap-1 rounded-lg bg-[#0B63E5] px-3 py-1.5 text-xs font-bold text-white hover:bg-[#0956C9]"
              >
                <Icon name="check" className="text-base" />
                Заменить
              </button>
            </div>
          </div>
        ) : null
      }
      composerButton={
        onRewrite ? (
          <button
            type="button"
            onClick={() => void rewrite()}
            disabled={rewriting || sending || !draft.trim()}
            aria-label="Переписать официально"
            title="Переписать официально"
            className="hidden size-10 shrink-0 items-center justify-center rounded-full text-[#4B5563] transition-colors hover:bg-[#F1F3F6] disabled:opacity-40 md:flex"
          >
            <Icon
              name={rewriting ? "progress_activity" : "star_shine"}
              className={`text-[22px] ${rewriting ? "animate-spin" : ""}`}
            />
          </button>
        ) : null
      }
    />
  );
}
