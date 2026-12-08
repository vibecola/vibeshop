/**
 * Экран «Пользователи» админки: аккаунты мобильного приложения.
 *
 * Источник — `app/routers/admin_app_users.py` и `app/models/admin_app_users.py`
 * в api-server. Типы держатся в синхроне руками: поле `| None` там обязано
 * остаться `| null` здесь, иначе отсутствие молча станет нулём.
 *
 * Суммы — целые копейки. «Сколько генераций» сервер отдаёт готовым числом по
 * текущей цене (`generations_left`), а сама цена едет рядом: на ней экран
 * считает, сколько станет после начисления, до запроса.
 */

import { authedFetch, errorFrom } from "./auth-client";

const BASE = "/api/admin/app-users";

export const PAGE_SIZE = 50;
/** Потолок одного начисления в рублях — `MAX_GRANT_AMOUNT` на сервере (в копейках). */
export const MAX_GRANT_RUB = 25_000;
export const PERIODS = [7, 30, 90] as const;
export type Period = (typeof PERIODS)[number];

export type Provider = "local" | "vk" | "yandex";

export const PROVIDER_LABELS: Record<string, string> = {
  local: "Почта",
  vk: "VK",
  yandex: "Яндекс",
};

export type AppUserListItem = {
  id: number;
  provider: string;
  email: string | null;
  full_name: string | null;
  phone: string | null;
  balance: number;
  reserved_balance: number;
  generations: number;
  created_at: string;
  deleted: boolean;
};

export type AppUserList = {
  items: AppUserListItem[];
  total: number;
  generation_price: number | null;
};

export type AppUserBalance = {
  balance: number;
  reserved_balance: number;
  available: number;
  generation_price: number | null;
  generations_left: number | null;
};

export type AppUserJob = {
  id: number;
  mode: string | null;
  status: string;
  title: string | null;
  error_message: string | null;
  /** Сырой ответ провайдера, когда `error_message` — его пересказ. */
  error_detail: string | null;
  cost_amount: number;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  duration_seconds: number | null;
  thumbnail_url: string | null;
  image_url: string | null;
};

export type AppUserTransaction = {
  id: number;
  type: "credit" | "debit";
  amount: number;
  status: string;
  description: string | null;
  operation: string | null;
  reason: string | null;
  admin_name: string | null;
  created_at: string;
};

export type AppUserCard = {
  account: {
    id: number;
    provider: string;
    email: string | null;
    full_name: string | null;
    phone: string | null;
    created_at: string;
    deleted: boolean;
    last_seen_at: string | null;
    last_platform: string | null;
  };
  balance: AppUserBalance;
  stats: {
    total: number;
    completed: number;
    failed: number;
    in_progress: number;
    first_at: string | null;
    last_at: string | null;
    avg_duration_seconds: number | null;
    spent: number;
    peak_hour: number | null;
  };
  days: number;
  daily: { day: string; total: number; failed: number }[];
  jobs: AppUserJob[];
  transactions: AppUserTransaction[];
};

export type GrantResult = {
  balance: AppUserBalance;
  amount: number;
  transaction_id: number;
  repeated: boolean;
};

export class RequestFailed extends Error {}

async function getJson<T>(path: string, fallback: string): Promise<T> {
  const response = await authedFetch(path);
  if (!response?.ok) throw new RequestFailed(await errorFrom(response, fallback));
  return (await response.json()) as T;
}

export function fetchAppUsers(params: {
  q: string;
  provider: Provider | "";
  page: number;
}): Promise<AppUserList> {
  const query = new URLSearchParams({
    offset: String((params.page - 1) * PAGE_SIZE),
    limit: String(PAGE_SIZE),
  });
  if (params.q) query.set("q", params.q);
  if (params.provider) query.set("provider", params.provider);
  return getJson(`${BASE}?${query}`, "Не удалось загрузить пользователей.");
}

export function fetchAppUser(id: number, days: Period): Promise<AppUserCard> {
  return getJson(`${BASE}/${id}?days=${days}`, "Не удалось загрузить аккаунт.");
}

export async function grantBalance(
  id: number,
  body: { amount: number; reason: string; request_key: string },
): Promise<GrantResult> {
  const response = await authedFetch(`${BASE}/${id}/grant`, { method: "POST", json: body });
  if (!response?.ok) throw new RequestFailed(await errorFrom(response, "Не удалось начислить."));
  return (await response.json()) as GrantResult;
}

/** Ключ формы: один на отправку, повтор той же отправки сервер не начислит дважды. */
export function newRequestKey(): string {
  return crypto.randomUUID().replaceAll("-", "");
}

/** Как назвать аккаунт: почта, имя, телефон, а без них — номер. */
export function accountTitle(a: { id: number; email: string | null; full_name: string | null; phone: string | null }): string {
  return a.email || a.full_name || a.phone || `Аккаунт #${a.id}`;
}

/** Инициалы для кружка: у почты — «@», у имени — первые буквы двух слов. */
export function initials(a: { email: string | null; full_name: string | null }): string {
  if (!a.full_name) return "@";
  const parts = a.full_name.trim().split(/\s+/).filter(Boolean);
  return parts.slice(0, 2).map((part) => part[0]!.toUpperCase()).join("") || "@";
}

export const AVATAR_COLORS: Record<string, string> = {
  vk: "bg-[#0077ff]",
  yandex: "bg-[#fc3f1d]",
  local: "bg-slate-400",
};

export function seconds(value: number | null): string {
  if (value === null) return "—";
  if (value < 60) return `${Math.round(value)} с`;
  const minutes = Math.floor(value / 60);
  return `${minutes} мин ${Math.round(value - minutes * 60)} с`;
}
