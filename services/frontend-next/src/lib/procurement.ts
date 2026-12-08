/**
 * Комплектация, сторона дизайнера: типы ответов и запросы.
 *
 * У проекта список заявок (NEC-640): отдельной заявки на экранах нет. Дизайнер пишет
 * текст, `parseText` делит его на заявки с категориями, `createProject` отправляет.
 *
 * Типы держатся вручную вровень с `api-server/app/models/procurement.py`. Всё, что сервер помечает `| None`,
 * здесь `| null`. Чистая логика и тексты лежат в `procurement-logic.ts`.
 */

import { apiFetch, errorFrom } from "./auth-client";
import type { ContactMode, RevisionChange, RevisionKind } from "./procurement-logic";
import { uploadToS3 } from "./videos";

const API = "/api/procurement";

export const PROJECTS_PAGE_SIZE = 20;

export type ProjectStatus = "active" | "archived";
export type RequestStatus = "open" | "closed" | "cancelled";
export type CategorySource = "pending" | "ai" | "designer" | "failed";
export type OfferStatus = "sent" | "rejected" | "accepted";
export type ValueKind = "percent" | "amount";

export type ProjectFile = {
  id: number;
  url: string;
  thumbnail_url: string | null;
  kind: "pdf" | "image";
  original_name: string;
  size_bytes: number;
  sort_order: number;
  status: "pending" | "ready";
};

/** Заявка проекта: что ищет дизайнер, одной строкой, и её категория. */
export type ProjectRequest = {
  id: number;
  text: string;
  category_id: number | null;
  category_name: string | null;
  /** `pending` — категорию ещё подбирает нейросеть, `failed` — не подобрала. */
  category_source: CategorySource;
  is_closed: boolean;
  is_replaced?: boolean;
  updated_at?: string | null;
  /** Сколько компаний продаёт в категории заявки; `null`, пока категории нет. */
  companies_count: number | null;
  /** Сколько компаний предложили товар именно к этой заявки. */
  offers: Offer[];
  status: RequestStatus;
  budget_kopecks: number | null;
  deadline: string | null;
  offers_count: number;
  created_at: string;
};

/** Заявка из разбора текста: ещё не сохранена. */
export type Position = Pick<ProjectRequest, "id" | "text" | "category_id" | "category_name" | "category_source" | "is_closed" | "is_replaced" | "updated_at" | "companies_count" | "offers_count" | "created_at">;

export type ParsedRequest = {
  text: string;
  category_id: number | null;
  category_name: string | null;
  companies_count: number | null;
};

export type ParseResponse = {
  title: string;
  requests: ParsedRequest[];
  /** `false` — нейросеть не ответила: текст поделён по строкам, категорий нет. */
  recognized: boolean;
};

/** Заявка к отправке. `category_source: "ai"` — категорию предложил разбор, дизайнер её не менял. */
export type RequestInput = {
  text: string;
  category_id: number | null;
  category_source?: "ai" | "designer" | null;
};

/** Строка заявки в карточке проекта: сколько предложений и выбрано ли что-то. */
export type RequestSummary = { text: string; offers_count: number; selected: boolean };

export type ProjectListItem = {
  id: number;
  title: string;
  /** `active` — открыт, `archived` — дизайнер закрыл проект. */
  status: ProjectStatus;
  city_id: number | null;
  city_name: string | null;
  budget_kopecks: number | null;
  deadline: string | null;
  cover_url: string | null;
  request_previews: string[];
  /** Первые три заявки с их состоянием; приходит только в списке проектов. */
  request_summaries?: RequestSummary[];
  /** Заявки, на которые есть хотя бы одно предложение. */
  requests_with_offers_count?: number;
  companies_count: number | null;
  responded_count: number;
  files_count?: number;
  selected_count: number;
  opened_count: number;
  requests_count: number;
  open_requests_count: number;
  offers_count: number;
  new_offers_count: number;
  /** Сообщения компаний, которые дизайнер ещё не открыл, по всем заявкам проекта. */
  unread_messages_count?: number;
  /** Последнее событие от компаний; по нему (после непрочитанного) сервер сортирует список. */
  last_activity_at?: string | null;
  created_at: string;
  updated_at: string;
};

export type ProjectResponse = ProjectListItem & {
  client_note: string | null;
  designer_phone: string | null;
  contact_mode: ContactMode;
  client_name: string | null;
  client_phone: string | null;
  contact: {
    mode: ContactMode;
    name: string | null;
    phone: string | null;
    specialist_id: number | null;
  };
  files: ProjectFile[];
  requests: ProjectRequest[];
};

export type ProjectListResponse = {
  items: ProjectListItem[];
  total: number;
  offset: number;
  limit: number;
};

export type CategoryOption = { id: number; name: string; path: string; companies_count: number };

export type OfferRevisionItem = {
  /** У своей заявки (товара нет в каталоге) `null`. */
  product_id: number | null;
  custom?: boolean;
  name: string | null;
  price_kopecks: number | null;
  price_from?: boolean;
  discount_kind: ValueKind | null;
  discount_value: number | null;
  final_price_kopecks: number | null;
};

/** Файл своей заявки предложения: фото или PDF, загруженные компанией. */
export type OfferItemFile = {
  url: string;
  thumbnail_url: string | null;
  kind: "pdf" | "image";
  original_name: string;
  size_bytes: number;
};

export type OfferItem = {
  /** `custom` — своя заявка компании: товара нет в каталоге, всё в описании и файлах. */
  kind: "product" | "custom";
  product_id: number | null;
  name: string;
  description: string | null;
  image_url: string | null;
  files: OfferItemFile[];
  price_kopecks: number | null;
  /** Цена «от»: только у своей заявки. */
  price_from: boolean;
  discount_kind: ValueKind | null;
  discount_value: number | null;
  final_price_kopecks: number | null;
  is_live: boolean;
  catalog_price_kopecks: number | null;
  previous: OfferRevisionItem | null;
};

export type Offer = {
  id: number;
  company: { id: number; name: string; logo_url: string | null; slug?: string | null };
  status: OfferStatus;
  items: OfferItem[];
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
  is_new: boolean;
  is_changed: boolean;
  changes_count: number;
  /** В проекте появились заявки уже после этого ответа. */
  is_outdated: boolean;
  /** Когда дизайнер выбрал предложение; `null` у невыбранного. */
  accepted_at: string | null;
  /** Снимок на момент выбора: товары, цены, условия, контакт. */
  accepted_snapshot: Record<string, unknown> | null;
  /** Компания изменила предложение после того, как его выбрали. */
  changed_after_accept: boolean;
};

export type OfferRevision = {
  id: number;
  kind: RevisionKind;
  created_at: string;
  items: OfferRevisionItem[];
  reward_kind: ValueKind | null;
  reward_value: number | null;
  delivery_terms: string | null;
  service_terms: string | null;
  terms?: string | null;
  delivery_date?: string | null;
  changes: RevisionChange[];
};

/** Отказ сервера словами и его код: экрану надо отличать 403, 404 и 409. */
export class ProcurementError extends Error {
  status: number | null;
  constructor(message: string, status: number | null) {
    super(message);
    this.status = status;
  }
}

export async function read<T>(
  path: string,
  fallback: string,
  init?: Parameters<typeof apiFetch>[1],
): Promise<T> {
  const response = await apiFetch(path, init);
  if (!response || !response.ok) {
    throw new ProcurementError(await errorFrom(response, fallback), response?.status ?? null);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export function loadProjects(params: {
  status: ProjectStatus;
  q: string;
  page: number;
}): Promise<ProjectListResponse> {
  const query = new URLSearchParams({
    status: params.status,
    offset: String((params.page - 1) * PROJECTS_PAGE_SIZE),
    limit: String(PROJECTS_PAGE_SIZE),
  });
  if (params.q) query.set("q", params.q);
  return read(`${API}/projects?${query}`, "Не удалось загрузить проекты");
}

export function loadProject(id: number): Promise<ProjectResponse> {
  return read(`${API}/projects/${id}`, "Не удалось загрузить проект");
}

export function createProject(body: unknown): Promise<ProjectResponse> {
  return read(`${API}/projects`, "Не удалось создать проект", { method: "POST", body });
}

export function updateProject(id: number, body: unknown): Promise<ProjectResponse> {
  return read(`${API}/projects/${id}`, "Не удалось сохранить проект", { method: "PATCH", body });
}

/** Закрыть проект (компании больше не отвечают) или открыть его снова. */
export function setProjectClosed(id: number, closed: boolean): Promise<ProjectResponse> {
  return read(
    `${API}/projects/${id}/${closed ? "close" : "reopen"}`,
    closed ? "Не удалось закрыть проект" : "Не удалось открыть проект",
    { method: "POST" },
  );
}

export function deleteProject(id: number): Promise<void> {
  return read(`${API}/projects/${id}`, "Не удалось удалить проект", { method: "DELETE" });
}

/** Свободный текст → заявки с категориями. Ничего не сохраняет. */
export function parseText(text: string): Promise<ParseResponse> {
  return read(`${API}/parse`, "Не удалось разобрать текст", { method: "POST", body: { text } });
}

export function reviewRequests(requests: RequestInput[]): Promise<{ requests: ParsedRequest[] }> {
  return read(`${API}/review`, "Не удалось проверить список", { method: "POST", body: { requests } });
}

export function splitRequest(request: ProjectRequest, sourceText: string, requests: RequestInput[]): Promise<ProjectResponse> {
  if (!request.updated_at) throw new Error("Обновите проект и повторите разделение");
  return read(`${API}/requests/${request.id}/split`, "Не удалось применить разделение", {
    method: "POST",
    body: { expected_updated_at: request.updated_at, source_text: sourceText, requests },
  });
}

export function addRequests(projectId: number, requests: RequestInput[]): Promise<ProjectResponse> {
  return read(`${API}/projects/${projectId}/requests`, "Не удалось добавить заявки", {
    method: "POST",
    body: { requests },
  });
}

/** Текст, категория, закрыть (`closed: true`) или открыть снова; ответ — проект целиком. */
export function updateRequest(
  id: number,
  body: { text?: string; category_id?: number; closed?: boolean; budget_kopecks?: number | null; deadline?: string | null },
): Promise<ProjectResponse> {
  return read(`${API}/requests/${id}`, "Не удалось сохранить заявку", { method: "PATCH", body });
}

/** Убрать заявку; 409, если компании уже ответили на проект (тогда её закрывают). */
export function deleteRequest(id: number): Promise<ProjectResponse> {
  return read(`${API}/requests/${id}`, "Не удалось удалить заявку", { method: "DELETE" });
}

/** Проект по id заявки: ссылки из старых писем вели на экран заявки. */
export function loadRequestProject(requestId: number): Promise<{ project_id: number }> {
  return read(`${API}/requests/${requestId}/project`, "Не удалось найти проект");
}

/** Выбрать можно несколько предложений; `unaccept` снимает выбор. */
export function offerAction(
  id: number,
  action: "reject" | "unreject" | "accept" | "unaccept",
): Promise<ProjectResponse> {
  return read(`${API}/offers/${id}/${action}`, "Не удалось изменить предложение", {
    method: "POST",
  });
}

export function loadOfferHistory(id: number): Promise<{ offer_id: number; revisions: OfferRevision[] }> {
  return read(`${API}/offers/${id}/history`, "Не удалось загрузить историю");
}

export function loadCategories(): Promise<CategoryOption[]> {
  return read(`${API}/categories`, "Не удалось загрузить категории");
}

export function deleteProjectFile(projectId: number, fileId: number): Promise<void> {
  return read(`${API}/projects/${projectId}/files/${fileId}`, "Не удалось удалить файл", {
    method: "DELETE",
  });
}

/** Новый порядок файлов проекта; первая картинка — обложка в списке проектов. */
export function reorderProjectFiles(projectId: number, fileIds: number[]): Promise<ProjectFile[]> {
  return read(`${API}/projects/${projectId}/files/order`, "Не удалось сохранить порядок файлов", {
    method: "PUT",
    body: { file_ids: fileIds },
  });
}

/**
 * Файл, загруженный в хранилище сразу при выборе, ещё ни к чему не привязанный.
 * Проект присылает его при сохранении (`createProject`, `attachProjectFiles`), и
 * только тогда сервер записывает строку — как фото проектов портфолио.
 */
export type UploadedFile = {
  url: string;
  thumbnail_url: string | null;
  kind: "pdf" | "image";
  original_name: string;
};

/** `base` — `/api/procurement` дизайнера или `/api/procurement/company` компании. */
export async function uploadProcurementImage(file: File, base: string = API): Promise<UploadedFile> {
  const formData = new FormData();
  formData.append("file", file);
  const done = await read<UploadedFile & { size_bytes: number }>(
    `${base}/files/images`,
    "Не удалось загрузить фото",
    { method: "POST", formData },
  );
  return {
    url: done.url,
    thumbnail_url: done.thumbnail_url ?? null,
    kind: "image",
    original_name: done.original_name,
  };
}

/**
 * Где остановилась загрузка PDF. Живёт у файла: повтор после обрыва не просит
 * вторую подпись, если первая ещё годна, и не грузит заново уже лежащий файл.
 */
export type PdfProgress = {
  init?: { url: string; fields: Record<string, string>; file_url: string };
  stored?: boolean;
};

export async function uploadProcurementPdf(
  file: File,
  progress: PdfProgress,
  base: string = API,
): Promise<UploadedFile> {
  progress.init ??= await read<NonNullable<PdfProgress["init"]>>(
    `${base}/files/pdf`,
    "Не удалось начать загрузку PDF",
    { method: "POST", body: { original_name: file.name.slice(0, 200), size_bytes: file.size } },
  );
  if (!progress.stored) {
    await uploadToS3(progress.init.url, progress.init.fields, file, () => {}).done;
    progress.stored = true;
  }
  return {
    url: progress.init.file_url,
    thumbnail_url: null,
    kind: "pdf",
    original_name: file.name.slice(0, 200),
  };
}

/** Привязать загруженные файлы к проекту как общие; ответ — все общие файлы. */
export function attachProjectFiles(projectId: number, files: UploadedFile[]): Promise<ProjectFile[]> {
  return read(`${API}/projects/${projectId}/files`, "Не удалось сохранить файлы", {
    method: "POST",
    body: { files },
  });
}

// ---------------------------------------------------------------------------
// Обсуждение заявок (чат дизайнера и компании)
// ---------------------------------------------------------------------------

export type MessageSenderRole = "designer" | "company" | "system";

export type ProcurementMessage = {
  id: number;
  request_id: number;
  company_id: number;
  sender_role: MessageSenderRole;
  text: string;
  quote_text: string | null;
  quote_sender: string | null;
  read_at: string | null;
  created_at: string;
  /** Когда сообщение правили; `null` — не правили. */
  edited_at?: string | null;
  /** Фото и PDF сообщения; текст при них может быть пустым. */
  files?: OfferItemFile[];
};

/** Тело отправки: текст, вложения или и то и другое. Вложения загружены заранее. */
export type MessageInput = {
  text: string;
  quote_text?: string | null;
  quote_sender?: string | null;
  files?: UploadedFile[];
};

export type ProcurementThreadSummary = {
  request_id: number;
  company_id: number;
  company_name: string;
  company_logo_url: string | null;
  messages_count: number;
  unread_count: number;
  last_message_text: string;
  last_sender_role: MessageSenderRole;
  last_message_at: string;
};

export type ProcurementMessageList = {
  request_id: number;
  company_id: number;
  messages: ProcurementMessage[];
  unread_count: number;
  /** Есть сообщения старше первого в `messages`: догрузить по `before`. */
  has_more?: boolean;
  /** Сколько сообщений в ветке всего, а не на странице. */
  total?: number;
};

/**
 * Ветка обсуждения страницами: без `before` — последние сообщения (и отметка «прочитано»),
 * с `before` — старше этого id. Вся ветка разом росла без предела и перечитывалась на каждом
 * сигнале.
 */
export function threadQuery(before?: number): string {
  return before ? `?before_id=${before}` : "";
}

/**
 * Свежая страница поверх уже загруженного: старшие сообщения, догруженные листанием вверх,
 * остаются, всё от первой свежей и новее берётся из ответа (правки и новые сообщения).
 */
export function mergeLatest(loaded: ProcurementMessage[], latest: ProcurementMessage[]): ProcurementMessage[] {
  // Пустая свежая страница — пустая ветка: старше последнего сообщения ничего не бывает.
  if (latest.length === 0) return [];
  const from = latest[0].id;
  return [...loaded.filter((message) => message.id < from), ...latest];
}

/** Старшая страница перед загруженным, без повторов. */
export function prependOlder(loaded: ProcurementMessage[], older: ProcurementMessage[]): ProcurementMessage[] {
  const first = loaded[0]?.id ?? Infinity;
  return [...older.filter((message) => message.id < first), ...loaded];
}

export function loadProjectThreads(projectId: number): Promise<ProcurementThreadSummary[]> {
  return read(`${API}/projects/${projectId}/threads`, "Не удалось загрузить обсуждения");
}

export function loadRequestMessages(
  requestId: number,
  companyId: number,
  before?: number,
): Promise<ProcurementMessageList> {
  return read(
    `${API}/requests/${requestId}/messages/${companyId}${threadQuery(before)}`,
    "Не удалось загрузить сообщения",
  );
}

export function sendRequestMessage(
  requestId: number,
  companyId: number,
  body: MessageInput,
): Promise<ProcurementMessage> {
  return read(
    `${API}/requests/${requestId}/messages/${companyId}`,
    "Не удалось отправить сообщение",
    { method: "POST", body },
  );
}

/** Правка своего сообщения дизайнером. Только в открытой заявке (иначе 409). */
export function editRequestMessage(
  requestId: number,
  companyId: number,
  messageId: number,
  text: string,
): Promise<ProcurementMessage> {
  return read(
    `${API}/requests/${requestId}/messages/${companyId}/${messageId}`,
    "Не удалось изменить сообщение",
    { method: "PATCH", body: { text } },
  );
}
