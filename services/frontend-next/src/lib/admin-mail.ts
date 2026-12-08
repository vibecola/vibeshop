/**
 * Почта в админке — `/api/admin/mail`: отказы доставки за период.
 */

import { read } from "./procurement";

const API = "/api/admin/mail";

export type MailPeriod = "7" | "30" | "90";

export type MailAccount = {
  user_id: number;
  user_type: "company" | "specialist" | "admin";
  company_id: number | null;
  specialist_id: number | null;
  name: string;
  /** Нажал «Адрес верный» после последнего отказа. */
  dismissed: boolean;
};

export type MailBounce = {
  address: string;
  /** `null` — адрес сейчас ничей: сменили или ошиблись при регистрации. */
  account: MailAccount | null;
  reason: string;
  status: string | null;
  diagnostic: string | null;
  bounced_at: string;
  bounces_count: number;
};

export function fetchMailBounces(days: MailPeriod, q: string): Promise<MailBounce[]> {
  const search = new URLSearchParams({ days });
  if (q) search.set("q", q);
  return read(`${API}/bounces?${search}`, "Не удалось загрузить отказы");
}
