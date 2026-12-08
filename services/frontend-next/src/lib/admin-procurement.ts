/**
 * Комплектация в админке — `/admin/procurement`.
 *
 * Источник — `api-server/app/routers/admin_procurement.py`. Предложение и файл —
 * те же типы, что у дизайнера (`lib/procurement.ts`): одна карточка предложения
 * на два экрана. Клиента дизайнера здесь нет ни в одном типе: сервер его не отдаёт.
 */

import {
  read,
  type CategorySource,
  type Offer,
  type OfferRevision,
  type ProjectFile,
  type ProjectStatus,
  type RequestStatus,
} from "./procurement";

const API = "/api/admin/procurement";

export const PAGE_SIZE = 30;

export type AdminDesigner = {
  id: number;
  name: string;
  phone: string | null;
  avatar_url: string | null;
};

export type AdminRequestRow = {
  id: number;
  project_id: number;
  title: string;
  status: RequestStatus;
  category_name: string | null;
  designer: AdminDesigner;
  offers_count: number;
  /** Чьи предложения выбрал дизайнер, через запятую; никого — `null`. */
  accepted_company_name: string | null;
  created_at: string;
  updated_at: string;
};

export type AdminRequest = AdminRequestRow & {
  text: string;
  budget_kopecks: number | null;
  deadline: string | null;
  category_source: CategorySource;
  city_name: string | null;
  project_status: ProjectStatus;
  /** Скольким компаниям видна открытая заявка с категорией. */
  companies_count: number | null;
  closed_at: string | null;
  project_files: ProjectFile[];
  offers: Offer[];
  recipients: AdminRecipient[];
};

/** Итог письма о заявке; `null` — до учёта итогов или процесс упал между захватом и отправкой. */
export type EmailStatus = "sent" | "bounced" | "failed" | "disabled" | "no_address" | "not_allowed";

/** Компания, которой разослали заявку: итог письма, первое открытие, предложение. */
export type AdminRecipient = {
  company_id: number;
  company_name: string;
  /** Когда заявку разослали; `null` — ответила, не получив рассылки. */
  notified_at: string | null;
  email_status: EmailStatus | null;
  email_error: string | null;
  email_at: string | null;
  viewed: boolean;
  first_viewed_at: string | null;
  first_source: "email" | "push" | "cabinet" | null;
  offer_status: "sent" | "rejected" | "accepted" | null;
  offer_at: string | null;
};

/** Кабинет, чья почта отвечает отказом. */
export type AdminEmailProblem = {
  user_id: number;
  user_type: "company" | "specialist" | "admin";
  company_id: number | null;
  specialist_id: number | null;
  name: string;
  address: string;
  reason: string;
  diagnostic: string | null;
  bounced_at: string;
  bounces_count: number;
  /** Человек нажал «Я проверил адрес», новых отказов после этого не было. */
  dismissed_at: string | null;
};

export type AdminProjectRow = {
  id: number;
  status: ProjectStatus;
  city_name: string | null;
  designer: AdminDesigner;
  requests_count: number;
  open_requests_count: number;
  offers_count: number;
  created_at: string;
  updated_at: string;
};

export type AdminProject = {
  id: number;
  status: ProjectStatus;
  city_name: string | null;
  designer: AdminDesigner;
  created_at: string;
  updated_at: string;
  files: ProjectFile[];
  requests: AdminRequestRow[];
};

export type Page<T> = { items: T[]; total: number; offset: number; limit: number };

function listQuery(q: string, status: string, page: number): string {
  const search = new URLSearchParams({
    offset: String((page - 1) * PAGE_SIZE),
    limit: String(PAGE_SIZE),
  });
  if (q) search.set("q", q);
  if (status) search.set("status", status);
  return search.toString();
}

export function fetchRequests(q: string, status: string, page: number): Promise<Page<AdminRequestRow>> {
  return read(`${API}/requests?${listQuery(q, status, page)}`, "Не удалось загрузить заявки");
}

export function fetchEmailProblems(): Promise<AdminEmailProblem[]> {
  return read(`${API}/email-problems`, "Не удалось загрузить отказы почты");
}

export function fetchRequest(id: number): Promise<AdminRequest> {
  return read(`${API}/requests/${id}`, "Не удалось загрузить заявку");
}

export function fetchProjects(q: string, status: string, page: number): Promise<Page<AdminProjectRow>> {
  return read(`${API}/projects?${listQuery(q, status, page)}`, "Не удалось загрузить проекты");
}

export function fetchProject(id: number): Promise<AdminProject> {
  return read(`${API}/projects/${id}`, "Не удалось загрузить проект");
}

export function fetchOfferHistory(id: number): Promise<{ offer_id: number; revisions: OfferRevision[] }> {
  return read(`${API}/offers/${id}/history`, "Не удалось загрузить историю");
}
