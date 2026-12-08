/**
 * Несколько аккаунтов в одном браузере (NEC-584): что знает переключатель.
 *
 * Сами входы здесь не хранятся, и это главное. Отложенный вход — это
 * refresh-токен на тридцать дней, а всё, что лежит в localStorage, читает любой
 * скрипт на странице. Поэтому токены держит api-server в HttpOnly-куке
 * `account_slots` на `path=/api/auth`, а браузерный код знает о них ровно то,
 * что отдаёт `GET /api/auth/accounts`: кто это и можно ли в него переключиться.
 * Устройство куки — `services/api-server/app/services/account_slots.py`.
 *
 * Активный вход при этом один, как и был: переключение подменяет пару
 * access + refresh целиком, и гейты, лок обновления и сокет поддержки о нём не
 * знают. Соседние вкладки узнают о подмене тем же сигналом, что о входе в
 * другой аккаунт (`redirectAfterAuth` → «Вы вошли в другой аккаунт»).
 *
 * Ни одна ручка переключателя не отвечает 401 (CrowdSec банит IP за POST с
 * 401, см. `fetchCurrentUser`), поэтому здесь сырые `fetch`, а не `apiFetch`:
 * обновлять токен на их ответ нечему, а сам `apiFetch` на 401 пошёл бы
 * обновлять чужую для этого вопроса сессию.
 */

import { redirectAfterAuth } from "./auth-client";

export type SavedAccount = {
  user_id: number;
  /** С миграции 105 логин необязателен. */
  username: string | null;
  /** Чем войти заново, когда `expired`: логин, а без него почта. */
  login: string | null;
  user_type: string;
  /** Название компании, имя специалиста или логин. */
  name: string;
  avatar: string | null;
  /** Вход, под которым открыта эта вкладка. */
  current: boolean;
  /** Вход истёк или отозван: переключиться нельзя, только войти паролем. */
  expired: boolean;
};

/**
 * Сколько аккаунтов помнит устройство: текущий плюс пять отложенных.
 *
 * Число повторяет `MAX_SLOTS` из `api-server/app/services/account_slots.py`
 * плюс один. Там лимит держит сервер: лишний вход выталкивает самый давний.
 * Здесь по нему прячется «Добавить аккаунт», чтобы вытеснение не случалось
 * молча, по одному нажатию.
 */
export const MAX_ACCOUNTS = 6;

/** Кто это, одним словом: подпись под именем в списке. */
export function roleLabel(userType: string): string {
  if (userType === "company") return "Компания";
  if (userType === "specialist") return "Специалист";
  if (userType === "admin") return "Администратор";
  return "Аккаунт";
}

/** Форма значка-заглушки: у компании логотип квадратный, у человека круглый. */
export function avatarShape(userType: string): "square" | "circle" {
  return userType === "company" ? "square" : "circle";
}

/**
 * Пустой список — гость. Отказ делится на два, потому что человеку говорят
 * разное: `offline` — до сервера не дошли, и «проверьте соединение» тут
 * правда; `unavailable` — сервер ответил, но не списком (5xx, 404 от
 * api-server, выкаченного раньше этой ручки). Там связь в порядке, и совет
 * проверять её отправил бы человека чинить то, что не сломано.
 */
export type AccountsAnswer = SavedAccount[] | "offline" | "unavailable";

export async function fetchAccounts(): Promise<AccountsAnswer> {
  let res: Response;
  try {
    res = await fetch("/api/auth/accounts", { credentials: "same-origin" });
  } catch {
    return "offline";
  }
  if (!res.ok) return "unavailable";
  const body = (await res.json().catch(() => null)) as { accounts?: SavedAccount[] } | null;
  return Array.isArray(body?.accounts) ? body.accounts : "unavailable";
}

export type SwitchResult =
  | { ok: true }
  /** Вход истёк: дальше только пароль, логин подставит страница входа. */
  | { ok: false; reason: "expired" | "gone" | "unavailable"; message: string };

/**
 * Переключиться и уйти в кабинет того аккаунта.
 *
 * Уход — полной загрузкой (`redirectAfterAuth`), а не роутером: кэш роутера и
 * всё состояние вкладки собраны под прежним аккаунтом. Оттуда же уезжает
 * сигнал соседним вкладкам и стирается офлайн-копия заказов.
 */
export async function switchAccount(userId: number): Promise<SwitchResult> {
  let res: Response;
  try {
    res = await fetch("/api/auth/accounts/switch", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ user_id: userId }),
    });
  } catch {
    return { ok: false, reason: "unavailable", message: "Нет связи с сервером. Попробуйте ещё раз." };
  }
  if (res.ok) {
    await redirectAfterAuth();
    return { ok: true };
  }
  const body = (await res.json().catch(() => null)) as { detail?: unknown } | null;
  const detail = typeof body?.detail === "string" ? body.detail : "";
  if (res.status === 409) {
    return { ok: false, reason: "expired", message: detail || "Вход истёк. Введите пароль ещё раз." };
  }
  if (res.status === 404) {
    return { ok: false, reason: "gone", message: detail || "Этого аккаунта больше нет на устройстве." };
  }
  return { ok: false, reason: "unavailable", message: "Сервер сейчас недоступен. Попробуйте позже." };
}

/** Убрать аккаунт с устройства. Это выход из него, а не только строка списка. */
export async function forgetAccount(userId: number): Promise<boolean> {
  try {
    const res = await fetch("/api/auth/accounts/forget", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ user_id: userId }),
    });
    return res.ok;
  } catch {
    return false;
  }
}

/**
 * Куда вести «Добавить аккаунт».
 *
 * `back` — адрес, с которого ушли: страница входа в этом режиме не уводит
 * вошедшего в кабинет, а показывает «Вернуться», и вернуться надо туда же, где
 * человек был, а не в корень раздела.
 */
export function addAccountHref(back: string): string {
  return `/login?${new URLSearchParams({ add: "1", back }).toString()}`;
}

/**
 * Куда ведёт форма входа, чтобы войти в истёкший запомненный аккаунт: логин
 * подставлен, и остаётся только пароль.
 *
 * `back` задан — человек сейчас в другом аккаунте, и тот не должен пропасть:
 * это тот же «Добавить аккаунт», только с известным логином.
 */
export function reloginHref(login: string | null, back?: string): string {
  const params = new URLSearchParams(back ? { add: "1", back } : {});
  if (login) params.set("login", login);
  return `/login?${params.toString()}`;
}
