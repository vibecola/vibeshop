/** Заявки по категориям компании и предложения по каждой заявке. */

import { ProcurementError, read, threadQuery } from "./procurement";
import type {
  OfferItemFile,
  OfferStatus,
  MessageInput,
  ProcurementMessage,
  ProcurementMessageList,
  ProjectFile,
  RequestStatus,
  UploadedFile,
  ValueKind,
} from "./procurement";
import type { Outcome } from "./procurement-company-logic";
import type { ContactMode } from "./procurement-logic";

export { ProcurementError };
export type { Outcome };

/** Маршруты компании, включая загрузку файлов к товарам предложения. */
export const COMPANY_API = "/api/procurement/company";
const API = COMPANY_API;

export const COMPANY_REQUESTS_PAGE_SIZE = 20;

export type CompanyTab = "new" | "mine" | "won" | "closed";
export type CompanySort = "new" | "deadline" | "budget";

export type CompanyRequestItem = {
  id: number;
  title: string;
  text: string;
  category_id: number;
  category_name: string | null;
  budget_kopecks: number | null;
  deadline: string | null;
  city_name: string | null;
  status: RequestStatus;
  created_at: string;
  /** Когда заявку закрыли или отменили. */
  closed_at: string | null;
  my_offer_status: OfferStatus | null;
  files_count: number;
  outcome: Outcome | null;
  /** Компания ещё не открывала заявку после последнего изменения. */
  is_unread: boolean;
  /** Сообщения дизайнера, которые компания ещё не открыла. */
  unread_messages_count?: number;
  /** Сколько компаний уже откликнулось на эту заявку. */
  offers_count?: number;
  designer_name?: string | null;
  designer_avatar_url?: string | null;
  last_activity_at?: string | null;
  last_message_preview?: string | null;
  needs_attention?: boolean;
  /** Почему заявка у компании: товары в каталоге или направление из описания. */
  match?: RequestMatch | null;
};

export type RequestMatch = {
  kind: "catalog" | "direction";
  /** Опубликованные товары компании в категории заявки (для `catalog`). */
  catalog_products: number | null;
  /** Название направления, по тегу которого пришла заявка (для `direction`). */
  direction: string | null;
};

export type CompanyRequestList = {
  items: CompanyRequestItem[];
  total: number;
  offset: number;
  limit: number;
};

export type CompanyOfferItem = {
  kind: "product" | "custom";
  product_id: number | null;
  name: string;
  description: string | null;
  image_url: string | null;
  files: OfferItemFile[];
  price_kopecks: number | null;
  price_from: boolean;
  discount_kind: ValueKind | null;
  discount_value: number | null;
  final_price_kopecks: number | null;
  is_live: boolean;
  catalog_price_kopecks: number | null;
};

export type CompanyOffer = {
  id: number;
  status: OfferStatus;
  items: CompanyOfferItem[];
  delivery_terms: string | null;
  service_terms: string | null;
  comment: string | null;
  terms: string | null;
  delivery_date: string | null;
  manager_name: string;
  manager_phone: string;
  reward_kind: ValueKind | null;
  reward_value: number | null;
  created_at: string;
  updated_at: string;
};

export type CompanyRequest = CompanyRequestItem & {
  files: ProjectFile[];
  contact: {
    mode: ContactMode;
    name: string | null;
    phone: string | null;
    specialist_id: number | null;
  };
  specialist: { id: number; full_name: string; avatar_url: string | null };
  my_offer: CompanyOffer | null;
  reward_allowed: boolean;
};

export type CompanyContact = { id: number; name: string; phone: string };

/** Максимум товаров в предложении по одной заявке. */
export const MAX_OFFER_ITEMS = 40;

type Discount = {
  discount_kind: ValueKind | null;
  discount_value: number | null;
};

/** Товар каталога по id или свой товар с названием, ценой, описанием и файлами. */
export type OfferBodyItem =
  | ({ product_id: number } & Discount)
  | ({
      name: string;
      description: string | null;
      price_kopecks: number;
      price_from: boolean;
      files: UploadedFile[];
    } & Discount);

export type OfferBody = {
  items: OfferBodyItem[];
  terms?: string | null;
  delivery_date?: string | null;
  manager_name: string;
  manager_phone: string;
  reward_kind?: ValueKind | null;
  reward_value?: number | null;
};

export function loadCompanyRequests(params: {
  tab: CompanyTab;
  q?: string;
  category?: string;
  sort?: CompanySort;
  offset?: number;
}): Promise<CompanyRequestList> {
  const query = new URLSearchParams({
    tab: params.tab,
    sort: params.sort ?? "new",
    offset: String(params.offset ?? 0),
    limit: String(COMPANY_REQUESTS_PAGE_SIZE),
  });
  if (params.q) query.set("q", params.q);
  if (params.category) query.set("category_id", params.category);
  return read(`${API}/requests?${query}`, "Не удалось загрузить заявки");
}

export function loadCompanyRequestCategories(tab: CompanyTab, q: string): Promise<{ id: number; name: string }[]> {
  const query = new URLSearchParams({ tab });
  if (q) query.set("q", q);
  return read(`${API}/requests/categories?${query}`, "Не удалось загрузить категории заявок");
}

export function loadCompanyRequest(id: number): Promise<CompanyRequest> {
  return read(`${API}/requests/${id}`, "Не удалось загрузить заявку");
}

/** Заявок на каждой вкладке, без поиска и категории. */
export type CompanyTabCounts = Record<CompanyTab, number> & {
  unread_chats?: Partial<Record<CompanyTab, number>>;
  unread_chat_count?: number;
  unread_message?: { request_id: number; designer?: string; text?: string };
};

export function loadTabCounts(): Promise<CompanyTabCounts> {
  return read(`${API}/requests/tab-counts`, "Не удалось загрузить счётчики вкладок");
}

export function markAllCompanyRequestMessagesRead(): Promise<void> {
  return read(`${API}/requests/read-all`, "Не удалось отметить заявки прочитанными", { method: "POST" });
}

export function loadNewCount(): Promise<{ count: number }> {
  return read(`${API}/requests/new-count`, "Не удалось загрузить счётчик заявок");
}

export function saveOffer(requestId: number, body: OfferBody): Promise<CompanyOffer> {
  return read(`${API}/requests/${requestId}/offer`, "Не удалось отправить предложение", {
    method: "PUT",
    body,
  });
}

export function withdrawOffer(requestId: number): Promise<void> {
  return read(`${API}/requests/${requestId}/offer`, "Не удалось отозвать предложение", {
    method: "DELETE",
  });
}

export function loadContacts(): Promise<CompanyContact[]> {
  return read(`${API}/contacts`, "Не удалось загрузить контакты");
}

export function createContact(body: { name: string; phone: string }): Promise<CompanyContact> {
  return read(`${API}/contacts`, "Не удалось сохранить контакт", { method: "POST", body });
}

export function updateContact(
  id: number,
  body: { name: string; phone: string },
): Promise<CompanyContact> {
  return read(`${API}/contacts/${id}`, "Не удалось сохранить контакт", { method: "PATCH", body });
}

export function deleteContact(id: number): Promise<void> {
  return read(`${API}/contacts/${id}`, "Не удалось удалить контакт", { method: "DELETE" });
}

export function loadCompanyRequestMessages(requestId: number, before?: number, markRead = true): Promise<ProcurementMessageList> {
  const query = new URLSearchParams(threadQuery(before));
  if (!markRead) query.set("mark_read", "false");
  return read(`${API}/requests/${requestId}/messages${query.size ? `?${query}` : ""}`, "Не удалось загрузить сообщения");
}

export function markCompanyRequestMessagesRead(requestId: number, throughId: number): Promise<void> {
  return read(`${API}/requests/${requestId}/messages/read?through_id=${throughId}`, "Не удалось отметить сообщения прочитанными", { method: "POST" });
}

export function sendCompanyRequestMessage(
  requestId: number,
  body: MessageInput,
): Promise<ProcurementMessage> {
  return read(`${API}/requests/${requestId}/messages`, "Не удалось отправить сообщение", {
    method: "POST",
    body,
  });
}


/** Правка своего сообщения компанией. Только в открытой заявке (иначе 409). */
export function editCompanyRequestMessage(
  requestId: number,
  messageId: number,
  text: string,
): Promise<ProcurementMessage> {
  return read(`${API}/requests/${requestId}/messages/${messageId}`, "Не удалось изменить сообщение", {
    method: "PATCH",
    body: { text },
  });
}
