/**
 * Импорт каталога — типы, правила статусов и запросы к api-server.
 *
 * Порт static/js/db-load.js, ровно той его части, которая не про DOM. В
 * оригинале один файл обслуживал две страницы: кабинет компании (`/catalog-import`)
 * и админский экран с гейтом выбора компании (`/admin/catalog-import`), а режим
 * различался глобальным флагом `window.__IMPORT_ADMIN__`. Здесь режима нет:
 * страница живёт внутри карточки компании, и `companyId` приходит из адреса —
 * то есть скоуп задан маршрутом, а не состоянием в окне.
 *
 * Клиентский модуль: `next/headers` сюда не импортируется, всё ходит через
 * `apiFetch` браузера.
 *
 * Правила статусов переписаны буква в букву. Они выглядят избыточными — восемь
 * синонимов «готово», три «отменено» — но это словарь ответов syncdb, накопленный
 * по факту; сузить его здесь значит начать врать про состояние чужой задачи.
 */

import type { IconName } from "@/components/icons/Icon";

import { apiFetch } from "./auth-client";
import { feedImporterName } from "./catalog-feeds";
import type { ImportScope } from "./catalog-import-scope";

/** Официальный XLSX-шаблон платформы. */
export const OFFICIAL_IMPORTER = "xlsx";

export const MAX_FILE_SIZE = 50 * 1024 * 1024;
export const ACTIVE_REFRESH_MS = 8000;
export const SELECTED_REFRESH_MS = 2500;

const READY_VALIDATE_STATUSES = new Set([
  "awaiting_apply",
  "validated",
  "valid",
  "ready",
  "done",
  "completed",
  "success",
  "finished",
]);
const TERMINAL_SUCCESS_STATUSES = new Set([
  "done",
  "done_with_warnings",
  "completed",
  "success",
  "finished",
]);
const FAILED_STATUSES = new Set(["failed", "error", "validation_failed"]);
const CANCELLED_STATUSES = new Set(["cancelled", "canceled"]);

// ─────────────────────────────────────────────────────────────
// Типы
// ─────────────────────────────────────────────────────────────

export type ProductIssue = { sku?: string | null; errors?: string[] };
/**
 * Категория поставщика, которую не с чем сопоставить.
 *
 * Сервер отдаёт `{raw, norm, count}`: путь как в выгрузке, нормализованный
 * ключ очереди и число товаров в нём. Остальные поля — формы старых импортов.
 */
export type CategoryIssue =
  | string
  | {
      raw?: string;
      norm?: string;
      count?: number;
      category?: string;
      name?: string;
      errors?: string[];
      error?: string;
    };

/**
 * Сводка задачи после нормализации.
 *
 * `deleted` и `toDelete` — разные вопросы, и путать их нельзя: первое — сколько
 * товаров реально удалено при применении (`summary.finalize.deleted_products`),
 * второе — сколько кандидатов насчитала проверка (`summary.preview.delete`).
 * `null` в любом из них означает «сервер не считал», а не ноль.
 */
export type ImportStats = {
  created: number;
  updated: number;
  deleted: number | null;
  toDelete: number | null;
  errors: number;
  totalRows: number | null;
  parsedRows: number | null;
  parseErrors: string[];
  /**
   * Те же ошибки, но построчно и с кодом (NEC-542).
   *
   * `parseErrors` — уже склеенные строки, и код в них потерян: сгруппировать
   * их обратно можно только по тексту, а одна беда бывает сформулирована
   * по-разному для товара и для варианта. Отчёт группирует по коду, ровно как
   * сервер, поэтому читает этот список, а не тот.
   */
  parseIssues: ParseIssueRow[];
  /** Список ограничен тысячей строк. Число причин при этом настоящее. */
  parseIssuesTruncated: boolean;
  /** Причины с числами, самая массовая первой. Сервер отдаёт их все. */
  parseReasons: ParseReasonRow[];
  /** Сколько строк только предупредили: товар записан. Не входит в `errors`. */
  warnings: number;
  productIssues: ProductIssue[];
  categoryIssues: CategoryIssue[];
  /**
   * Сколько ТОВАРОВ отложено до сопоставления категории (`skipped_pending_category`).
   *
   * Не входит в `errors`, и в этом вся ловушка: прогон, где все четыре товара
   * ждут полки, приходит с `errors: 0, created: 0, updated: 0`, и экран без
   * этого числа рапортовал «всё доехало» и «каталог не менялся». Товары при
   * этом прочитаны и появятся сами, как только компания скажет, куда их класть.
   */
  pendingCategory: number;
  /** Строки без категории вовсе: импорт их не записывает. */
  noCategory: number;
  /**
   * Сколько существующих товаров правда поменялось (`changed`).
   *
   * `updated` сервер отдаёт каждому уже бывшему товару, и «Обновлено: 1» над
   * файлом, загруженным второй раз без правок, было неправдой. `null` —
   * импорт, прошедший до этого поля: тогда показываем `updated`, как раньше.
   * Есть только после записи: до неё сервер не знает, что изменится.
   */
  changed: number | null;
  /** Кто останется черновиком и почему. `null` — импорт до этого поля. */
  drafts: ImportDrafts | null;
  /** Причина пропуска удаления (`finalize.skipped_reason`), если сработала защита. */
  finalizeSkippedReason: string | null;
  /** Названия фидов без сохранённых SKU (`finalize.blind_sources`). */
  finalizeBlindSources: string[];
};

/**
 * Черновики по итогу импорта (`stats.drafts`).
 *
 * До подтверждения — только новые товары: про существующие сервер ещё не
 * знает, опубликованы ли они.
 */
export type ImportDrafts = {
  /** Публиковать просили, но ссылок на фото нет. */
  noPhotos: number;
  /** В выгрузке отмечены как неопубликованные. */
  publishOff: number;
  /** Сколько из черновиков уже с категорией — только их видно во вкладке «Черновики». */
  categorized: number;
};

/** Одна не разобравшаяся строка: код, о чём речь, что случилось. */
export type ParseIssueRow = {
  code: string;
  subject: string;
  text: string;
  /**
   * Название и артикул товара, как их видит компания у себя.
   *
   * Пустые у старых импортов и там, где парсер их в момент отказа не знал:
   * строка, не разобравшаяся целиком, названия не имеет. `subject` остаётся
   * запасным — это внутренний идентификатор выгрузки.
   */
  sku?: string;
  name?: string;
  /**
   * Товар из-за этого НЕ попал в каталог.
   *
   * `false` — предупреждение: товар на витрине есть, просто без старой цены
   * или в укороченной категории. Отсутствует у импортов, прошедших до
   * разделения; такие считаем отказами, как считали раньше.
   */
  blocking?: boolean;
};

/** Причина отказа с числом и примерами. */
export type ParseReasonRow = {
  code: string;
  reason: string;
  count: number;
  samples: string[];
};

export type ImageTasks = {
  total?: number;
  uploaded?: number;
  failed?: number;
  remaining?: number;
  /** Ждут воркера и качаются прямо сейчас — по ним видно «фото в очереди». */
  pending?: number;
  running?: number;
};

/**
 * Почему фото не загрузились: причина словами, число и примеры ссылок.
 *
 * Приходит только в ответе по одной задаче и только когда упавшие фото есть.
 * Без него финальный экран писал «Всё прошло гладко» над счётчиком «Фото 0/3».
 */
export type ImageFailureRow = ParseReasonRow;

export type ImportJob = {
  job_id: string;
  company_id?: number | null;
  phase?: string | null;
  status?: string | null;
  step?: string | null;
  progress: number;
  queue_position?: number | null;
  source_filename?: string | null;
  /**
   * Лежит ли ещё исходный файл задачи.
   *
   * Задача месяцами стоит в «ждёт подтверждения», а файл под ней исчезает: том
   * пересоздали, каталог загрузок завели заново. По статусу это не отличить,
   * он про то, чем кончилась ПРОВЕРКА. Без этого поля пульт показывал кнопку
   * «Подтвердить», а 410 приходил уже после нажатия.
   *
   * `undefined` у старого ответа означает «не знаем», и считать это потерей
   * нельзя: экран тогда пугал бы каждую задачу.
   */
  file_available?: boolean;
  /**
   * Из какой ленты приехала задача. `null` — загрузка файлом.
   *
   * Читать вместо `source_filename` для подписи истории (NEC-543): у задачи,
   * скачавшей фид по ссылке, имя файла тоже заполнено — именем ВРЕМЕННОГО
   * файла (`getproductslist.json`), и компания видела служебные имена вместо
   * своих источников.
   */
  feed_source_id?: string | null;
  importer_slug?: string | null;
  created_at?: string | null;
  finished_at?: string | null;
  archived_at?: string | null;
  apply_job_id?: string | null;
  delete_missing?: boolean | null;
  error_text?: string | null;
  stats: ImportStats | null;
  image_tasks: ImageTasks | null;
  image_failures?: ImageFailureRow[] | null;
};

/**
 * Ошибка запроса с сохранённым HTTP-статусом.
 *
 * Статус нужен именно как число: по нему отличается «микросервис импорта лежит»
 * (5xx или связи не было вовсе) от «этой задачи нет» — на первое страница
 * показывает заглушку целиком, на второе одну строку ошибки.
 */
export class ImportRequestError extends Error {
  status: number | undefined;

  constructor(message: string, status?: number) {
    super(message);
    this.name = "ImportRequestError";
    this.status = status;
  }
}

/** Сетевой сбой статуса не несёт — считаем сервис недоступным, как в db-load.js. */
export function isServiceDownError(error: unknown): boolean {
  if (!error) return false;
  const status = (error as ImportRequestError).status;
  return status === undefined || status === 0 || status >= 500;
}

// ─────────────────────────────────────────────────────────────
// Нормализация
// ─────────────────────────────────────────────────────────────

function maybeJson(value: unknown): Record<string, unknown> | null {
  if (!value) return null;
  if (typeof value === "string") {
    try {
      return JSON.parse(value) as Record<string, unknown>;
    } catch {
      return null;
    }
  }
  if (typeof value !== "object") return null;
  return value as Record<string, unknown>;
}

function num(value: unknown, fallback = 0): number {
  const n = Number(value);
  return Number.isFinite(n) ? n : fallback;
}

export function clampProgress(value: unknown): number {
  const n = Number(value ?? 0);
  if (Number.isNaN(n)) return 0;
  return Math.max(0, Math.min(100, Math.round(n)));
}

function normalizeStats(raw: unknown): ImportStats | null {
  const parsed = maybeJson(raw);
  if (!parsed) return null;

  const finalize = maybeJson(parsed.finalize);
  const preview = maybeJson(parsed.preview);

  return {
    created: num(parsed.created ?? parsed.inserted ?? 0),
    updated: num(parsed.updated ?? 0),
    deleted:
      finalize && finalize.deleted_products != null
        ? num(finalize.deleted_products)
        : parsed.deleted != null
          ? num(parsed.deleted)
          : null,
    toDelete:
      preview && preview.delete != null
        ? num(preview.delete)
        : parsed.to_delete != null
          ? num(parsed.to_delete)
          : null,
    errors: Array.isArray(parsed.errors)
      ? parsed.errors.length
      : num(parsed.error_count ?? parsed.errors ?? 0),
    totalRows: parsed.total_rows != null ? num(parsed.total_rows) : null,
    parsedRows: parsed.parsed_rows != null ? num(parsed.parsed_rows) : null,
    parseErrors: Array.isArray(parsed.parse_errors)
      ? (parsed.parse_errors as string[])
      : [],
    parseIssues: Array.isArray(parsed.parse_issues)
      ? (parsed.parse_issues as ParseIssueRow[])
      : [],
    parseIssuesTruncated: Boolean(parsed.parse_issues_truncated),
    parseReasons: Array.isArray(parsed.parse_reasons)
      ? (parsed.parse_reasons as ParseReasonRow[])
      : [],
    warnings: num(parsed.warning_count ?? 0),
    productIssues: Array.isArray(parsed.product_issues)
      ? (parsed.product_issues as ProductIssue[])
      : [],
    categoryIssues: Array.isArray(parsed.category_issues)
      ? (parsed.category_issues as CategoryIssue[])
      : [],
    pendingCategory: num(parsed.skipped_pending_category ?? 0),
    noCategory: num(parsed.no_category ?? 0),
    changed: parsed.changed != null ? num(parsed.changed) : null,
    drafts: normalizeDrafts(parsed.drafts),
    finalizeSkippedReason:
      finalize && typeof finalize.skipped_reason === "string"
        ? finalize.skipped_reason
        : null,
    finalizeBlindSources:
      finalize && Array.isArray(finalize.blind_sources)
        ? finalize.blind_sources.filter((item): item is string => typeof item === "string")
        : [],
  };
}

function normalizeDrafts(raw: unknown): ImportDrafts | null {
  const drafts = maybeJson(raw);
  if (!drafts) return null;
  return {
    noPhotos: num(drafts.no_photos ?? 0),
    publishOff: num(drafts.publish_off ?? 0),
    categorized: num(drafts.categorized ?? 0),
  };
}

export function normalizeJob(raw: unknown): ImportJob {
  const job = (raw ?? {}) as Record<string, unknown>;
  return {
    ...(job as unknown as ImportJob),
    stats: normalizeStats(job.stats),
    image_tasks: maybeJson(job.image_tasks) as ImageTasks | null,
    image_failures: Array.isArray(job.image_failures)
      ? (job.image_failures as ImageFailureRow[])
      : null,
    progress: clampProgress(job.progress),
  };
}

// ─────────────────────────────────────────────────────────────
// Предикаты статусов
// ─────────────────────────────────────────────────────────────

const lower = (value: unknown) => String(value ?? "").toLowerCase();

export function isFailed(job: ImportJob): boolean {
  return FAILED_STATUSES.has(lower(job.status));
}

export function isCancelled(job: ImportJob): boolean {
  return CANCELLED_STATUSES.has(lower(job.status));
}

export function isImagesCancelled(job: ImportJob): boolean {
  return lower(job.status) === "images_cancelled";
}

export function isValidateReady(job: ImportJob): boolean {
  const status = lower(job.status);
  if (FAILED_STATUSES.has(status)) return false;
  if (CANCELLED_STATUSES.has(status)) return false;
  if (job.phase !== "validate") return false;
  if (READY_VALIDATE_STATUSES.has(status)) return true;
  return !!job.finished_at && clampProgress(job.progress) >= 100;
}

export function isTerminalSuccess(job: ImportJob): boolean {
  const status = lower(job.status);
  return (
    job.phase === "apply" &&
    (TERMINAL_SUCCESS_STATUSES.has(status) ||
      status === "images_cancelled" ||
      !!job.archived_at)
  );
}

/**
 * Задача кончилась — чем угодно, в том числе падением.
 *
 * `failed` сюда входит намеренно, и это не мелочь: без него упавший прогон
 * читался как «идёт сейчас» и не попадал в историю. Пока сервер такие задачи
 * вообще не отдавал, разницы не было видно; теперь отдаёт.
 *
 * «Кончилась» и «обновила каталог» — разные вопросы, и второй спрашивают у
 * `isTerminalSuccess`.
 */
export function isTerminal(job: ImportJob): boolean {
  const status = lower(job.status);
  return (
    TERMINAL_SUCCESS_STATUSES.has(status) ||
    status === "images_cancelled" ||
    CANCELLED_STATUSES.has(status) ||
    FAILED_STATUSES.has(status) ||
    !!job.archived_at
  );
}

export function isCatalogUpdating(job: ImportJob): boolean {
  const status = lower(job.status);
  const step = lower(job.step);
  return (
    job.phase === "apply" ||
    status === "apply" ||
    status === "applying" ||
    step === "apply" ||
    step === "applying"
  );
}

export function isFileChecking(job: ImportJob): boolean {
  const status = lower(job.status);
  const step = lower(job.step);
  return (
    job.phase === "validate" ||
    status === "validating" ||
    step === "validate" ||
    step === "validating"
  );
}

export function canApplyValidated(job: ImportJob): boolean {
  return (
    job.phase === "validate" && isValidateReady(job) && !isFailed(job) && !job.apply_job_id
  );
}

export function canDeleteQueued(job: ImportJob): boolean {
  return lower(job.status) === "queued";
}

/**
 * Отмена возможна для проверенного, но ещё не применённого файла и для идущего
 * обновления каталога. Очередь снимается через удаление задачи, загрузка фото —
 * отдельной ручкой; смешивать эти три кнопки нельзя, они делают разное.
 */
export function canCancelJob(job: ImportJob | null | undefined): boolean {
  if (!job || !job.job_id || job.apply_job_id) return false;
  const phase = lower(job.phase);
  const status = lower(job.status);
  if (phase === "validate" && status === "awaiting_apply") return true;
  if (phase === "apply" && status === "running") return true;
  return false;
}

export function hasWarnings(job: ImportJob): boolean {
  return !!job.stats && job.stats.errors > 0;
}

// ─────────────────────────────────────────────────────────────
// Подписи
// ─────────────────────────────────────────────────────────────

export type StatusMeta = { label: string; dot: string; bg: string; text: string };

export function statusMeta(job: ImportJob): StatusMeta {
  const status = lower(job.status);
  if (isFailed(job))
    return { label: "Ошибка", dot: "bg-rose-500", bg: "bg-rose-50", text: "text-rose-700" };
  if (isCancelled(job))
    return lower(job.phase) === "apply"
      ? { label: "Прервано", dot: "bg-amber-500", bg: "bg-amber-50", text: "text-amber-800" }
      : { label: "Отменено", dot: "bg-slate-400", bg: "bg-slate-100", text: "text-slate-700" };
  if (isImagesCancelled(job))
    return {
      label: "Фото не загружены",
      dot: "bg-slate-400",
      bg: "bg-slate-100",
      text: "text-slate-700",
    };
  if (isTerminalSuccess(job))
    return hasWarnings(job)
      ? {
          label: "Готово с замечаниями",
          dot: "bg-amber-500",
          bg: "bg-amber-50",
          text: "text-amber-800",
        }
      : {
          label: "Готово",
          dot: "bg-emerald-500",
          bg: "bg-emerald-50",
          text: "text-emerald-700",
        };
  if (canApplyValidated(job))
    return {
      label: "Можно обновить",
      dot: "bg-amber-500",
      bg: "bg-amber-50",
      text: "text-amber-800",
    };
  if (job.phase === "validate" && job.apply_job_id)
    return {
      label: "Уже запущено",
      dot: "bg-primary",
      bg: "bg-primary/10",
      text: "text-primary",
    };
  if (status.includes("image"))
    return {
      label: "Загружаем фото",
      dot: "bg-violet-500",
      bg: "bg-violet-50",
      text: "text-violet-700",
    };
  if (isCatalogUpdating(job))
    return {
      label: "Обновляем каталог",
      dot: "bg-primary",
      bg: "bg-primary/10",
      text: "text-primary",
    };
  if (status === "queued")
    return { label: "В очереди", dot: "bg-amber-500", bg: "bg-amber-50", text: "text-amber-800" };
  return {
    label: "Проверяем файл",
    dot: "bg-primary",
    bg: "bg-primary/10",
    text: "text-primary",
  };
}

export function statusLine(job: ImportJob): string {
  const status = lower(job.status);
  if (job.queue_position) return `В очереди. Номер: ${job.queue_position}`;
  if (isFailed(job)) return "Нужно исправить файл";
  if (isCancelled(job))
    return lower(job.phase) === "apply"
      ? "Прервано — каталог мог частично обновиться"
      : "Импорт отменён — каталог не изменился";
  if (isTerminalSuccess(job)) return "Готово";
  if (canApplyValidated(job)) return "Можно обновить каталог";
  if (job.phase === "validate" && job.apply_job_id) return "Обновление уже запущено";
  if (isCatalogUpdating(job)) {
    if (job.image_tasks && num(job.image_tasks.total) > 0) return "Загружаем фотографии";
    return "Обновляем каталог";
  }
  if (isFileChecking(job)) return "Проверяем файл";
  if (status === "queued") return "Ждёт своей очереди";
  return "В работе";
}

export function activePhaseText(job: ImportJob): string {
  if (canApplyValidated(job)) return "Готов к применению";
  if (canDeleteQueued(job)) return "Ждёт своей очереди";
  if (isCatalogUpdating(job)) {
    if (lower(job.step) === "finalizing") return "Завершаем — удаляем лишние товары";
    if (job.image_tasks && num(job.image_tasks.total) > 0) return "Загружаем фотографии";
    return "Обновляем каталог";
  }
  if (isFileChecking(job)) return "Проверяем товары и категории";
  if (isFailed(job)) return "Не удалось";
  return "В работе";
}

export function importerLabel(slug: string | null | undefined): string {
  if (!slug) return "Формат не указан";
  return slug === OFFICIAL_IMPORTER ? "Официальный шаблон" : `Файл поставщика: ${slug}`;
}

/**
 * Формат, которым компания может загрузить каталог.
 *
 * `upload_extensions` — то, что этот формат примет ИМЕННО файлом, и оно уже,
 * чем `extensions`: .json от Tilda парсер прочтёт, но фид на то и фид, что мы
 * ходим по ссылке сами. Пустой список означает «файлом этот формат не
 * грузится», и это не отсутствие данных, а ответ.
 *
 * Расширения приходят с сервера и во фронте не дублируются. Пока их тут не
 * было, мастер держал свой список, и тот разошёлся с сервером в обе стороны:
 * обещал XLS и CSV, которых приёмка не принимает, и не давал выбрать .txt,
 * который принимает.
 */
export type ImportFormat = {
  slug: string;
  extensions: string[];
  upload_extensions: string[];
  is_default: boolean;
};

/** Официальный шаблон: им подменяется список, когда сервер промолчал. */
export const OFFICIAL_FORMAT: ImportFormat = {
  slug: OFFICIAL_IMPORTER,
  extensions: [".xlsx"],
  upload_extensions: [".xlsx"],
  is_default: true,
};

/**
 * Расширения человеку: «XLSX», «YML или XML».
 *
 * Без ведущей точки: в подписи под кнопкой это название формата, а не маска
 * файла. «.XLSX до 50 МБ» читалось как обрывок строки. Точка нужна там, где
 * идёт сравнение с именем файла и в `accept`, — там берут сырой список.
 */
export function extensionsLabel(extensions: string[]): string {
  return extensions
    .map((ext) => ext.replace(/^\./, "").toUpperCase())
    .join(" или ");
}

export type ImporterPresentation = {
  icon: IconName;
  title: string;
  subtitle: string;
  description: string;
  accent: "primary" | "emerald";
  recommended: boolean;
  formats: string;
};

export function importerPresentation(format: ImportFormat): ImporterPresentation {
  const { slug } = format;
  // Что писать под кнопкой выбора файла, знает сам формат. Своей строки здесь
  // больше нет: она и была тем местом, где фронт расходился с сервером.
  const formats = format.upload_extensions.length
    ? `${extensionsLabel(format.upload_extensions)} до 50 МБ`
    : "Приезжает по ссылке, файлом не загружается";
  if (slug === OFFICIAL_IMPORTER) {
    return {
      icon: "verified",
      title: "Официальный шаблон",
      subtitle: "XLSX от платформы",
      description:
        "Стандартный файл — подходит для большинства компаний. Скачайте шаблон и заполните по образцу.",
      accent: "primary",
      recommended: true,
      formats,
    };
  }
  // Персональный формат зовётся своим именем из общего словаря, а не слагом:
  // «Настроен для «mtmltd»» компания не узнавала, «МТМ (текстовый прайс)»
  // узнаёт с первого взгляда. Словарь тот же, что подписывает источники.
  return {
    icon: "tune",
    title: feedImporterName(slug),
    subtitle: "Ваш формат",
    description:
      "Мы настроили разбор под вашу выгрузку. Загрузите файл как есть, без шаблона.",
    accent: "emerald",
    recommended: false,
    formats,
  };
}

/** Замечания проверки, сведённые в один список для показа. */
export type Issue = { title: string; lines: string[] };

export function collectIssues(stats: ImportStats | null): Issue[] {
  if (!stats) return [];
  const issues: Issue[] = [];
  stats.parseErrors.forEach((e) =>
    issues.push({ title: "Ошибка разбора файла", lines: [String(e)] }),
  );
  stats.productIssues.forEach((i) =>
    issues.push({
      title: i.sku ? `Артикул: ${i.sku}` : "Проблема товара",
      lines: Array.isArray(i.errors) ? i.errors : [String(i.errors ?? "Ошибка товара")],
    }),
  );
  stats.categoryIssues.forEach((i) => {
    if (typeof i === "string") {
      issues.push({ title: "Проблема категории", lines: [i] });
      return;
    }
    // Нынешняя форма — `{raw, count}`: без этой ветки строка выходила
    // безымянной «Проблемой категории» с «Ошибкой категории» внутри, то есть
    // сбоем, хотя это вопрос к компании, а не поломка.
    if (i.raw) {
      issues.push({
        title: `Категория «${i.raw}»`,
        lines: [
          `Товаров: ${formatNumber(num(i.count))}. Ждут, пока категорию свяжут с нашей.`,
        ],
      });
      return;
    }
    issues.push({
      title: i.category || i.name || "Проблема категории",
      lines: Array.isArray(i.errors) ? i.errors : [String(i.error ?? "Ошибка категории")],
    });
  });
  return issues;
}

/**
 * Человеческий текст вместо ответа сервера.
 *
 * Тексты syncdb приходят по-английски и рассчитаны на лог, а не на экран. Всё,
 * что не опознано, показывается как есть: выдумать понятную формулировку для
 * неизвестной ошибки нельзя, а спрятать её — значит оставить человека без
 * единственной подсказки.
 */
export function userErrorText(message: unknown): string {
  const text = String(message ?? "").trim();
  if (!text) return "";
  const low = text.toLowerCase();
  if (low.includes("unsupported") || low.includes("неподдерж"))
    return "Формат файла не подходит. Загрузите XLSX или TXT.";
  if (low.includes("too large")) return "Файл слишком большой. Максимальный размер — 50 МБ.";
  if (low.includes("unauthorized") || low.includes("401"))
    return "Нужно снова войти в аккаунт.";
  if (low.includes("forbidden") || low.includes("403"))
    return "У вас нет доступа к этому действию.";
  if (low.includes("expired"))
    return "Файл этой проверки больше не хранится. Загрузите его заново.";
  if (low.includes("not found") || low.includes("404"))
    return "Не удалось найти эту загрузку.";
  if (low.includes("api") || low.includes("server") || low.includes("500"))
    return "Сервис временно недоступен. Попробуйте позже.";
  return text;
}

export function formatNumber(value: unknown): string {
  return Number(value ?? 0).toLocaleString("ru-RU");
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("ru-RU", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function pluralize(n: number, forms: [string, string, string]): string {
  const mod10 = n % 10;
  const mod100 = n % 100;
  if (mod10 === 1 && mod100 !== 11) return forms[0];
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return forms[1];
  return forms[2];
}

// ─────────────────────────────────────────────────────────────
// Запросы
// ─────────────────────────────────────────────────────────────

/**
 * Общий разбор ответа: `null` от `apiFetch` — до сервера не дошли, и статуса у
 * такой неудачи нет. Именно этим отличается «сеть отвалилась» от «сервер сказал
 * нет», и `isServiceDownError` опирается на разницу.
 */
async function request<T>(path: string, init?: Parameters<typeof apiFetch>[1]): Promise<T> {
  const response = await apiFetch(path, init);
  if (!response) throw new ImportRequestError("Не удалось связаться с сервером.");
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    throw new ImportRequestError(
      userErrorText(body?.detail) || "Не удалось получить данные. Попробуйте ещё раз.",
      response.status,
    );
  }
  if (response.status === 204) return null as T;
  return (await response.json().catch(() => null)) as T;
}

/**
 * Какие парсеры доступны компании.
 *
 * Адреса два, и они не взаимозаменяемы. `/companies/{id}/importers` —
 * АДМИНСКИЙ: сессии компании он отвечает 403. Компанейский адрес идёт без id,
 * компанию берёт сессия. Экран кабинета, позвавший первый, молча остался бы с
 * одним официальным шаблоном — то есть компания с персональным парсером не
 * смогла бы загрузить свой файл и не узнала бы почему.
 */
export async function fetchImporters(
  companyId?: number | null,
): Promise<ImportFormat[]> {
  const data = await request<{ importers?: unknown }>(
    companyId == null
      ? `/api/import/companies/importers`
      : `/api/import/companies/${companyId}/importers`,
  );
  const formats = Array.isArray(data?.importers)
    ? (data.importers as ImportFormat[]).filter((item) => item && item.slug)
    : [];
  return formats.length ? formats : [OFFICIAL_FORMAT];
}

export async function fetchUploads(
  companyId: number,
  tab: "active" | "completed",
): Promise<ImportJob[]> {
  const data = await request<unknown>(
    `/api/import/uploads/${tab}?limit=100&offset=0&company_id=${companyId}`,
  );
  return Array.isArray(data) ? data.map(normalizeJob) : [];
}

export async function fetchJob(jobId: string): Promise<ImportJob> {
  return normalizeJob(await request(`/api/import/status/${encodeURIComponent(jobId)}`));
}

/**
 * Загрузка файла на проверку.
 *
 * Не через общий `request`: тело — `FormData`, а ошибку здесь нужно уметь
 * отличить от отмены (`AbortError`), которую вызывающий код гасит молча.
 *
 * `company_id` уезжает ТОЛЬКО из админки. Для сессии компании этого поля не
 * существует: api-server на любое `company_id` от компании отвечает 403
 * («валидировать импорт для выбранной компании» — админское право), а свою
 * компанию он и так знает по сессии. Мастер один на оба кабинета, и общий
 * `company_id` в форме означал бы, что компания не может загрузить файл вовсе.
 */
export async function uploadForValidation(
  scope: ImportScope,
  file: File,
  importerSlug: string,
  signal: AbortSignal,
): Promise<ImportJob> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("importer_slug", importerSlug);
  if (scope.pathCompanyId != null) {
    formData.append("company_id", String(scope.pathCompanyId));
  }

  const response = await apiFetch("/api/import/validate", {
    method: "POST",
    formData,
    signal,
  });
  if (!response) throw new ImportRequestError("Не удалось связаться с сервером.");
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    throw new ImportRequestError(
      userErrorText(body?.detail) || "Не удалось загрузить файл.",
      response.status,
    );
  }
  return normalizeJob(await response.json());
}

export async function applyJob(
  companyId: number,
  jobId: string,
  deleteMissing: boolean,
): Promise<ImportJob> {
  return normalizeJob(
    await request("/api/import/apply", {
      method: "POST",
      body: { job_id: jobId, no_delete: !deleteMissing, company_id: companyId },
    }),
  );
}

export async function deleteJob(jobId: string): Promise<void> {
  await request(`/api/import/jobs/${encodeURIComponent(jobId)}`, { method: "DELETE" });
}

export async function archiveJob(jobId: string): Promise<void> {
  await request(`/api/import/uploads/${encodeURIComponent(jobId)}/archive`, {
    method: "POST",
  });
}

export async function cancelJob(jobId: string): Promise<void> {
  await request(`/api/import/jobs/${encodeURIComponent(jobId)}/cancel`, { method: "POST" });
}

export async function cancelImages(jobId: string): Promise<Partial<ImportJob>> {
  return (await request(`/api/import/jobs/${encodeURIComponent(jobId)}/cancel-images`, {
    method: "POST",
  })) as Partial<ImportJob>;
}
