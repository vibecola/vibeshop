/**
 * Техподдержка: типы ответов api-server и запросы к ним.
 *
 * Обе стороны — кабинет и админка — ходят в одни и те же ручки с разными
 * префиксами (`/api/support` против `/api/admin/support`), поэтому запрос
 * принимает базу параметром. Двух копий клиента здесь быть не должно: на
 * половине Jinja их было ровно две (support.js и admin-support.js), и они
 * успели разойтись — одна умела правку сообщений, вторая нет.
 *
 * Типы повторяют модели `app/models/support.py`. Повторяют, а не выводятся:
 * генератора схемы у нас нет, и новое поле придётся дописать и здесь — зато
 * лишнее поле в ответе разбор не ломает, а недостающее падает на typecheck.
 */

import { apiFetch } from "@/lib/auth-client";

export type TicketStatus = "new" | "in_progress" | "closed";
export type AuthorRole = "user" | "admin" | "system";

/** Кто автор обращения — от этого зависит плашка в админской очереди. */
export type AuthorKind = "company" | "expert" | "master" | "admin" | "user";

export type SupportMedia = {
  url: string;
  thumbnail_url: string | null;
};

export type SupportMessage = {
  id: number;
  author_role: AuthorRole;
  author_id: number;
  body: string;
  is_mine: boolean;
  is_edited: boolean;
  is_deleted: boolean;
  created_at: string;
  media: SupportMedia[];
};

export type TicketListItem = {
  id: number;
  title: string;
  status: TicketStatus;
  last_message_at: string;
  unread_count: number;
  /**
   * Начало последнего не удалённого сообщения. Пустой текст при заполненной
   * роли — сообщение состояло из одних фотографий: отдельного признака для
   * этого нет, и пары полей хватает, чтобы подписать строку «Фотография».
   */
  last_message_preview: string;
  last_message_author_role: AuthorRole | null;
};

export type TicketDetail = {
  id: number;
  title: string;
  status: TicketStatus;
  assigned_to: number | null;
  created_at: string;
  messages: SupportMessage[];
  unread_count: number;
  /**
   * Докуда дочитал собеседник: свои сообщения с id не больше этого получают
   * вторую галочку. `null` — читать пока некому, обращение никем не занято.
   */
  peer_last_read_id: number | null;
};

export type AdminTicketListItem = TicketListItem & {
  assigned_to: number | null;
  author_id: number;
  author_name: string;
  author_kind: AuthorKind;
};

export type AdminTicketDetail = TicketDetail & {
  author_id: number;
  author_name: string;
  author_kind: AuthorKind;
  assignee_name: string | null;
  internal_note: string;
};

export type SupportRevision = {
  previous_body: string;
  edited_at: string;
};

export type AdminInfo = { id: number; name: string };

export type UnreadCount = {
  count: number;
  /** Только у админского счётчика: новые обращения и непрочитанные ответы. */
  new_tickets?: number;
  unread_messages?: number;
};

/**
 * Куда ходить. Часть ручек есть только у одной стороны (`claim`, `assign`,
 * `note`, `revisions` — админские; `POST /tickets` — кабинетная), и вызывающий
 * обязан это знать. Прятать различие за общим клиентом незачем: экраны разные.
 */
export const USER_BASE = "/api/support";
export const ADMIN_BASE = "/api/admin/support";

/**
 * `null` вместо исключения — тот же договор, что у `apiFetch`: «до сервера не
 * дошли». Экран показывает плашку «нет связи» и живёт на том, что уже
 * загружено, вместо того чтобы обнулить список из-за одного таймаута.
 */
async function getJson<T>(path: string): Promise<T | null> {
  const res = await apiFetch(path);
  if (!res || !res.ok) return null;
  return (await res.json().catch(() => null)) as T | null;
}

export async function fetchTickets(
  status: "active" | "closed",
): Promise<TicketListItem[] | null> {
  return getJson<TicketListItem[]>(`${USER_BASE}/tickets?status=${status}`);
}

export async function fetchAdminTickets(
  filter: "new" | "mine" | "all",
): Promise<AdminTicketListItem[] | null> {
  return getJson<AdminTicketListItem[]>(`${ADMIN_BASE}/tickets?filter=${filter}`);
}

/**
 * Карточка обращения. `mark_read=false` стоит всегда: отметка о прочтении —
 * отдельное действие (`markRead`), и открытие карточки в фоновой вкладке
 * гасить бейдж не должно. На сервере значение по умолчанию пока `true` ради
 * старого JS; когда он уйдёт, оно станет `false`, а этот параметр — лишним, но
 * безвредным.
 */
export async function fetchTicket<T extends TicketDetail>(
  base: string,
  ticketId: number,
): Promise<T | null> {
  return getJson<T>(`${base}/tickets/${ticketId}?mark_read=false`);
}

/** Догон после разрыва соединения: только то, чего у клиента ещё нет. */
export async function fetchMessagesSince(
  base: string,
  ticketId: number,
  since: number,
): Promise<SupportMessage[] | null> {
  return getJson<SupportMessage[]>(
    `${base}/tickets/${ticketId}/messages?since=${since}&mark_read=false`,
  );
}

export async function fetchUnread(base: string): Promise<UnreadCount | null> {
  return getJson<UnreadCount>(`${base}/unread-count`);
}

/**
 * Ответ может быть МЕНЬШЕ запрошенного: сервер зажимает позицию по
 * максимальному существующему id и не откатывает её назад. Рисовать нужно то,
 * что вернулось, а не то, что отправляли.
 */
export async function markRead(
  base: string,
  ticketId: number,
  lastMessageId: number,
): Promise<number | null> {
  const res = await apiFetch(`${base}/tickets/${ticketId}/read`, {
    method: "POST",
    body: { last_message_id: lastMessageId },
  });
  if (!res || !res.ok) return null;
  const data = (await res.json().catch(() => null)) as { last_read_id?: number } | null;
  return data?.last_read_id ?? null;
}

const OFFLINE = "Нет связи с сервером. Попробуйте ещё раз.";

/** Текст ошибки от FastAPI: `detail` бывает строкой, а бывает списком. */
async function errorText(res: Response, fallback: string): Promise<string> {
  const data = (await res.json().catch(() => null)) as { detail?: unknown } | null;
  const detail = data?.detail;
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail)) {
    const joined = detail
      .map((item) => (item as { msg?: string })?.msg)
      .filter(Boolean)
      .join("; ");
    if (joined) return joined;
  }
  return fallback;
}

export type MessageResult =
  | { ok: true; message: SupportMessage }
  | { ok: false; error: string };

export async function sendMessage(
  base: string,
  ticketId: number,
  body: string,
  imageUrls: string[],
): Promise<MessageResult> {
  const res = await apiFetch(`${base}/tickets/${ticketId}/messages`, {
    method: "POST",
    body: { body, image_urls: imageUrls },
  });
  if (!res) return { ok: false, error: OFFLINE };
  if (!res.ok) return { ok: false, error: await errorText(res, "Не удалось отправить сообщение") };
  return { ok: true, message: (await res.json()) as SupportMessage };
}

/**
 * Правка и удаление живут под `/api/support/messages/...` даже у админа:
 * отдельной админской ручки нет, и это правильно — своё сообщение правит его
 * автор, кем бы он ни был.
 */
export async function editMessage(
  messageId: number,
  body: string,
): Promise<MessageResult> {
  const res = await apiFetch(`${USER_BASE}/messages/${messageId}`, {
    method: "PATCH",
    body: { body },
  });
  if (!res) return { ok: false, error: OFFLINE };
  if (!res.ok) return { ok: false, error: await errorText(res, "Не удалось изменить сообщение") };
  return { ok: true, message: (await res.json()) as SupportMessage };
}

export async function deleteMessage(messageId: number): Promise<string | null> {
  const res = await apiFetch(`${USER_BASE}/messages/${messageId}`, { method: "DELETE" });
  if (!res) return OFFLINE;
  if (!res.ok && res.status !== 204) {
    return await errorText(res, "Не удалось удалить сообщение");
  }
  return null;
}

export async function createTicket(
  title: string,
  body: string,
  imageUrls: string[],
): Promise<{ ok: true; ticket: TicketDetail } | { ok: false; error: string }> {
  const res = await apiFetch(`${USER_BASE}/tickets`, {
    method: "POST",
    body: { title, body, image_urls: imageUrls },
  });
  if (!res) return { ok: false, error: OFFLINE };
  if (!res.ok) return { ok: false, error: await errorText(res, "Не удалось создать обращение") };
  return { ok: true, ticket: (await res.json()) as TicketDetail };
}

export async function closeTicket(base: string, ticketId: number): Promise<boolean> {
  const res = await apiFetch(`${base}/tickets/${ticketId}/close`, { method: "POST" });
  return Boolean(res && (res.ok || res.status === 204));
}

/**
 * Взять обращение себе. 409 — это «уже взял другой»: не отказ в правах и не
 * обрыв связи, а гонка двух администраторов в одной очереди, и сказать человеку
 * надо именно это, а заодно перечитать очередь.
 */
export async function claimTicket(
  ticketId: number,
): Promise<
  | { ok: true; ticket: TicketDetail }
  | { ok: false; error: string; taken: boolean }
> {
  const res = await apiFetch(`${ADMIN_BASE}/tickets/${ticketId}/claim`, { method: "POST" });
  if (!res) return { ok: false, error: OFFLINE, taken: false };
  if (res.status === 409) {
    return { ok: false, error: "Обращение уже взял другой администратор", taken: true };
  }
  if (!res.ok) {
    return { ok: false, error: await errorText(res, "Не удалось взять обращение"), taken: false };
  }
  // Ручка отвечает базовой карточкой (`TicketDetailResponse`), без автора и
  // заметки, поэтому экран после захвата перечитывает карточку целиком, а не
  // подставляет этот ответ.
  return { ok: true, ticket: (await res.json()) as TicketDetail };
}

export async function assignTicket(
  ticketId: number,
  adminId: number,
): Promise<string | null> {
  const res = await apiFetch(`${ADMIN_BASE}/tickets/${ticketId}/assign`, {
    method: "POST",
    body: { admin_id: adminId },
  });
  if (!res) return OFFLINE;
  if (!res.ok) return await errorText(res, "Не удалось передать обращение");
  return null;
}

export async function fetchAdmins(): Promise<AdminInfo[] | null> {
  return getJson<AdminInfo[]>(`${ADMIN_BASE}/admins`);
}

export async function saveNote(ticketId: number, note: string): Promise<string | null> {
  const res = await apiFetch(`${ADMIN_BASE}/tickets/${ticketId}/note`, {
    method: "PUT",
    body: { note },
  });
  if (!res) return OFFLINE;
  if (!res.ok && res.status !== 204) return await errorText(res, "Не удалось сохранить заметку");
  return null;
}

export async function fetchRevisions(messageId: number): Promise<SupportRevision[] | null> {
  return getJson<SupportRevision[]>(`${ADMIN_BASE}/messages/${messageId}/revisions`);
}

/** Загрузка фотографии. Лимит в 20 МБ сервер держит сам, читая файл потоком. */
export async function uploadImage(
  file: File,
): Promise<{ ok: true; media: SupportMedia } | { ok: false; error: string }> {
  const form = new FormData();
  form.append("file", file);
  const res = await apiFetch(`${USER_BASE}/images`, { method: "POST", formData: form });
  if (!res) return { ok: false, error: OFFLINE };
  if (!res.ok) return { ok: false, error: await errorText(res, "Не удалось загрузить фото") };
  const data = (await res.json()) as { url: string; thumbnail_url?: string };
  return { ok: true, media: { url: data.url, thumbnail_url: data.thumbnail_url ?? null } };
}

export const STATUS_LABEL: Record<TicketStatus, string> = {
  new: "Новое",
  in_progress: "В работе",
  closed: "Закрыто",
};

export const KIND_LABEL: Record<AuthorKind, string> = {
  company: "Компания",
  expert: "Эксперт",
  master: "Мастер",
  admin: "Администратор",
  user: "Пользователь",
};

/**
 * Ответ нейросети. Текст ошибки нужен целиком: 503 «ИИ недоступен» и 400
 * «слишком длинный текст» ведут человека к разным действиям, и общее «не
 * получилось» отправило бы его жать кнопку по кругу.
 */
export type AiResult = { ok: true; text: string } | { ok: false; error: string };

const AI_OFFLINE = "ИИ сейчас недоступен. Попробуйте ещё раз.";

async function aiRequest(
  path: string,
  body?: Record<string, unknown>,
): Promise<AiResult> {
  const res = await apiFetch(path, { method: "POST", ...(body ? { body } : {}) });
  if (!res) return { ok: false, error: OFFLINE };
  if (!res.ok) return { ok: false, error: await errorText(res, AI_OFFLINE) };
  const data = (await res.json().catch(() => null)) as
    | { summary?: string; text?: string }
    | null;
  const text = data?.summary ?? data?.text;
  if (!text) return { ok: false, error: AI_OFFLINE };
  return { ok: true, text };
}

/** Выжимка переписки. Наружу уходит только id: текст собирает сервер. */
export async function fetchAiSummary(ticketId: number): Promise<AiResult> {
  return aiRequest(`${ADMIN_BASE}/tickets/${ticketId}/ai-summary`);
}

/** Черновик администратора в официальном стиле. */
export async function rewriteOfficial(text: string): Promise<AiResult> {
  return aiRequest(`${ADMIN_BASE}/ai/rewrite`, { text });
}
