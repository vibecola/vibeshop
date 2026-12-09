"use client";

import { useEffect, useRef, useState } from "react";

import { useSupportEvents } from "@/components/support/useSupportSocket";
import { useToast } from "@/components/ui/Toast";
import {
  editRequestMessage,
  loadRequestMessages,
  mergeLatest,
  prependOlder,
  sendRequestMessage,
  type ProcurementMessage,
  type UploadedFile,
} from "@/lib/procurement";
import { sendProcurementTyping } from "@/lib/support-socket";

import { useThreadTyping } from "./useProcurementSignals";

/**
 * Ветка обсуждения заявки с одной компанией: чтение страницами, перечитывание по сигналу,
 * отправка, правка и «печатает…». Разметку рисует `procurement-chat/ChatThread`, здесь только
 * состояние: одна ветка — одно место, где оно живёт.
 */
export function useRequestChat({
  requestId,
  companyId,
  closed,
  liveCount = 0,
  onMessagesRead,
  onMessageSent,
}: {
  requestId: number;
  companyId: number;
  closed: boolean;
  /**
   * Сколько сообщений в ветке по последней сводке проекта. Выросло — компания написала,
   * пока ветка открыта: она перечитывается, а не ждёт, пока её откроют заново.
   */
  liveCount?: number;
  onMessagesRead?: (requestId: number, companyId: number, count: number) => void;
  onMessageSent?: (msg: ProcurementMessage) => void;
}) {
  const [messages, setMessages] = useState<ProcurementMessage[]>([]);
  const [loading, setLoading] = useState(false);
  const [hasOlder, setHasOlder] = useState(false);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [replyTo, setReplyTo] = useState<{ text: string; who: string } | null>(null);
  // «Компания печатает…» в этой ветке; точки снимаются, как только пришла её реплика.
  const peer = useThreadTyping(requestId, companyId, "company");
  const toast = useToast();
  const onReadRef = useRef(onMessagesRead);
  onReadRef.current = onMessagesRead;

  useEffect(() => {
    setReplyTo(null);
    setDraft("");
  }, [requestId, companyId]);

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
    if (loadedCount.current < 0) setLoading(true);
    loadRequestMessages(requestId, companyId)
      .then((res) => {
        if (stale) return;
        // Первое чтение берёт последнюю страницу как есть; перечитывание кладёт её поверх
        // загруженного, и догруженное листанием вверх не пропадает.
        const first = loadedCount.current < 0;
        setMessages((prev) => (first ? res.messages : mergeLatest(prev, res.messages)));
        if (first) setHasOlder(Boolean(res.has_more));
        const total = res.total ?? res.messages.length;
        if (total > loadedCount.current && !first) peer.clear();
        loadedCount.current = total;
        onReadRef.current?.(requestId, companyId, total);
      })
      .catch(() => {
        if (!stale && loadedCount.current < 0) {
          setMessages([]);
          setHasOlder(false);
        }
      })
      .finally(() => {
        if (!stale) setLoading(false);
      });
    return () => {
      stale = true;
    };
    // `peer` меняется на каждом рендере; его `clear` стабилен по смыслу.
    // eslint-disable-next-line react-hooks/exhaustive-deps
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

  async function send(files: UploadedFile[]): Promise<boolean> {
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

  return {
    messages,
    loading,
    hasOlder,
    loadOlder,
    draft,
    typeDraft,
    replyTo,
    setReplyTo,
    sending,
    send,
    saveEdit,
    peerTyping: peer.typing,
  };
}
