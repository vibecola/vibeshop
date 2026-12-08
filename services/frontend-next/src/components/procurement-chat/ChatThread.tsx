"use client";

import { useMemo } from "react";

import { ChatThread as Chat } from "@/components/chat/ChatThread";
import { chatPreview, type ChatFile, type ChatMessage, type ChatQuote } from "@/components/chat/types";
import {
  uploadProcurementImage,
  uploadProcurementPdf,
  type PdfProgress,
  type ProcurementMessage,
  type UploadedFile,
} from "@/lib/procurement";

/**
 * Обсуждение заявки комплектации — одно на обе стороны: панель дизайнера и карточка заявки
 * компании. Сам мессенджер общий (`components/chat`); здесь только перевод: сообщения
 * заявки в общую форму, загрузка вложений ручками своей стороны, ответы и правка включены.
 */

export type ChatRole = "designer" | "company";
export type ReplyQuote = ChatQuote;

/** Подпись сообщения без текста: «Фото» или «Файл» — для цитаты, плашки и сводки ветки. */
export function messagePreview(message: ProcurementMessage): string {
  return chatPreview({ text: message.text, files: message.files ?? [] });
}

const CLOSED_NOTICE = "Заявка закрыта, обсуждение завершено. Переписка сохранена.";

function toChat(message: ProcurementMessage, me: ChatRole): ChatMessage {
  return {
    id: message.id,
    mine: message.sender_role === me,
    system: message.sender_role === "system",
    text: message.text,
    files: message.files ?? [],
    quote: message.quote_text ? { who: message.quote_sender ?? "", text: message.quote_text } : null,
    createdAt: message.created_at,
    edited: Boolean(message.edited_at),
  };
}

function toUploaded(file: ChatFile): UploadedFile {
  return { url: file.url, thumbnail_url: file.thumbnail_url, kind: file.kind, original_name: file.original_name };
}

export function ChatThread({
  messages,
  me,
  closed,
  onSend,
  onSaveEdit,
  uploadBase,
  ...rest
}: {
  messages: ProcurementMessage[];
  /** Чья это сторона: свои пузыри справа и синие. */
  me: ChatRole;
  peerName: string;
  loading?: boolean;
  /** Заявка закрыта: переписка остаётся, писать и править нельзя (сервер ответит 409). */
  closed: boolean;
  peerTyping: boolean;
  emptyText: string;
  placeholder: string;
  inputLabel: string;
  draft: string;
  onDraft: (value: string) => void;
  replyTo: ReplyQuote | null;
  onReplyTo: (quote: ReplyQuote | null) => void;
  sending: boolean;
  /** Отправить черновик с готовыми вложениями; `true` — ушло, и вложения снимаются с поля. */
  onSend: (files: UploadedFile[]) => Promise<boolean>;
  /** Сохранить правку; `true` — сохранилось, поле возвращается к черновику нового сообщения. */
  onSaveEdit: (message: ProcurementMessage, text: string) => Promise<boolean>;
  /** Куда грузить вложения: `/api/procurement` дизайнера или `/api/procurement/company`. */
  uploadBase: string;
  /** Поле стоит у самого низа экрана (шторка чата на телефоне): отодвинуть от скруглённых углов. */
  atScreenBottom?: boolean;
  /** Есть сообщения старше загруженных: догружаются, когда долистают до верха. */
  hasOlder?: boolean;
  onLoadOlder?: () => Promise<void>;
  unreadFromId?: number;
  unreadLabel?: string;
  unreadIds?: ReadonlySet<number>;
  onMessagesSeen?: (throughId: number) => void;
  multiline?: boolean;
  className?: string;
}) {
  const items = useMemo(() => messages.map((message) => toChat(message, me)), [messages, me]);
  const byId = useMemo(() => new Map(messages.map((message) => [message.id, message])), [messages]);

  return (
    <Chat
      {...rest}
      messages={items}
      inputId={`chat-input-${me}`}
      closedNotice={closed ? CLOSED_NOTICE : null}
      onSend={(files) => onSend(files.map(toUploaded))}
      onSaveEdit={(message, text) => {
        const original = byId.get(message.id);
        return original ? onSaveEdit(original, text) : Promise.resolve(false);
      }}
      upload={(file) => {
        const pdf = file.type === "application/pdf" || /\.pdf$/i.test(file.name);
        return pdf ? uploadProcurementPdf(file, {} as PdfProgress, uploadBase) : uploadProcurementImage(file, uploadBase);
      }}
    />
  );
}
