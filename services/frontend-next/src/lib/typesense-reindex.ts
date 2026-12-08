/**
 * Пульт переиндексации Typesense — типы, названия коллекций и запросы.
 *
 * Переиндексация читает PostgreSQL и перекладывает содержимое в поисковый
 * индекс. Нужна она в двух случаях: в схему добавили поле (документы, лежащие
 * там сейчас, о нём не знают — так было с `share_url` у товаров), или индекс
 * разошёлся с базой и это надо исправить целиком, а не по одной записи.
 *
 * Работа идёт фоном, а не ответом на запрос. Товаров десятки тысяч, полная
 * пересборка занимает минуты, а nginx держит `/api/` с `proxy_read_timeout
 * 30s`: синхронный вызов вернул бы 504 в самый разгар работы, и экран показал
 * бы отказ поверх того, что на самом деле идёт. Поэтому запуск отвечает сразу,
 * а ход забирают опросом.
 *
 * Состояние живёт в памяти api-server (одна работа на процесс), поэтому
 * истории запусков здесь нет и быть не может: после перезапуска сервиса статус
 * снова `idle`. Экран отвечает на вопрос «идёт ли сейчас и докуда дошло».
 *
 * Клиентский модуль: `next/headers` сюда не импортируется.
 */

import { apiFetch } from "./auth-client";

/** Состояние одной коллекции внутри работы. */
export type ReindexCollectionProgress = {
  collection: string;
  status: "pending" | "running" | "done" | "failed";
  done: number;
  /**
   * Сколько документов всего. `null` — «ещё не считали»: выборка из PostgreSQL
   * делается один раз в начале коллекции. Ноль означал бы «индексировать
   * нечего», то есть другой факт, и на экране это разные строки.
   */
  total: number | null;
  indexed: number;
  errors: number;
  error: string | null;
};

/** Снимок фоновой работы. */
export type ReindexJobStatus = {
  status: "idle" | "running" | "done" | "failed";
  collections: ReindexCollectionProgress[];
  started_at: number | null;
  finished_at: number | null;
  started_by: string | null;
  total_indexed: number;
  total_errors: number;
};

/** Результат пересоздания одной коллекции. */
export type CollectionSetupResult = {
  collection: string;
  success: boolean;
  error: string | null;
};

export type SetupResponse = {
  results: CollectionSetupResult[];
  total_success: number;
  total_errors: number;
};

/**
 * Коллекции, которые умеет собирать `app/typesense/reindex.py`, в порядке
 * показа. Порядок не алфавитный: сверху то, за чем сюда приходят чаще всего.
 *
 * Список продублирован из `REINDEXABLE_COLLECTIONS` на сервере намеренно —
 * здесь у каждой коллекции есть ещё и русское название, которого у сервера
 * нет. Разойтись они могут ровно один раз: имя, которого сервер не знает,
 * вернётся отказом валидации сразу при запуске, а не молчанием.
 */
export const REINDEX_COLLECTIONS: { name: string; label: string; hint: string }[] = [
  { name: "products", label: "Товары", hint: "Карточки товаров: цены, остатки, категории" },
  { name: "catalog", label: "Каталог", hint: "Категории и комнаты" },
  { name: "companies", label: "Компании", hint: "Карточки компаний и их города" },
  { name: "specialists", label: "Специалисты", hint: "Мастера и дизайнеры" },
  { name: "projects", label: "Проекты", hint: "Портфолио и интерьеры" },
  { name: "video_posts", label: "Ролики", hint: "Видео компаний и специалистов" },
  { name: "articles", label: "Статьи", hint: "Материалы платформы" },
];

/** Название коллекции для человека. Неизвестное имя показываем как есть. */
export function collectionLabel(name: string): string {
  return REINDEX_COLLECTIONS.find((c) => c.name === name)?.label ?? name;
}

export class ReindexRequestError extends Error {
  status?: number;
  constructor(message: string, status?: number) {
    super(message);
    this.status = status;
  }
}

function detailText(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const first = detail[0] as { msg?: unknown } | undefined;
    if (first && typeof first.msg === "string") return first.msg;
  }
  return "";
}

async function request<T>(path: string, init?: Parameters<typeof apiFetch>[1]): Promise<T> {
  const response = await apiFetch(path, init);
  if (!response) throw new ReindexRequestError("Не удалось связаться с сервером.");
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    throw new ReindexRequestError(
      detailText(body?.detail) || "Не удалось выполнить запрос. Попробуйте ещё раз.",
      response.status,
    );
  }
  return (await response.json().catch(() => null)) as T;
}

/** Запустить переиндексацию выбранных коллекций. Отвечает сразу. */
export function startReindex(collections: string[]): Promise<ReindexJobStatus> {
  return request<ReindexJobStatus>("/api/admin/typesense/reindex/start", {
    method: "POST",
    body: { collections },
  });
}

/** Ход последней работы. */
export function fetchReindexStatus(): Promise<ReindexJobStatus> {
  return request<ReindexJobStatus>("/api/admin/typesense/reindex/status");
}

/**
 * Пересоздать коллекции: удалить и завести заново по схеме.
 *
 * Документы при этом пропадают все, поэтому следом обязательна
 * переиндексация. Экран говорит это словами и предлагает её сразу.
 */
export function setupCollections(collections: string[]): Promise<SetupResponse> {
  return request<SetupResponse>("/api/admin/typesense/setup-collections", {
    method: "POST",
    body: { collections },
  });
}

/** Часы и минуты отметки времени. `null` — работы ещё не было. */
export function timeLabel(epochSeconds: number | null): string {
  if (epochSeconds === null) return "";
  return new Date(epochSeconds * 1000).toLocaleTimeString("ru-RU", {
    hour: "2-digit",
    minute: "2-digit",
  });
}
