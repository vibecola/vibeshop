"use client";

import { apiFetch } from "./auth-client";
import type { TourAudience } from "./tours";
import { WHATS_NEW_PATH } from "./changelog";

/**
 * Что аккаунт уже видел из подсказок: сервер и его кэш в браузере.
 *
 * Правда одна и живёт у api-server (`/api/users/me/tours`, миграция 203):
 * подсказку показывают аккаунту, а не браузеру. Но спрашивать сервер на
 * каждом экране нельзя: каркас кабинета монтируется на каждый переход, а
 * новых подсказок не бывает неделями. Поэтому здесь два слоя поверх него:
 *
 * - **память модуля** на время жизни документа: ответ сервера читается один
 *   раз, дальше переходы внутри кабинета его не переспрашивают;
 * - **localStorage** по аккаунту: то, что для этого аккаунта уже решено
 *   (видел, или подсказка ему не адресована). Пока все подсказки реестра
 *   решены, к серверу не ходят вовсе. Новая подсказка в реестре: один поход,
 *   и она либо показывается, либо оседает в решённых.
 *
 * Отметка о показе ставится в момент показа (`markTourShown`), а не по его
 * окончании, и уходит на сервер сразу и остаётся в localStorage
 * независимо от ответа: не дошедшая до сервера отметка стоит одного лишнего
 * показа на другом устройстве, а не десяти на этом.
 */

export type TourOutcome = "completed" | "skipped";

type SeenMark = { tour_id: string; outcome: TourOutcome; step: number; seen_at: string };
type ServerAnswer = { seen: SeenMark[]; account_created_at: string | null };

const SETTLED_KEY = (userId: number) => `buildshop:tours:settled:${userId}`;

/** Ответ сервера на время жизни документа, по аккаунту. */
const remembered = new Map<number, ServerAnswer>();

function readSettled(userId: number): Set<string> {
  try {
    const raw = localStorage.getItem(SETTLED_KEY(userId));
    const list: unknown = raw ? JSON.parse(raw) : [];
    return new Set(Array.isArray(list) ? list.filter((id) => typeof id === "string") : []);
  } catch {
    return new Set();
  }
}

function writeSettled(userId: number, ids: ReadonlySet<string>): void {
  try {
    localStorage.setItem(SETTLED_KEY(userId), JSON.stringify([...ids]));
  } catch {
    // Приватный режим или переполненное хранилище: без кэша просто спросим
    // сервер в следующий раз.
  }
}

/** Что для этого аккаунта уже решено на этом устройстве. */
export function settledTours(userId: number): Set<string> {
  return readSettled(userId);
}

/** Записать решение: видел или не адресована. */
export function settleTour(userId: number, tourId: string): void {
  const ids = readSettled(userId);
  ids.add(tourId);
  writeSettled(userId, ids);
}

/**
 * Что видел аккаунт по данным сервера, плюс дата его создания.
 *
 * `null`: сервер не ответил (нет связи, 5xx, api-server старее ручки). Тогда
 * показывать нельзя: подсказка, показанная второй раз из-за обрыва связи,
 * хуже подсказки, показанной на день позже.
 */
export async function fetchSeenTours(
  userId: number,
): Promise<{ seen: Set<string>; accountCreatedAt: Date | null } | null> {
  let answer = remembered.get(userId) ?? null;
  if (!answer) {
    const res = await apiFetch("/api/users/me/tours");
    if (!res || !res.ok) return null;
    try {
      answer = (await res.json()) as ServerAnswer;
    } catch {
      return null;
    }
    if (!answer || !Array.isArray(answer.seen)) return null;
    remembered.set(userId, answer);
  }
  const seen = new Set(answer.seen.map((mark) => mark.tour_id));
  // Виденное на другом устройстве оседает в решённых здесь: следующий экран
  // к серверу уже не пойдёт.
  if (seen.size > 0) {
    const settled = readSettled(userId);
    for (const id of seen) settled.add(id);
    writeSettled(userId, settled);
  }
  const created = answer.account_created_at ? new Date(answer.account_created_at) : null;
  return {
    seen,
    accountCreatedAt: created && Number.isFinite(created.getTime()) ? created : null,
  };
}

/**
 * Отметить, что подсказка началась, ещё до того, как человек что-то нажал.
 *
 * Без этого подсказка, закрытая не кнопкой, а перезагрузкой страницы, не
 * оставляла следа и выходила снова на каждой загрузке. Перезагружает выкат
 * новой версии, перезапуск dev-сервера, переход по ссылке, переключение
 * аккаунта. Пишется как `skipped` на первом шаге; конец показа перепишет
 * отметку настоящим исходом (сервер хранит последний).
 */
export function markTourShown(userId: number, tourId: string): void {
  markTourSeen(userId, tourId, "skipped", 0);
}

/** Отметить показ: локально сразу, на сервере в фоне. */
export function markTourSeen(
  userId: number,
  tourId: string,
  outcome: TourOutcome,
  step: number,
): void {
  settleTour(userId, tourId);
  const cached = remembered.get(userId);
  if (cached) {
    cached.seen = [
      ...cached.seen.filter((mark) => mark.tour_id !== tourId),
      { tour_id: tourId, outcome, step, seen_at: new Date().toISOString() },
    ];
  }
  // По очереди на подсказку: отметка показа и исход уходят друг за другом, и
  // запоздавшая первая не перепишет на сервере вторую.
  const key = `${userId}:${tourId}`;
  const previous = sending.get(key) ?? Promise.resolve();
  const next = previous
    .then(() => apiFetch(`/api/users/me/tours/${tourId}`, { method: "PUT", body: { outcome, step } }))
    // Сбой отправки не всплывает: отметка уже лежит локально.
    .then(
      () => undefined,
      () => undefined,
    );
  sending.set(key, next);
  void next.finally(() => {
    if (sending.get(key) === next) sending.delete(key);
  });
}

/** Последняя отправка отметки по паре аккаунт × подсказка. */
const sending = new Map<string, Promise<void>>();

/**
 * Страница «Что нового» прочитана до этой даты. Хранится по устройству, а не
 * по аккаунту, и это допустимо: точка у ссылки в панели аккаунта, а не
 * подсказка, и лишняя точка стоит одного взгляда.
 */
const READ_KEY = "buildshop:whats-new:read";

export function whatsNewReadUntil(): string | null {
  try {
    return localStorage.getItem(READ_KEY);
  } catch {
    return null;
  }
}

export function markWhatsNewRead(date: string): void {
  try {
    const current = localStorage.getItem(READ_KEY);
    if (!current || current < date) localStorage.setItem(READ_KEY, date);
  } catch {
    // Без хранилища точка просто останется.
  }
}

/** Адрес повторного показа: страница подсказки с `?tour=`. */
export function replayHref(startPath: string, tourId: string): string {
  return `${startPath}?tour=${encodeURIComponent(tourId)}`;
}

export function whatsNewHref(audience: TourAudience): string {
  return WHATS_NEW_PATH[audience];
}
