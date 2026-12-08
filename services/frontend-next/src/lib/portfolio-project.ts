/**
 * Редактор проекта портфолио: типы и запросы к api-server.
 *
 * Порт той части static/js/expert-project.js, которая ходит в сеть. Всё
 * остальное — состояние формы, порядок фотографий, снимок для «Отмены» —
 * живёт в компонентах и здесь не появляется намеренно: функция, которая и
 * запрашивает, и правит состояние, — это то, из-за чего в оригинале один
 * `renderPhotos()` перевешивал обработчики на всю сетку после каждого клика.
 *
 * Порядок сохранения диктует api-server, а не удобство: `ProjectCreate` не
 * принимает `is_published` вовсе — новый проект всегда черновик. Значит
 * опубликовать его можно только вторым запросом и только после того, как
 * фотографии доехали: публикация без фото запрещена и на экране, и на сервере.
 */

import type { IconName } from "@/components/icons";

import { apiFetch } from "./auth-client";
import {
  type ProjectObjectDetail,
  type ProjectObjectForm,
  type ProjectObjectPayload,
  emptyObjectForm,
  objectFormFromProject,
  sameObject,
} from "./project-object";
import { kept } from "./pending-delete";

export const MAX_PHOTOS = 20;
export const MAX_PHOTO_MB = 5;
export const MAX_PLANS = 20;
export const MAX_PLAN_MB = 50;

export const PHOTO_ACCEPT = "image/jpeg,image/png,image/webp";
export const PLAN_ACCEPT = "image/jpeg,image/png,image/webp,application/pdf";

/**
 * Файл читается целиком в момент выбора, и в форму идёт копия из памяти.
 *
 * Выбранный `File` — это ссылка на диск, а не байты: браузер читает его только
 * при отправке. Файл, который лежит в OneDrive или на Яндекс Диске «только в
 * облаке», или который сдвинули после выбора, Chrome прочитать не может и рвёт
 * загрузку сразу — в логе nginx это 499 с нулём байт, до api-server запрос не
 * доходит, а человек видел «Не удалось загрузить» после нажатия «Сохранить» и
 * писал в поддержку (тикет №18). Прочитав файл здесь, мы узнаём о беде в момент
 * выбора и можем сказать, что делать; а копия в памяти не зависит от диска, так
 * что и перемещение файла после выбора загрузку уже не сломает.
 *
 * `null` — файл прочитать не удалось.
 */
export async function readLocalCopy(file: File): Promise<File | null> {
  try {
    const bytes = await file.arrayBuffer();
    return new File([bytes], file.name, { type: file.type, lastModified: file.lastModified });
  } catch {
    return null;
  }
}

export function unreadableFilesMessage(names: string[]): string {
  const list = names.map((name) => `«${name}»`).join(", ");
  return names.length === 1
    ? `Файл ${list} не открывается. Возможно, он хранится только в облаке ` +
        "(OneDrive, Яндекс Диск). Скопируйте его в обычную папку на компьютере и выберите заново."
    : `Файлы ${list} не открываются. Возможно, они хранятся только в облаке ` +
        "(OneDrive, Яндекс Диск). Скопируйте их в обычную папку на компьютере и выберите заново.";
}

export type ProjectType =
  | "design_project"
  | "architectural_solution"
  | "landscape_project";

/**
 * Подписи к типам стояли парой «название плюс пояснение», и пояснение
 * пересказывало название: «Дизайн проект» — «Интерьерный дизайн»,
 * «Ландшафтный проект» — «Ландшафтный дизайн». Вторая строка занимала место и
 * не добавляла ничего: значок и название говорят всё сами.
 */
export const PROJECT_TYPES: {
  value: ProjectType;
  label: string;
  icon: IconName;
}[] = [
  { value: "design_project", label: "Дизайн проект", icon: "design_services" },
  { value: "architectural_solution", label: "Архитектурное решение", icon: "house" },
  { value: "landscape_project", label: "Ландшафтный проект", icon: "park" },
];

/** Тип из ответа сервера — с запасным вариантом: поле расширяемое. */
export function safeProjectType(value: unknown): ProjectType {
  return PROJECT_TYPES.some((type) => type.value === value)
    ? (value as ProjectType)
    : "design_project";
}

export type ProjectImage = {
  id: number;
  image_url: string;
  thumbnail_url: string;
  sort_order: number;
};

export type ProjectPlan = {
  id: number;
  file_url: string;
  thumbnail_url: string | null;
  file_name: string;
  content_type: string;
  sort_order: number;
};

export type ProjectAttribute = {
  type_id: number;
  type_name: string;
  value: string;
};

export type AttributeType = { id: number; name: string; sort_order: number };

/**
 * Строка товара в ответе проекта.
 *
 * Форма нестрогая намеренно: api-server отдаёт то вложенный `product`, то
 * плоские поля, и оригинал разбирал оба варианта. Приведение к карточке живёт в
 * `lib/interior-products.ts` — здесь только то, что действительно приходит.
 */
export type LinkedProductRow = {
  id?: number | string;
  product_id?: number | string;
  product?: Record<string, unknown>;
  name?: string;
  price?: number | null;
  thumbnail_url?: string;
  image_thumbnail?: string;
  image_url?: string;
  category_name?: string;
};

export type ProjectDetail = ProjectObjectDetail & {
  id: number;
  name: string;
  description: string | null;
  type: ProjectType | string;
  is_published: boolean;
  /**
   * Снята ли работа модератором. Ставит только админ; `false` прячет
   * опубликованную работу от людей (`project_is_public` в api-server).
   */
  is_active?: boolean;
  technologies: string[];
  attributes: ProjectAttribute[];
  images: ProjectImage[];
  /** Товары интерьера. У работы портфолио их не бывает: поле придёт пустым. */
  products?: LinkedProductRow[];
};

/** Что уходит в POST/PATCH проекта. `is_published` только в PATCH — см. шапку. */
export type ProjectPayload = Partial<ProjectObjectPayload> & {
  name: string;
  description: string | null;
  type: ProjectType;
  technologies: string[];
};

// ─── Ошибки ──────────────────────────────────────────────────────

/**
 * Текст ошибки из ответа FastAPI. `detail` бывает строкой и списком проверок
 * pydantic — второй случай без разбора превратился бы в «[object Object]».
 */
export function extractDetail(body: unknown, fallback: string): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail)) {
    const parts = detail
      .map((item) => (item as { msg?: string }).msg)
      .filter((msg): msg is string => !!msg);
    if (parts.length) return parts.join("; ");
  }
  return fallback;
}

async function fail(res: Response | null, fallback: string): Promise<never> {
  if (!res) throw new Error("Сервер не отвечает. Проверьте соединение.");
  const body = await res.json().catch(() => null);
  throw new Error(extractDetail(body, fallback));
}

// ─── Проект ──────────────────────────────────────────────────────

export async function fetchProject(projectId: number): Promise<ProjectDetail> {
  const res = await apiFetch(`/api/projects/me/${projectId}`);
  if (!res || !res.ok) return fail(res, "Не удалось загрузить проект");
  return (await res.json()) as ProjectDetail;
}

export async function fetchPlans(projectId: number): Promise<ProjectPlan[]> {
  const res = await apiFetch(`/api/projects/me/${projectId}/plans`);
  // Планировки не критичны для экрана: проект открывается и без них, а
  // молчание этой ручки не повод не дать человеку править название.
  if (!res || !res.ok) return [];
  const data = await res.json().catch(() => null);
  return Array.isArray(data) ? (data as ProjectPlan[]) : [];
}

export async function fetchAttributeTypes(): Promise<AttributeType[]> {
  const res = await apiFetch("/api/project-attribute-types/");
  if (!res || !res.ok) return [];
  const data = await res.json().catch(() => null);
  return Array.isArray(data) ? (data as AttributeType[]) : [];
}

/**
 * Создание. `isIdea` решает, в каком разделе кабинета работа окажется:
 * коллекция и ручка у портфолио и сборных интерьеров одни, различает их только
 * это поле, и поменять его потом нечем — PATCH его не принимает.
 */
export async function createProject(
  payload: ProjectPayload,
  isIdea = false,
): Promise<ProjectDetail> {
  const res = await apiFetch("/api/projects/me/", {
    method: "POST",
    body: isIdea ? { ...payload, is_idea: true } : payload,
  });
  if (!res || !res.ok) return fail(res, "Ошибка создания проекта");
  return (await res.json()) as ProjectDetail;
}

export async function updateProject(
  projectId: number,
  payload: Partial<ProjectPayload> & { is_published?: boolean },
): Promise<ProjectDetail> {
  const res = await apiFetch(`/api/projects/me/${projectId}`, {
    method: "PATCH",
    body: payload,
  });
  if (!res || !res.ok) return fail(res, "Ошибка сохранения");
  return (await res.json()) as ProjectDetail;
}

export async function deleteProject(projectId: number): Promise<void> {
  const res = await apiFetch(`/api/projects/me/${projectId}`, { method: "DELETE" });
  if (!res || !res.ok) return fail(res, "Не удалось удалить проект");
}

export async function saveAttributes(
  projectId: number,
  attributes: { type_id: number; value: string }[],
): Promise<void> {
  const res = await apiFetch(`/api/projects/me/${projectId}/attributes`, {
    method: "PUT",
    body: { attributes },
  });
  if (!res || !res.ok) return fail(res, "Не удалось сохранить характеристики");
}

// ─── Фотографии ──────────────────────────────────────────────────

/** Фото на сервере, ещё не привязанное к проекту. */
export type UploadedImage = { image_url: string; thumbnail_url: string };

/**
 * Фото грузится сразу, как его выбрали, — до сохранения и даже до того, как
 * проект появился в базе: сервер обрабатывает файл, кладёт его в бакет и
 * отдаёт адреса, ничего не записывая. К проекту их привязывает
 * `attachImages` при сохранении. Так ошибка загрузки видна на плитке сразу, а
 * не после «Опубликовать», и сохранение не ждёт двадцать файлов подряд.
 */
export async function uploadImageFile(file: File): Promise<UploadedImage> {
  const formData = new FormData();
  formData.append("file", file);
  const res = await apiFetch("/api/projects/me/images/upload", {
    method: "POST",
    formData,
  });
  if (!res || !res.ok) return fail(res, `Не удалось загрузить «${file.name}»`);
  return (await res.json()) as UploadedImage;
}

/** Привязка загруженных фото к проекту: встают в конец, в этом порядке. */
export async function attachImages(
  projectId: number,
  images: UploadedImage[],
): Promise<ProjectImage[]> {
  const res = await apiFetch(`/api/projects/me/${projectId}/images`, {
    method: "POST",
    body: { images },
  });
  if (!res || !res.ok) return fail(res, "Не удалось сохранить фото");
  return (await res.json()) as ProjectImage[];
}

export async function deleteImage(projectId: number, imageId: number): Promise<void> {
  const res = await apiFetch(`/api/projects/me/${projectId}/images/${imageId}`, {
    method: "DELETE",
  });
  if (!res || !res.ok) return fail(res, "Не удалось удалить фото");
}

export async function reorderImages(
  projectId: number,
  images: { id: number; sort_order: number }[],
): Promise<void> {
  await apiFetch(`/api/projects/me/${projectId}/images/order`, {
    method: "PUT",
    body: { images },
  });
}

/**
 * Поворот считает сервер, а не браузер, и это не мелочь: развернуть картинку
 * на клиенте значит перекодировать её и потерять качество на каждом повороте.
 */
export async function rotateImage(
  projectId: number,
  imageId: number,
  degrees: number,
): Promise<ProjectImage | null> {
  const res = await apiFetch(`/api/projects/me/${projectId}/images/${imageId}/rotate`, {
    method: "POST",
    body: { degrees },
  });
  if (!res || !res.ok) return null;
  return (await res.json()) as ProjectImage;
}

// ─── Планировки ──────────────────────────────────────────────────

/** Планировка на сервере, ещё не привязанная к проекту. У PDF превью нет. */
export type UploadedPlan = {
  file_url: string;
  thumbnail_url: string | null;
  file_name: string;
  content_type: string;
};

/**
 * Планировка грузится сразу при выборе, как фото (`uploadImageFile`): сервер
 * кладёт файл в бакет и отдаёт адреса, ничего не записывая. К проекту их
 * привязывает `attachPlans` при сохранении.
 */
export async function uploadPlanFile(file: File): Promise<UploadedPlan> {
  const formData = new FormData();
  formData.append("file", file);
  const res = await apiFetch("/api/projects/me/plans/upload", {
    method: "POST",
    formData,
  });
  if (!res || !res.ok) return fail(res, `Не удалось загрузить «${file.name}»`);
  return (await res.json()) as UploadedPlan;
}

/** Привязка загруженных планировок к проекту: встают в конец, в этом порядке. */
export async function attachPlans(
  projectId: number,
  plans: UploadedPlan[],
): Promise<ProjectPlan[]> {
  const res = await apiFetch(`/api/projects/me/${projectId}/plans`, {
    method: "POST",
    body: { plans },
  });
  if (!res || !res.ok) return fail(res, "Не удалось сохранить планировки");
  return (await res.json()) as ProjectPlan[];
}

export async function deletePlan(projectId: number, planId: number): Promise<void> {
  const res = await apiFetch(`/api/projects/me/${projectId}/plans/${planId}`, {
    method: "DELETE",
  });
  if (!res || !res.ok) return fail(res, "Не удалось удалить файл");
}

export async function reorderPlans(
  projectId: number,
  plans: { id: number; sort_order: number }[],
): Promise<void> {
  await apiFetch(`/api/projects/me/${projectId}/plans/order`, {
    method: "PUT",
    body: { plans },
  });
}

// ─── Состояние формы ─────────────────────────────────────────────

/**
 * Фото в форме: либо уже в проекте (`id`), либо новый файл (`file`). У нового
 * файла, пока он грузится, стоит `uploading`; загрузился — `uploaded` с
 * адресами для привязки при сохранении; не загрузился — `uploadError`.
 */
export type EditorPhoto = {
  id?: number;
  url: string;
  file?: File;
  uploading?: boolean;
  uploaded?: UploadedImage;
  uploadError?: string;
  /** Накопленный поворот в градусах; уезжает на сервер при сохранении. */
  rotation: number;
  /** Помечено к удалению: серое в форме до сохранения (`lib/pending-delete`). */
  deleted?: boolean;
};

export type EditorPlan = {
  id?: number;
  /** Превью: у PDF его нет. */
  url: string | null;
  /** Адрес самого файла — только у уже привязанного. */
  fileUrl?: string;
  /**
   * Новый файл. Пока он грузится, стоит `uploading`; загрузился —
   * `uploaded` с адресами для привязки при сохранении; нет — `uploadError`.
   */
  file?: File;
  uploading?: boolean;
  uploaded?: UploadedPlan;
  uploadError?: string;
  isPdf: boolean;
  fileName: string;
  deleted?: boolean;
};

/** Новый файл формы, который грузится при выборе: фото или планировка. */
type Uploadable = { file?: File; uploading?: boolean; uploaded?: unknown; deleted?: boolean };

/**
 * Можно ли сохранять: `uploading` — файлы ещё едут, `failed` — какой-то не
 * доехал и ждёт «Повторить» или удаления, `null` — всё на сервере. Помеченное
 * к удалению не считается: его не привязывают вовсе.
 */
export function unfinishedUploads(items: Uploadable[]): "uploading" | "failed" | null {
  const live = kept(items);
  if (live.some((item) => item.uploading)) return "uploading";
  if (live.some((item) => item.file && !item.uploaded)) return "failed";
  return null;
}

/**
 * Одновременных загрузок: двадцать файлов разом забили бы канал человека, а
 * сервер всё равно обрабатывает не больше четырёх (`_IMAGE_SEM` в clients/s3).
 */
const UPLOAD_CONCURRENCY = 3;

/**
 * Привязать при сохранении фото, которые уже на сервере (загрузились при
 * выборе): одним запросом, порядок и поворот применяются потом по `id`.
 * `attach` — ручка кабинета или админки. Возвращает список, где новые фото
 * заменены записями сервера; blob-превью отзываются.
 */
export async function attachUploadedPhotos(
  photos: EditorPhoto[],
  attach: (images: UploadedImage[]) => Promise<ProjectImage[]>,
): Promise<EditorPhoto[]> {
  const pending = photos.filter((photo) => photo.file && photo.uploaded);
  if (!pending.length) return photos;

  const images = await attach(pending.map((photo) => photo.uploaded as UploadedImage));
  const attached = new Map<File, EditorPhoto>();
  pending.forEach((photo, index) => {
    const image = images[index];
    attached.set(photo.file as File, {
      id: image.id,
      url: image.thumbnail_url || image.image_url,
      rotation: photo.rotation,
    });
    if (photo.url.startsWith("blob:")) URL.revokeObjectURL(photo.url);
  });
  return photos.map((photo) => (photo.file ? (attached.get(photo.file) ?? photo) : photo));
}

/** То же для планировок: порядок потом выставляется по `id`. */
export async function attachUploadedPlans(
  plans: EditorPlan[],
  attach: (plans: UploadedPlan[]) => Promise<ProjectPlan[]>,
): Promise<EditorPlan[]> {
  const pending = plans.filter((plan) => plan.file && plan.uploaded);
  if (!pending.length) return plans;

  const saved = await attach(pending.map((plan) => plan.uploaded as UploadedPlan));
  const attached = new Map<File, EditorPlan>();
  pending.forEach((plan, index) => {
    attached.set(plan.file as File, planFromServer(saved[index]));
    if (plan.url?.startsWith("blob:")) URL.revokeObjectURL(plan.url);
  });
  return plans.map((plan) => (plan.file ? (attached.get(plan.file) ?? plan) : plan));
}

/** Прогнать файлы через `upload` не больше чем по `UPLOAD_CONCURRENCY` разом. */
export async function uploadQueued(files: File[], upload: (file: File) => Promise<void>) {
  const queue = [...files];
  const worker = async () => {
    for (let file = queue.shift(); file; file = queue.shift()) await upload(file);
  };
  await Promise.all(Array.from({ length: Math.min(UPLOAD_CONCURRENCY, queue.length) }, worker));
}

export type ProjectForm = {
  name: string;
  description: string;
  type: ProjectType;
  isPublished: boolean;
  technologies: string[];
  /** type_id → значение. Пустое значение при сохранении отбрасывается. */
  attributes: Record<number, string>;
  activeAttributeIds: number[];
  /** Сведения об объекте; уходят только из редактора с `sections.object`. */
  object: ProjectObjectForm;
};

export function planFromServer(plan: ProjectPlan): EditorPlan {
  const isPdf = plan.content_type === "application/pdf";
  return {
    id: plan.id,
    url: isPdf ? null : (plan.thumbnail_url ?? plan.file_url),
    fileUrl: plan.file_url,
    isPdf,
    fileName: plan.file_name,
  };
}

export function photoFromServer(image: ProjectImage): EditorPhoto {
  return { id: image.id, url: image.thumbnail_url || image.image_url, rotation: 0 };
}

export function formFromProject(project: ProjectDetail): ProjectForm {
  const attributes: Record<number, string> = {};
  for (const attr of project.attributes ?? []) attributes[attr.type_id] = attr.value;
  return {
    name: project.name ?? "",
    description: project.description ?? "",
    type: safeProjectType(project.type),
    isPublished: !!project.is_published,
    technologies: [...(project.technologies ?? [])],
    attributes,
    activeAttributeIds: (project.attributes ?? []).map((attr) => attr.type_id),
    object: objectFormFromProject(project),
  };
}

export function emptyForm(): ProjectForm {
  return {
    name: "",
    description: "",
    // Новый проект открывается с включённой публикацией — так же, как в
    // оригинале: человек пришёл показать работу, а не спрятать её.
    type: "design_project",
    isPublished: true,
    technologies: [],
    attributes: {},
    activeAttributeIds: [],
    object: emptyObjectForm(),
  };
}

/**
 * Сравнение форм для «есть несохранённые изменения».
 *
 * Именно сравнение снимков, а не флаг `dirty`: флаг расходится с правдой в тот
 * момент, когда человек отменил правку руками — вернул прежнее название, а
 * кнопка «Сохранить» осталась активной.
 */
export function sameForm(a: ProjectForm, b: ProjectForm): boolean {
  if (a.name.trim() !== b.name.trim()) return false;
  if (a.description.trim() !== b.description.trim()) return false;
  if (a.type !== b.type) return false;
  if (a.isPublished !== b.isPublished) return false;
  if (!sameStrings(a.technologies, b.technologies)) return false;
  if (!sameObject(a.object, b.object)) return false;

  const idsA = [...a.activeAttributeIds].sort((x, y) => x - y);
  const idsB = [...b.activeAttributeIds].sort((x, y) => x - y);
  if (idsA.length !== idsB.length || !idsA.every((id, i) => id === idsB[i])) return false;
  return idsA.every((id) => (a.attributes[id] ?? "").trim() === (b.attributes[id] ?? "").trim());
}

/** Технологии — множество, а не список: порядок ввода ничего не значит. */
function sameStrings(a: string[], b: string[]): boolean {
  if (a.length !== b.length) return false;
  const left = [...a].sort();
  const right = [...b].sort();
  return left.every((value, i) => value === right[i]);
}

/**
 * Сравниваются только живые элементы: помеченное к удалению сохранённое фото
 * из них выпадает (это изменение), а добавленный и тут же удалённый файл —
 * нет (изменения нет).
 */
export function samePhotos(allA: EditorPhoto[], allB: EditorPhoto[]): boolean {
  const a = kept(allA);
  const b = kept(allB);
  if (a.length !== b.length) return false;
  return a.every((photo, i) => {
    const other = b[i];
    if (photo.id !== other.id) return false;
    if (photo.file !== other.file) return false;
    return normalizeDegrees(photo.rotation) === normalizeDegrees(other.rotation);
  });
}

export function samePlans(allA: EditorPlan[], allB: EditorPlan[]): boolean {
  const a = kept(allA);
  const b = kept(allB);
  if (a.length !== b.length) return false;
  return a.every((plan, i) => plan.id === b[i].id && plan.file === b[i].file);
}

export function normalizeDegrees(degrees: number): number {
  return ((degrees % 360) + 360) % 360;
}
