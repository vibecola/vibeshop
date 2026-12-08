/**
 * Источники каталога: ленты по ссылке и их состояние (NEC-544).
 *
 * Отдельный файл от `catalog-import.ts` не по размеру, а по сущности: там
 * ЗАДАЧА (один прогон импорта, живёт минуты), здесь ИСТОЧНИК (настройка
 * компании, живёт годами). Экран показывает и то и другое, но вопросы у них
 * разные: «что сейчас происходит» и «откуда мы вообще берём товары».
 *
 * Порт `services/frontend/static/js/catalog-feeds.js` (659 строк), но не
 * копия: дедлок опроса оттуда переписан, а не перенесён (см. `feedsRefreshMs`).
 */

import { authedFetch } from "@/lib/auth-client";
import type { ImportScope } from "@/lib/catalog-import-scope";
import { apiDetail, ImportApiError } from "@/lib/import-api";

/** Одна причина, по которой строки не разобрались, с числом и примерами. */
export type ParseReason = {
  /**
   * Код причины (NEC-548). Без него экран видит только текст и не может
   * предложить выход: «нет цены» чинит правило источника, «сломана строка» —
   * правка файла, и по человеческой формулировке их не различить.
   */
  code: string;
  reason: string;
  count: number;
  samples: string[];
};

export type FeedSource = {
  id: string;
  company_id: number;
  url: string;
  /** Ссылка как её ввели; `url` канонизирован для UNIQUE и запроса. */
  raw_url: string | null;
  title: string | null;
  importer_slug: string;
  interval_hours: number;
  enabled: boolean;
  delete_missing: boolean;
  /** Соглашения магазина (NEC-547). Пустой объект — самый частый случай. */
  rules: Record<string, unknown>;
  /**
   * Состояние источника со стороны сервера. Сейчас всегда `active`: колонка
   * осталась от снятых заявок на разбор, и ветки по ней на экранах нет.
   */
  state: string;
  last_sync_at: string | null;
  next_sync_at: string | null;
  last_sync_status: string | null;
  last_sync_error: string | null;
  last_job_id: string | null;
  /** Сколько строк последнего импорта ждут сопоставления категорий. */
  pending_category_count: number;
  parse_reasons: ParseReason[];
  created_at: string;
  updated_at: string;
};

/** Ленты компании. Адрес берётся из области: у админки он свой. */
export async function fetchFeeds(scope: ImportScope): Promise<FeedSource[]> {
  const response = await authedFetch(scope.feedsEndpoint);
  if (!response) throw new ImportApiError("Не удалось связаться с сервером.");
  if (!response.ok) {
    throw new ImportApiError(
      await apiDetail(response, "Не удалось получить источники."),
      response.status,
    );
  }
  const data = (await response.json().catch(() => null)) as { feeds?: unknown } | null;
  return Array.isArray(data?.feeds) ? (data.feeds as FeedSource[]) : [];
}

/**
 * Синхронизировать сейчас.
 *
 * 429 здесь не ошибка сети и не повод для красной плашки: у ручного запуска
 * кулдаун две минуты, и человек, нажавший дважды, должен прочитать «уже
 * запущено», а не «что-то пошло не так».
 */
export async function syncFeedNow(feedSourceId: string): Promise<FeedSource> {
  const response = await authedFetch(
    `/api/import/feeds/${encodeURIComponent(feedSourceId)}/sync`,
    { method: "POST" },
  );
  if (!response) throw new ImportApiError("Не удалось связаться с сервером.");
  if (!response.ok) {
    throw new ImportApiError(
      await apiDetail(response, "Не удалось запустить синхронизацию."),
      response.status,
    );
  }
  return (await response.json()) as FeedSource;
}

/**
 * Источник считается работающим прямо сейчас.
 *
 * `downloading` — планировщик качает выгрузку, задачи ещё нет. Раньше этот
 * отрезок статуса не имел вовсе, и скачивание на минуты выглядело тишиной.
 */
export function isSyncing(feed: FeedSource): boolean {
  return (
    feed.last_sync_status === "running" ||
    feed.last_sync_status === "queued" ||
    feed.last_sync_status === "downloading"
  );
}

/**
 * Как часто опрашивать список источников.
 *
 * Здесь исправлен дедлок из NEC-541. В `catalog-feeds.js` опрос стоял так:
 *
 *     setInterval(() => { if (state.feeds.some(isRunning)) loadFeeds(true); })
 *
 * то есть обновлялся только тогда, когда мы УЖЕ видим работу. Синхронизация,
 * начавшаяся между двумя опросами, не показывалась вовсе, а разбор Tilda в
 * проде занимает 400 мс — то есть не показывалась почти никогда. Компания
 * видела молчащий экран и заводила девять источников по одному на категорию.
 *
 * Поэтому опрос идёт ВСЕГДА, а видимая работа только учащает его.
 */
export function feedsRefreshMs(feeds: FeedSource[]): number {
  return feeds.some(isSyncing) ? 2000 : 15000;
}

/**
 * Человеческое имя парсера.
 *
 * Слаг видит только админ, компания — название формата. Покомпанийный форк
 * подписан своим именем: «Tilda» у него в скобках не для красоты, а чтобы
 * человек, читающий инструкцию по Tilda, узнал свой случай.
 */
const IMPORTER_NAMES: Record<string, string> = {
  tilda: "Tilda",
  sonandsova: "Сон и Сова (Tilda)",
  yml: "YML",
  xlsx: "Таблица Excel",
  legacy: "Таблица Excel (старый формат)",
  lighttech: "Lighttech (Excel)",
  mtmltd: "МТМ (текстовый прайс)",
  apphome_commerceml: "1С (CommerceML)",
};

export function feedImporterName(slug: string | null | undefined): string {
  if (!slug) return "Формат не определён";
  return IMPORTER_NAMES[slug] || slug;
}

/** Название источника для человека: своё, потом хост ссылки, потом формат. */
export function feedTitle(feed: FeedSource): string {
  if (feed.title?.trim()) return feed.title.trim();
  const raw = feed.raw_url || feed.url;
  try {
    return new URL(raw).hostname.replace(/^www\./, "");
  } catch {
    return feedImporterName(feed.importer_slug);
  }
}

/**
 * Расписание словами.
 *
 * `enabled: false` — это не «выключено навсегда», а разовый источник: фид
 * скачивается по кнопке. Так его и заводят, и «выключен» на экране читалось бы
 * как поломка.
 */
export function scheduleLabel(feed: FeedSource): string {
  if (!feed.enabled) return "Только по кнопке";
  const hours = feed.interval_hours;
  if (hours === 24) return "Раз в сутки";
  if (hours % 24 === 0) return `Раз в ${hours / 24} дн.`;
  return `Каждые ${hours} ч.`;
}

export type FeedDraft = {
  url: string;
  title?: string | null;
  interval_hours?: number;
  enabled?: boolean;
  delete_missing?: boolean;
};

/**
 * Завести источник.
 *
 * `importer_slug` не шлём намеренно: парсер определяет catalog-importer по
 * ссылке. Прислав его с фронта, мы превратили бы автодетект в явное
 * переопределение, и ссылка Tilda ушла бы в YML-парсер.
 */
export async function createFeed(
  scope: ImportScope,
  draft: FeedDraft,
): Promise<FeedSource> {
  const response = await authedFetch(scope.feedsEndpoint, {
    method: "POST",
    json: draft,
  });
  if (!response) throw new ImportApiError("Не удалось связаться с сервером.");
  if (!response.ok) {
    throw new ImportApiError(
      await apiDetail(response, "Не удалось добавить источник."),
      response.status,
    );
  }
  return (await response.json()) as FeedSource;
}

export async function updateFeed(
  feedSourceId: string,
  patch: Partial<FeedDraft>,
): Promise<FeedSource> {
  const response = await authedFetch(
    `/api/import/feeds/${encodeURIComponent(feedSourceId)}`,
    { method: "PATCH", json: patch },
  );
  if (!response) throw new ImportApiError("Не удалось связаться с сервером.");
  if (!response.ok) {
    throw new ImportApiError(
      await apiDetail(response, "Не удалось сохранить источник."),
      response.status,
    );
  }
  return (await response.json()) as FeedSource;
}

export async function deleteFeed(feedSourceId: string): Promise<void> {
  const response = await authedFetch(
    `/api/import/feeds/${encodeURIComponent(feedSourceId)}`,
    { method: "DELETE" },
  );
  if (!response) throw new ImportApiError("Не удалось связаться с сервером.");
  if (!response.ok && response.status !== 204) {
    throw new ImportApiError(
      await apiDetail(response, "Не удалось удалить источник."),
      response.status,
    );
  }
}
