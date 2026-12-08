/**
 * Занятость мастера — типы, подписи и запись статуса.
 *
 * Мастер ставит СТАТУС (свободен, занят до даты, не принимаю заказы), а сервер
 * отдаёт ещё и СОСТОЯНИЕ, вычисленное из статуса, даты и давности
 * подтверждения (`app/utils/availability.py`). «Свободен» живёт две недели с
 * подтверждения, а прошедшая дата «занят до» сама свободным не делает — оба
 * случая приходят состоянием `unconfirmed`. Формулу здесь не повторяем: две
 * копии разошлись бы, и кабинет показывал бы «свободен» мастеру, которого
 * выдача уже опустила.
 *
 * Типы держатся в синхроне с `AvailabilityResponse` из
 * api-server/app/models/specialists.py.
 */

import { apiFetch, errorFrom } from "./auth-client";

export type AvailabilityStatus = "available" | "busy" | "not_accepting";

export type AvailabilityState =
  | "available"
  | "busy_soon"
  | "unconfirmed"
  | "busy"
  | "not_accepting";

export type Availability = {
  state: AvailabilityState;
  status: AvailabilityStatus;
  /** «ГГГГ-ММ-ДД», только у статуса `busy`. */
  busy_until: string | null;
  confirmed_at: string | null;
  /** До какого дня включительно действует подтверждение «свободен». */
  confirm_by: string | null;
};

/** `BUSY_UNTIL_MAX_DAYS` на сервере: дальше года — опечатка в годе, а не план. */
export const BUSY_UNTIL_MAX_DAYS = 365;

const AVAILABILITY_URL = "/api/specialists/me/availability";

export async function saveAvailability(
  status: AvailabilityStatus,
  busyUntil: string | null,
): Promise<{ ok: true; availability: Availability } | { ok: false; error: string }> {
  const response = await apiFetch(AVAILABILITY_URL, {
    method: "PUT",
    body: { status, busy_until: status === "busy" ? busyUntil : null },
  });
  if (!response || !response.ok) {
    return { ok: false, error: await errorFrom(response, "Не удалось сохранить статус") };
  }
  const availability = (await response.json().catch(() => null)) as Availability | null;
  if (!availability) return { ok: false, error: "Не удалось сохранить статус" };
  return { ok: true, availability };
}

// ─── Даты ──────────────────────────────────────────────────────

/**
 * «ГГГГ-ММ-ДД» по местному календарю человека.
 *
 * Не `toISOString()`: она считает в UTC, и вечером в Москве «сегодня»
 * оказалось бы вчерашним числом.
 */
export function isoDay(date: Date): string {
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

export function isoInDays(days: number): string {
  const date = new Date();
  date.setDate(date.getDate() + days);
  return isoDay(date);
}

/** Полдень местного дня: разбор «ГГГГ-ММ-ДД» через `new Date()` дал бы полночь UTC. */
function localNoon(iso: string): Date | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  if (!match) return null;
  return new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]), 12);
}

const DAY_MONTH = new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "long" });
const DAY_MONTH_SHORT = new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "short" });

/** «12 октября». */
export function humanDay(iso: string | null): string {
  const date = iso ? localNoon(iso) : null;
  return date ? DAY_MONTH.format(date) : "";
}

/** «12 окт.» — для метки, где место считают по буквам. */
export function shortDay(iso: string | null): string {
  const date = iso ? localNoon(iso) : null;
  return date ? DAY_MONTH_SHORT.format(date).replace(/\.$/, "") : "";
}

/** «сегодня», «вчера», «5 дней назад» — когда статус подтвердили. */
export function confirmedAgo(confirmedAt: string | null): string {
  if (!confirmedAt) return "";
  const then = new Date(confirmedAt);
  if (Number.isNaN(then.getTime())) return "";
  const today = localNoon(isoDay(new Date()))!;
  const day = localNoon(isoDay(then))!;
  const days = Math.round((today.getTime() - day.getTime()) / 86_400_000);
  if (days <= 0) return "сегодня";
  if (days === 1) return "вчера";
  const mod10 = days % 10;
  const mod100 = days % 100;
  const word =
    mod10 === 1 && mod100 !== 11
      ? "день"
      : mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)
        ? "дня"
        : "дней";
  return `${days} ${word} назад`;
}

// ─── Метка ─────────────────────────────────────────────────────

export type AvailabilityTone = "green" | "amber" | "gray";

/** Что написано на метке статуса в каркасе кабинета. */
export function availabilityBadge(availability: Availability): {
  text: string;
  tone: AvailabilityTone;
} {
  switch (availability.state) {
    case "available":
      return { text: "Свободен", tone: "green" };
    case "busy_soon":
    case "busy":
      return { text: `Занят до ${shortDay(availability.busy_until)}`, tone: "amber" };
    case "not_accepting":
      return { text: "Не принимаю заказы", tone: "gray" };
    default:
      return { text: "Подтвердите статус", tone: "amber" };
  }
}

/** Почему состояние «не подтверждено»: для плашки и секции профиля. */
export function unconfirmedReason(availability: Availability): string {
  if (availability.status === "busy") {
    return `Дата «занят до ${humanDay(availability.busy_until)}» прошла.`;
  }
  if (!availability.confirmed_at) {
    return "Вы ещё не указали, берёте ли заказы.";
  }
  return "Подтверждение «свободен» истекло.";
}
