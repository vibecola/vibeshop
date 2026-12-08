"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import {
  deleteMessage as apiDeleteMessage,
  editMessage as apiEditMessage,
  fetchMessagesSince,
  fetchTicket,
  sendMessage,
  type AuthorRole,
  type SupportMessage,
  type TicketDetail,
} from "@/lib/support";
import { sendTyping } from "@/lib/support-socket";

import { useSupportEvents, useSupportStatus } from "./useSupportSocket";

/**
 * Состояние одной открытой переписки: карточка, лента, галочки, «печатает…».
 *
 * Один хук на обе стороны — кабинет и админку. Отличаются они базой адресов и
 * тем, чья реплика считается чужой (`peerRole`), а всё остальное — догон после
 * обрыва, дедупликация, оптимистичная отправка — устроено одинаково, и второй
 * экземпляр этой логики разошёлся бы с первым на первой же правке.
 *
 * Главное правило контракта соблюдается буквально: сокет только сообщает, что
 * что-то изменилось, а данные берутся из HTTP-ответа. Поэтому потерянное
 * соединение ничего не теряет — при следующем открытии сокета лента догоняется
 * запросом `since`.
 */

/**
 * Сообщение, которое существует пока только в этой вкладке: `POST` ещё не
 * ответил. Отрицательный id — чтобы оно не столкнулось с настоящими и
 * сортировалось после них.
 */
export type PendingMessage = {
  tempId: number;
  body: string;
  imageUrls: string[];
  createdAt: string;
};

/**
 * Разрыв, после которого лента перечитывается целиком, а не догоняется.
 *
 * `since` приносит только НОВЫЕ сообщения. Правки и удаления, случившиеся за
 * время разрыва, через него не приедут никогда: у них тот же id. На коротком
 * обрыве этим можно пренебречь, на пятиминутном — уже нет.
 */
const FULL_RELOAD_AFTER_MS = 5 * 60_000;

/** Сколько держится «печатает…», если следующего сигнала не пришло. */
const TYPING_TTL_MS = 3_000;

type Options<T extends TicketDetail> = {
  base: string;
  ticketId: number | null;
  /** Чьи сообщения считаются чужими: у кабинета — админские, у админки — авторские. */
  peerRole: AuthorRole;
  /**
   * Чьи удаления не оставляют следа: сообщение исчезает из ленты целиком, а не
   * превращается в плашку «Сообщение удалено».
   *
   * Кабинет передаёт сюда `admin`: плашка на месте ответа поддержки сама по
   * себе является сообщением («вам что-то написали и передумали»), а удаляют
   * там обычно опечатку или ответ не в тот тикет. В админке следа не убираем —
   * там плашка держит ход разговора.
   *
   * Сервер удалённые ответы поддержки автору и не отдаёт; здесь то же правило
   * для уже нарисованной ленты, которой событие приходит по сокету.
   */
  hideDeletedFrom?: AuthorRole;
  /** Вызывается, когда карточка приехала: экран обновляет шапку и список. */
  onTicket?: (ticket: T) => void;
};

export function useTicketChat<T extends TicketDetail>({
  base,
  ticketId,
  peerRole,
  hideDeletedFrom,
  onTicket,
}: Options<T>) {
  const [ticket, setTicket] = useState<T | null>(null);
  const [messages, setMessages] = useState<SupportMessage[]>([]);
  const [pending, setPending] = useState<PendingMessage[]>([]);
  const [peerLastReadId, setPeerLastReadId] = useState<number | null>(null);
  const [unreadFromId, setUnreadFromId] = useState<number | null>(null);
  const [typing, setTyping] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const status = useSupportStatus();
  const typingTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Догон и резервный опрос спрашивают «докуда я дочитал» из таймера и из
  // обработчика подключения, то есть из замыканий, созданных задолго до.
  // Через состояние там виден снимок ленты на момент создания замыкания, и
  // `since` навсегда застыл бы на нём.
  const messagesRef = useRef<SupportMessage[]>([]);
  const disconnectedAt = useRef<number | null>(null);
  const onTicketRef = useRef(onTicket);
  onTicketRef.current = onTicket;

  messagesRef.current = messages;

  /** Слить пришедшее сообщение с лентой по id: событие и ответ `POST` про одно
   *  и то же сообщение приходят в непредсказуемом порядке. */
  const mergeMessage = useCallback((incoming: SupportMessage) => {
    setMessages((prev) => {
      const index = prev.findIndex((item) => item.id === incoming.id);
      if (index >= 0) {
        const next = [...prev];
        next[index] = incoming;
        return next;
      }
      // Вставка по возрастанию id, а не в конец: догон `since` приходит пачкой,
      // а событие о более раннем сообщении могло опоздать.
      const at = prev.findIndex((item) => item.id > incoming.id);
      if (at < 0) return [...prev, incoming];
      return [...prev.slice(0, at), incoming, ...prev.slice(at)];
    });
  }, []);

  const loadTicket = useCallback(
    async (id: number, { silent = false }: { silent?: boolean } = {}) => {
      if (!silent) setLoading(true);
      const data = await fetchTicket<T>(base, id);
      if (!silent) setLoading(false);
      if (!data) {
        if (!silent) setError("Не удалось загрузить обращение");
        return;
      }
      setError(null);
      setTicket(data);
      setMessages(data.messages);
      setPeerLastReadId(data.peer_last_read_id);
      onTicketRef.current?.(data as T);

      // Черта «Новые сообщения» ставится один раз, при открытии, и дальше не
      // ездит: она отвечает на вопрос «с чего я остановился», а не «что пришло
      // за последнюю секунду». Считается так же, как счётчик на сервере — по
      // роли автора, а не по `is_mine`: у админки чужое сообщение соседнего
      // администратора непрочитанным не считается.
      if (data.unread_count > 0) {
        const peers = data.messages.filter(
          (item) => !item.is_deleted && item.author_role === peerRole,
        );
        const first = peers[peers.length - data.unread_count];
        setUnreadFromId(first ? first.id : null);
      } else {
        setUnreadFromId(null);
      }
    },
    [base, peerRole],
  );

  // Смена обращения: всё прежнее стирается сразу, до ответа сервера. Иначе на
  // долю секунды видна чужая переписка под новым заголовком.
  useEffect(() => {
    setMessages([]);
    setPending([]);
    setTicket(null);
    setPeerLastReadId(null);
    setUnreadFromId(null);
    setTyping(false);
    setError(null);
    if (ticketId === null) return;
    void loadTicket(ticketId);
  }, [ticketId, loadTicket]);

  // Догон после (пере)подключения. Считается по `epoch`, а не по состоянию:
  // после двух обрывов подряд состояние то же самое, а догонять надо дважды.
  useEffect(() => {
    if (ticketId === null) return;
    if (status.state !== "online") {
      if (disconnectedAt.current === null) disconnectedAt.current = Date.now();
      return;
    }
    const gap = disconnectedAt.current === null ? 0 : Date.now() - disconnectedAt.current;
    disconnectedAt.current = null;
    // Первое подключение после открытия карточки догонять нечего: её только что
    // прочитали целиком.
    if (gap === 0) return;

    if (gap > FULL_RELOAD_AFTER_MS) {
      void loadTicket(ticketId, { silent: true });
      return;
    }
    void (async () => {
      const since = messagesMaxId(messagesRef.current);
      const fresh = await fetchMessagesSince(base, ticketId, since);
      if (fresh) for (const item of fresh) mergeMessage(item);
    })();
  }, [status.epoch, status.state, ticketId, base, loadTicket, mergeMessage]);

  // Резервный опрос, пока сокет закрыт. Пока он открыт — опроса нет вовсе.
  useEffect(() => {
    if (ticketId === null || status.state === "online") return;
    const timer = setInterval(() => {
      void (async () => {
        const fresh = await fetchMessagesSince(base, ticketId, messagesMaxId(messagesRef.current));
        if (fresh) for (const item of fresh) mergeMessage(item);
      })();
    }, 30_000);
    return () => clearInterval(timer);
  }, [status.state, ticketId, base, mergeMessage]);

  useSupportEvents((event) => {
    if (ticketId === null) return;
    // Администратор получает события по ВСЕМ обращениям — очередь должна
    // видеть чужие. Отбор по открытому здесь и есть та фильтрация на клиенте,
    // о которой говорит контракт.
    if (event.ticket_id !== null && event.ticket_id !== ticketId) return;

    switch (event.event) {
      case "message.created":
      case "message.updated": {
        const message = event.data.message as SupportMessage | undefined;
        if (message) mergeMessage(message);
        break;
      }
      case "message.deleted": {
        const id = event.data.message_id as number | undefined;
        if (id === undefined) break;
        // Обычно помечается удалённым, а не выбрасывается: серая плашка на месте
        // сообщения сохраняет ход разговора для второй стороны. Исключение —
        // роль из `hideDeletedFrom`: её сообщение уходит из ленты бесследно,
        // ровно как его уже не отдаёт сервер при следующем открытии карточки.
        setMessages((prev) =>
          prev.flatMap((item) => {
            if (item.id !== id) return [item];
            if (hideDeletedFrom && item.author_role === hideDeletedFrom) return [];
            return [{ ...item, is_deleted: true, body: "", media: [] }];
          }),
        );
        break;
      }
      case "ticket.updated": {
        const nextStatus = event.data.status as TicketDetail["status"] | undefined;
        const assigned = event.data.assigned_to as number | null | undefined;
        setTicket((prev) =>
          prev
            ? {
                ...prev,
                status: nextStatus ?? prev.status,
                assigned_to: assigned === undefined ? prev.assigned_to : assigned,
              }
            : prev,
        );
        break;
      }
      case "ticket.read": {
        const last = event.data.last_read_id as number | undefined;
        const reader = event.data.reader as string | undefined;
        // Событие приходит и собеседнику, и другим вкладкам самого читателя.
        // Двигать галочки надо только на первое: своё прочтение к своим
        // сообщениям отношения не имеет.
        const fromPeer = reader === (peerRole === "admin" ? "assignee" : "user");
        if (fromPeer && typeof last === "number") {
          setPeerLastReadId((prev) => (prev === null || last > prev ? last : prev));
        }
        break;
      }
      case "typing": {
        const role = event.data.role as AuthorRole | undefined;
        if (role && role !== peerRole) break;
        setTyping(true);
        if (typingTimer.current) clearTimeout(typingTimer.current);
        typingTimer.current = setTimeout(() => setTyping(false), TYPING_TTL_MS);
        break;
      }
      default:
        break;
    }
  });

  useEffect(() => {
    return () => {
      if (typingTimer.current) clearTimeout(typingTimer.current);
    };
  }, []);

  const send = useCallback(
    async (body: string, imageUrls: string[]): Promise<boolean> => {
      if (ticketId === null) return false;
      const tempId = -Date.now();
      setPending((prev) => [
        ...prev,
        { tempId, body, imageUrls, createdAt: new Date().toISOString() },
      ]);
      const result = await sendMessage(base, ticketId, body, imageUrls);
      setPending((prev) => prev.filter((item) => item.tempId !== tempId));
      if (!result.ok) {
        setError(result.error);
        return false;
      }
      setError(null);
      mergeMessage(result.message);
      return true;
    },
    [base, ticketId, mergeMessage],
  );

  const edit = useCallback(
    async (messageId: number, body: string): Promise<boolean> => {
      const result = await apiEditMessage(messageId, body);
      if (!result.ok) {
        setError(result.error);
        return false;
      }
      setError(null);
      mergeMessage(result.message);
      return true;
    },
    [mergeMessage],
  );

  const remove = useCallback(async (messageId: number): Promise<void> => {
    const failure = await apiDeleteMessage(messageId);
    if (failure) {
      setError(failure);
      return;
    }
    setError(null);
    setMessages((prev) =>
      prev.map((item) =>
        item.id === messageId ? { ...item, is_deleted: true, body: "", media: [] } : item,
      ),
    );
  }, []);

  const notifyTyping = useCallback(() => {
    if (ticketId !== null) sendTyping(ticketId);
  }, [ticketId]);

  /** Отметка о прочтении дошла: черта «Новые сообщения» уезжает вместе с ней. */
  const acknowledgeRead = useCallback(() => {
    setUnreadFromId(null);
  }, []);

  return {
    ticket,
    setTicket,
    messages,
    pending,
    peerLastReadId,
    unreadFromId,
    typing,
    loading,
    error,
    setError,
    send,
    edit,
    remove,
    notifyTyping,
    acknowledgeRead,
    reload: () => (ticketId === null ? undefined : void loadTicket(ticketId, { silent: true })),
  };
}

export function messagesMaxId(messages: SupportMessage[]): number {
  let max = 0;
  for (const item of messages) if (item.id > max) max = item.id;
  return max;
}
