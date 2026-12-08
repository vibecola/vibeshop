"use client";

/**
 * Один сокет техподдержки на вкладку.
 *
 * Модуль-синглтон, а не React-контекст, и это осознанно. Подписчиков двое и
 * живут они в разных концах дерева: бейдж непрочитанного сидит в каркасе
 * кабинета (`CabinetChrome`), а лента сообщений — на странице внутри него.
 * Контекст пришлось бы поднимать в каркас и тащить вниз через серверные
 * компоненты между ними; синглтон отвечает на тот же вопрос, не завися от
 * места в дереве. Модуль в браузере ровно один на вкладку — это и есть
 * «один сокет на вкладку» из контракта.
 *
 * Соединение считается по подписчикам: первый поднимает, последний гасит. На
 * страницах кабинета подписчик есть всегда (бейдж), поэтому сокет живёт всё
 * время, пока человек в кабинете, — как раз этого бейджу и надо.
 *
 * Главное правило контракта: **сокет — канал уведомлений, REST — источник
 * истины**. Отсюда сюда не отправляется ничего, кроме `typing` и `ping`:
 * сообщения и отметки о прочтении уходят обычным HTTP, у которого есть
 * валидация, коды ошибок и ответ. Второй способ сделать то же самое рано или
 * поздно разошёлся бы с первым.
 *
 * Контракт целиком — `services/api-server/docs/support-realtime.md`.
 */

import { subscribeSession, tryRefreshToken } from "./auth-client";

export type SupportEventName =
  | "message.created"
  | "message.updated"
  | "message.deleted"
  | "ticket.created"
  | "ticket.updated"
  | "ticket.read"
  | "unread.changed"
  | "typing"
  | "pong"
  | "procurement.request.new"
  | "procurement.request.changed"
  /** «Печатает…» в обсуждении заявки: `data` — `request_id`, `company_id`, `role` печатающего. */
  | "procurement.typing";

export type SupportEvent = {
  event: SupportEventName;
  /** У `unread.changed` тикета нет: событие про счётчик целиком. */
  ticket_id: number | null;
  data: Record<string, unknown>;
};

/**
 * `blocked` — состояние, из которого сокет сам не выйдет: чужой origin (4403)
 * или слишком много вкладок (4429). Отличать его от обычного обрыва обязательно:
 * при обрыве включается резервный опрос и клиент продолжает работать, а при
 * `blocked` долбиться в сокет бессмысленно, и человеку надо сказать, что чат
 * открыт в другой вкладке.
 */
export type SupportSocketState = "connecting" | "online" | "offline" | "blocked";

export type SupportSocketStatus = {
  state: SupportSocketState;
  /**
   * Номер соединения. Растёт на каждом успешном открытии — по нему подписчики
   * понимают, что надо догнать пропущенное. Просто `state === "online"` для
   * этого не годится: после двух обрывов подряд состояние то же самое, а
   * догонять надо дважды.
   */
  epoch: number;
  /** Причина, которую видно человеку. Пусто, пока всё в порядке. */
  reason: string;
};

type EventHandler = (event: SupportEvent) => void;
type StatusHandler = (status: SupportSocketStatus) => void;

const eventHandlers = new Set<EventHandler>();
const statusHandlers = new Set<StatusHandler>();

let socket: WebSocket | null = null;
let retryTimer: ReturnType<typeof setTimeout> | null = null;
let attempt = 0;
let epoch = 0;
let status: SupportSocketStatus = { state: "offline", epoch: 0, reason: "" };

/**
 * 4401 после часа работы — это норма, а не разлогин: access-токен живёт 60
 * минут, ротация старый ключ не удаляет, и сокет спокойно доживает до конца
 * TTL. Значит на 4401 надо не переподключаться, а сначала обновить куку.
 *
 * Раньше здесь стояло «подождём секунду, соседний HTTP-запрос обновит её за
 * нас». Соседнего запроса не было. Резервный опрос бейджа поддержки выключен,
 * пока сокет онлайн, и свои тридцать секунд он начинал отсчитывать ровно в этот
 * момент; переподключение уходило через полсекунды с той же мёртвой кукой,
 * ловило второй 4401 внутри окна ниже и вставало в `blocked` навсегда. Из
 * `blocked` выхода нет: `connect` выходит на нём сразу. Через час в открытом
 * кабинете сокет умирал молча и до перезагрузки страницы.
 *
 * Окно осталось, но сторожит другое — не «мертва ли кука», а «не крутимся ли
 * мы». Если обновление сказало «готово», а сервер всё равно отвечает 4401,
 * повторять немедленно нельзя: это бесконечный цикл на полсекунды. Второй отказ
 * подряд поэтому уходит в обычный backoff.
 */
let lastAuthFailure = 0;
const AUTH_RETRY_WINDOW_MS = 60_000;

/**
 * Сокет стоит из-за мёртвой сессии, а не из-за чужого origin или лимита вкладок.
 *
 * Отличать обязательно: вход в соседней вкладке оживляет первое и не отменяет
 * второго, и снимать по общему сигналу `blocked`, поставленный кодом 4403,
 * значило бы возвращаться туда, откуда сервер уже выгнал.
 */
let blockedByAuth = false;

/** Backoff 1→30 секунд с джиттером: без джиттера все вкладки вернутся разом. */
const RETRY_MIN_MS = 1_000;
const RETRY_MAX_MS = 30_000;

/** Чаще одного раза в 2 секунды сервер «печатает…» всё равно не пропустит. */
const TYPING_INTERVAL_MS = 2_000;
let lastTypingAt = 0;

function setStatus(state: SupportSocketState, reason = ""): void {
  status = { state, epoch, reason };
  for (const handler of statusHandlers) handler(status);
}

function retryDelay(): number {
  const base = Math.min(RETRY_MAX_MS, RETRY_MIN_MS * 2 ** attempt);
  return base / 2 + Math.random() * (base / 2);
}

function scheduleRetry(reason: string): void {
  if (retryTimer !== null) return;
  if (eventHandlers.size === 0 && statusHandlers.size === 0) return;
  setStatus("offline", reason);
  const delay = retryDelay();
  attempt += 1;
  retryTimer = setTimeout(() => {
    retryTimer = null;
    connect();
  }, delay);
}

function connect(): void {
  if (typeof window === "undefined") return;
  watchSession();
  if (socket && (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)) {
    return;
  }
  if (status.state === "blocked") return;

  setStatus("connecting", status.reason);

  // Адрес берётся из адресной строки, а не из переменной окружения: кука
  // сессии host-only, и абсолютный адрес чужого хоста уехал бы без неё. Схема
  // выводится из страницы — на локальном http сокет обязан быть ws, иначе
  // браузер откажет ещё до рукопожатия.
  const scheme = window.location.protocol === "https:" ? "wss" : "ws";
  let ws: WebSocket;
  try {
    ws = new WebSocket(`${scheme}://${window.location.host}/api/support/ws`);
  } catch {
    scheduleRetry("");
    return;
  }
  socket = ws;

  ws.onopen = () => {
    attempt = 0;
    epoch += 1;
    setStatus("online");
  };

  ws.onmessage = (raw) => {
    let parsed: SupportEvent | null = null;
    try {
      parsed = JSON.parse(String(raw.data)) as SupportEvent;
    } catch {
      return;
    }
    if (!parsed || typeof parsed.event !== "string") return;
    // Копия набора: обработчик вправе отписаться прямо в ответ на событие.
    for (const handler of [...eventHandlers]) handler(parsed);
  };

  ws.onerror = () => {
    // Тело события браузер не раскрывает; всё, что можно сделать, — дождаться
    // onclose, который придёт следом и принесёт код.
  };

  ws.onclose = (event) => {
    if (socket === ws) socket = null;

    if (event.code === 4403) {
      blockedByAuth = false;
      setStatus("blocked", "Соединение отклонено сервером.");
      return;
    }
    if (event.code === 4429) {
      blockedByAuth = false;
      setStatus("blocked", "Чат открыт в другой вкладке.");
      return;
    }
    if (event.code === 4401) {
      const repeated = Date.now() - lastAuthFailure < AUTH_RETRY_WINDOW_MS;
      lastAuthFailure = Date.now();
      void recoverAuth(repeated);
      return;
    }
    scheduleRetry("");
  };
}

/**
 * Обновить куку и вернуться в сокет.
 *
 * Обновление зовём сами, а не ждём, что его сделает кто-то рядом: сокет —
 * единственный на экране кабинета, кто вообще узнаёт об истёкшем токене, потому
 * что резервный опрос бейджа при живом сокете выключен. `tryRefreshToken` берёт
 * тот же лок, что и HTTP-запросы, так что «сами» здесь не значит «вторым
 * запросом»: если кто-то уже обновляет, мы дождёмся его ответа.
 *
 * Пока обновляем, состояние — `offline`, а не `blocked`. Разница видна:
 * `offline` включает у подписчиков резервный опрос, а `blocked` говорит
 * человеку, что чинить нечего.
 */
async function recoverAuth(repeated: boolean): Promise<void> {
  setStatus("offline", "");
  const result = await tryRefreshToken();
  if (!hasSubscribers()) return;

  if (result === "expired") {
    // Сессии действительно нет, и сервер уже снял обе куки. Ту же беду в эту
    // секунду показывает плашка каркаса кабинета: текст здесь про то же самое и
    // теми же словами, потому что это одно событие, а не два.
    blockedByAuth = true;
    setStatus("blocked", "Сессия закончилась. Войдите снова.");
    return;
  }

  // `unavailable` — api-server лежит, сессия может быть жива, ждём его с
  // backoff. `repeated` — обновление прошло, а сервер всё равно закрыл сокет:
  // чинить это переподключением нельзя, можно только не крутиться.
  if (result === "unavailable" || repeated) {
    scheduleRetry("");
    return;
  }

  attempt = 0;
  connect();
}

function hasSubscribers(): boolean {
  return eventHandlers.size > 0 || statusHandlers.size > 0;
}

/**
 * Блокировка по авторизации снимается, когда кука снова стала живой.
 *
 * Вход в соседней вкладке, обновление по расписанию, удачный повтор чужого
 * запроса — все они кончаются одним и тем же сигналом, и после него сокету
 * больше нечего ждать. Без этого `blocked` не снимался ничем, кроме перезагрузки
 * страницы: `connect` выходит на нём сразу.
 *
 * Подписка ленивая, из первого `connect`. На модульном уровне она добавила бы
 * обработчик и при серверном рендере, где он не сработает никогда.
 */
let sessionWatch: (() => void) | null = null;

function watchSession(): void {
  if (sessionWatch) return;
  sessionWatch = subscribeSession((state) => {
    if (state !== "alive" || !blockedByAuth) return;
    if (!hasSubscribers()) return;
    blockedByAuth = false;
    attempt = 0;
    setStatus("offline", "");
    connect();
  });
}

function disconnectIfIdle(): void {
  if (hasSubscribers()) return;
  if (retryTimer !== null) {
    clearTimeout(retryTimer);
    retryTimer = null;
  }
  if (socket) {
    // 1000 — штатное закрытие: сервер снимет соединение с учёта, и лимит в пять
    // вкладок не будет держать место за ушедшей.
    socket.onclose = null;
    socket.close(1000, "leaving");
    socket = null;
  }
  attempt = 0;
  blockedByAuth = false;
  status = { state: "offline", epoch, reason: "" };
}

export function subscribeSupportEvents(handler: EventHandler): () => void {
  eventHandlers.add(handler);
  connect();
  return () => {
    eventHandlers.delete(handler);
    disconnectIfIdle();
  };
}

export function subscribeSupportStatus(handler: StatusHandler): () => void {
  statusHandlers.add(handler);
  handler(status);
  connect();
  return () => {
    statusHandlers.delete(handler);
    disconnectIfIdle();
  };
}

export function supportSocketStatus(): SupportSocketStatus {
  return status;
}

/** «Печатает…» — единственное, что клиент отправляет в сокет. */
export function sendTyping(ticketId: number): void {
  if (!socket || socket.readyState !== WebSocket.OPEN) return;
  const now = Date.now();
  if (now - lastTypingAt < TYPING_INTERVAL_MS) return;
  lastTypingAt = now;
  try {
    socket.send(JSON.stringify({ type: "typing", ticket_id: ticketId }));
  } catch {
    /* закрылся между проверкой и отправкой — следующий кадр это заметит */
  }
}

let lastProcurementTypingAt = 0;

/**
 * «Печатает…» в обсуждении заявки комплектации (ветка «заявка × компания»). Тот же порядок,
 * что у `sendTyping`: не чаще раза в `TYPING_INTERVAL_MS`, право проверяет сервер, и до
 * собеседника кадр доходит только из открытой заявки.
 */
export function sendProcurementTyping(requestId: number, companyId: number): void {
  if (!socket || socket.readyState !== WebSocket.OPEN) return;
  const now = Date.now();
  if (now - lastProcurementTypingAt < TYPING_INTERVAL_MS) return;
  lastProcurementTypingAt = now;
  try {
    socket.send(JSON.stringify({ type: "procurement_typing", request_id: requestId, company_id: companyId }));
  } catch {
    /* закрылся между проверкой и отправкой — следующий кадр это заметит */
  }
}
