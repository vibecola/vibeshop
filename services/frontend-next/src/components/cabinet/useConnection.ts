"use client";

import { useSyncExternalStore } from "react";

import {
  isOfflinePage,
  PROBE_INTERVAL_MS,
  PROBE_TIMEOUT_MS,
  REACHABILITY_PROBE_URL,
  timeoutSignal,
} from "@/lib/offline-pages";

/**
 * Отвечает ли наш сервер, на весь кабинет (NEC-457).
 *
 * Офлайн объявляет страница, которая умеет жить без связи (сейчас это заказы):
 * режим включает её запрос, не уложившийся в таймаут. Снимает его ответ
 * сервера — от той же страницы или от дозора ниже. Читают состояние каркас и
 * ссылки меню. Про заказы стор не знает: какие страницы работают без сети,
 * решает `lib/offline-pages.ts`.
 *
 * Модульная переменная, а не контекст: состояние обязано пережить клиентский
 * переход, а каркас кабинета монтируется на каждой странице заново.
 */

type ConnectionState = {
  /** Сервер не ответил, на экране копия. */
  unreachable: boolean;
  /** Нажат раздел, которому нужна сеть: вместо него экран «нужна сеть». */
  blockedHref: string | null;
};

const SERVER_STATE: ConnectionState = { unreachable: false, blockedHref: null };

let state: ConnectionState = SERVER_STATE;
const listeners = new Set<() => void>();

function update(next: Partial<ConnectionState>): void {
  const merged = { ...state, ...next };
  if (merged.unreachable === state.unreachable && merged.blockedHref === state.blockedHref) return;
  state = merged;
  for (const listener of listeners) listener();
}

/* ──────────────────────────────────────────────────────────────────────────
 * Дозор связи
 *
 * Пока сервер молчит, кабинет спрашивает его сам — раз в несколько секунд, до
 * первого ответа. Без дозора единственным, кто мог заметить возвращение связи,
 * оставался фоновый опрос списка заказов: он редеет до 30 секунд именно
 * потому, что без сети каждый его запрос висит до таймаута, а страница под
 * экраном «нужна сеть» вообще не на виду. Человек, которому сеть вернули,
 * стоял перед запертым разделом ещё полминуты и не знал, чего ждёт.
 *
 * Спрашивается `/api/health` (`REACHABILITY_PROBE_URL`), а не сотня заказов:
 * проверке связи хватает факта ответа. И спрашивается именно api-server, а не
 * документ фронта: разделы кабинета живут его ответами, и живой nginx поверх
 * лежащего бэкенда открыл бы их ровно к тому, чтобы каждый встретил человека
 * своей ошибкой.
 *
 * Право объявлять офлайн у дозора при этом нет: его как объявлял, так и
 * объявляет опрос списка (см. notes/screen-orders.md), потому что одна
 * зависшая проба ещё не «сервер недоступен».
 * ────────────────────────────────────────────────────────────────────────── */

let watchTimer = 0;
let probing = false;

function probe(): void {
  if (probing || typeof window === "undefined") return;
  // Смотреть некому — не греем батарею. Возврат на вкладку спросит сразу.
  if (document.hidden) return;
  // Интерфейс лёг: ответа заведомо не будет, а разбудит событие `online`.
  if (navigator.onLine === false) return;
  probing = true;
  const timeout = timeoutSignal(PROBE_TIMEOUT_MS);
  // Голый `fetch` к `/api/`, а не `apiFetch` из `auth-client`, — единственное
  // такое место, и вот почему. Проба не предъявляет сессию и 401 получить не
  // может: ручка открытая. `apiFetch` же на каждый неудачный заход пытался бы
  // обновить токен, то есть проверка связи дёргала бы лок обновления по всем
  // вкладкам раз в несколько секунд ровно тогда, когда сервер и так молчит.
  //
  // `no-store` обязателен: ответ из кэша означал бы «связь есть» ровно тогда,
  // когда её нет. Метка времени — от тех, кто игнорирует заголовок.
  fetch(`${REACHABILITY_PROBE_URL}?t=${Date.now()}`, {
    cache: "no-store",
    // Кука сессии пробе не нужна, а лишний заход с ней — лишняя причина для
    // сервера что-то про неё решать.
    credentials: "omit",
    signal: timeout.signal,
  })
    .then((response) => {
      // 5xx — это nginx поверх лежащего приложения, а не связь.
      if (response.ok) reportReachable();
    })
    .catch(() => {
      /* не ответил — следующий такт спросит снова */
    })
    .finally(() => {
      timeout.clear();
      probing = false;
    });
}

function onVisible(): void {
  if (!document.hidden) probe();
}

function startWatch(): void {
  if (watchTimer || typeof window === "undefined") return;
  watchTimer = window.setInterval(probe, PROBE_INTERVAL_MS);
  window.addEventListener("online", probe);
  document.addEventListener("visibilitychange", onVisible);
  probe();
}

function stopWatch(): void {
  if (!watchTimer) return;
  window.clearInterval(watchTimer);
  watchTimer = 0;
  window.removeEventListener("online", probe);
  document.removeEventListener("visibilitychange", onVisible);
}

export function reportUnreachable(): void {
  update({ unreachable: true });
  startWatch();
}

/**
 * Сервер ответил. Экран «нужна сеть» при этом остаётся на месте: снимает его
 * каркас (`CabinetChrome`), и снимает не молча — он сообщает, что связь
 * вернулась, и открывает наконец тот раздел, в который нажимали. Сбрось
 * `blockedHref` здесь — и человека без единого слова выбросило бы обратно в
 * заказы, с которых он уходил.
 */
export function reportReachable(): void {
  stopWatch();
  update({ unreachable: false });
}

/**
 * Страница, следившая за связью, ушла: сообщать о ней больше некому.
 *
 * Отдельно от `reportReachable`, потому что это не «сервер ответил», а «мы
 * перестали спрашивать»: сказать «связь восстановлена» тут не о чем, а вот
 * `blockedHref` обязан уйти вместе со страницей — иначе следующий экран
 * кабинета открылся бы под чужим «нужна сеть», снять который стало бы некому.
 */
export function resetConnection(): void {
  stopWatch();
  update({ unreachable: false, blockedHref: null });
}

export function isUnreachable(): boolean {
  return state.unreachable;
}

export function blockSection(href: string): void {
  update({ blockedHref: href });
}

export function releaseSection(): void {
  update({ blockedHref: null });
}

/*
 * «Связь восстановлена» для страницы, в которую уходим сами.
 *
 * Тосты живут в провайдере страницы (`CabinetProviders`), а не над ними: тост,
 * показанный перед `router.push`, уходил вместе со старой страницей, и человек
 * его не видел. Поэтому, открывая запертый раздел, каркас оставляет сообщение
 * здесь, а показывает его каркас новой страницы.
 *
 * Не в `ConnectionState`: это разовое поручение, а не состояние, и
 * перерисовывать по нему подписчиков незачем. `resetConnection` его не трогает:
 * уходящая страница сбрасывает связь раньше, чем новая успевает смонтироваться.
 */
let restoredNoticePending = false;

export function passRestoredNotice(): void {
  restoredNoticePending = true;
}

export function takeRestoredNotice(): boolean {
  const pending = restoredNoticePending;
  restoredNoticePending = false;
  return pending;
}

/**
 * Можно ли уйти по адресу. Одно правило на все пути в раздел: ссылку меню и
 * жест по нижней панели, который зовёт роутер сам и мимо ссылки. Раздельно
 * жест обходил бы экран «нужна сеть».
 *
 * Страница, живущая без сети, всегда пускает и снимает этот экран. Любая
 * другая без связи не пускает, а показывает его.
 */
export function allowNavigation(href: string): boolean {
  if (isOfflinePage(href)) {
    releaseSection();
    return true;
  }
  if (!state.unreachable) return true;
  blockSection(href);
  return false;
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useConnection(): ConnectionState {
  return useSyncExternalStore(subscribe, () => state, () => SERVER_STATE);
}
