/**
 * Ролики кабинета: выдача из Typesense, загрузка в S3 и правки через api-server.
 *
 * Порт логики static/js/cabinet-videos.js. Списочной ручки у видео нет и не
 * будет — как у товаров, специалистов и проектов: перечисление идёт через
 * Typesense по временному ключу автора (`/api/search/key/video-author`), в
 * подпись которого зашит фильтр `author_type` + `author_id`. Поэтому страница
 * не выбирает, чьи ролики показать, и подменить автора с фронта нечем.
 *
 * Документ индекса — это и есть модель карточки: кроме заголовка в нём лежат
 * стадия транскода, флаги публикации, прогресс, размеры кадра и текст ошибки.
 * api-server кладёт их туда на каждом переходе.
 */

import { apiFetch } from "./auth-client";
import {
  typesenseMultiSearch,
  type SearchParams,
  type SearchResult,
} from "./typesense";

const API = "/api/video-posts";
const COLLECTION = "video_posts";
const SCOPE = "video-author" as const;

/** Сколько плиток в порции ленты — та же порция, что у товаров. */
export const PAGE_SIZE = 24;

/**
 * Стадии транскода. Пока ролик в одной из первых трёх, список имеет смысл
 * перечитывать: состояние меняет не человек, а воркер.
 */
export const IN_FLIGHT: ReadonlySet<string> = new Set([
  "pending_upload",
  "queued",
  "processing",
]);

/** Как часто перечитывать список, пока хоть один ролик обрабатывается. */
export const POLL_INTERVAL = 5000;

/**
 * Фора на синхронизацию индекса.
 *
 * api-server пишет в Typesense fire-and-forget, так что сразу после PATCH
 * оттуда приезжает ещё старый документ. Карточку правим оптимистично, а список
 * перечитываем с этой задержкой.
 */
export const SYNC_LAG = 900;

export type VideoStatus =
  | "pending_upload"
  | "queued"
  | "processing"
  | "ready"
  | "failed";

/** Ролик глазами кабинета. `status` может отсутствовать — см. `badgeFor`. */
export type VideoDoc = {
  id: number;
  title: string | null;
  description: string | null;
  status: VideoStatus | null;
  is_verified: boolean;
  is_active: boolean;
  duration_seconds: number | null;
  poster_url: string | null;
  share_url: string | null;
  error_message: string | null;
  progress_percent: number | null;
  /** Пропорции готового рендишна: у роликов до миграции 152 их нет. */
  width: number | null;
  height: number | null;
  created_at: string | null;
};

/**
 * Вкладки.
 *
 * Пять состояний, а не «опубликовано / нет», и это не дробление ради дробления:
 * распоряжаются ими разные стороны. `is_verified` ставит модератор,
 * `is_active` — автор, `status` — воркер. Слить «ещё смотрят» со «я сам
 * выключил» значит сказать автору, что ролик отклонили, когда он сам его убрал.
 *
 * Пять фильтров делят множество без пересечений и без остатка: готовые ролики
 * расходятся по live/moderation/hidden, неготовые — по pending/failed. Отсюда
 * же берётся проверка чисел: их сумма обязана сойтись с «Все».
 */
export type VideoFilter =
  | "all"
  | "live"
  | "moderation"
  | "hidden"
  | "pending"
  | "failed";

const FILTER_EXPR: Record<Exclude<VideoFilter, "all">, string> = {
  live: "status:=ready && is_active:=true && is_verified:=true",
  moderation: "status:=ready && is_active:=true && is_verified:=false",
  hidden: "status:=ready && is_active:=false",
  pending: "status:[pending_upload,queued,processing]",
  failed: "status:=failed",
};

export const FILTER_LABELS: Record<VideoFilter, string> = {
  all: "Все",
  live: "В ленте",
  moderation: "На модерации",
  hidden: "Скрытые",
  pending: "Обработка",
  failed: "Ошибка",
};

/**
 * Порядок вкладок на экране.
 *
 * «Обработка» и «Ошибка» — состояния временные, и вкладка под них рисуется
 * только когда в ней что-то есть: постоянно висящая пустая «Ошибка» читается
 * как обещание, что ошибки тут обычное дело. Первые четыре стоят всегда, иначе
 * ряд перестраивался бы под каждым запросом в поиске.
 */
export const FILTER_ORDER: VideoFilter[] = [
  "all",
  "live",
  "moderation",
  "hidden",
  "pending",
  "failed",
];

export const ALWAYS_SHOWN: VideoFilter[] = ["all", "live", "moderation", "hidden"];

export type VideoCounts = Record<VideoFilter, number>;

export type VideosQuery = {
  page: number;
  search: string;
  filter: VideoFilter;
  sort: "newest" | "oldest";
};

export const EMPTY_QUERY: VideosQuery = {
  page: 1,
  search: "",
  filter: "all",
  sort: "newest",
};

export type VideosPage = {
  videos: VideoDoc[];
  found: number;
  /**
   * Числа у вкладок. `null` — спросили и не посчиталось, вкладки тогда без
   * чисел; `undefined` — не спрашивали (дозагрузка ленты), и прежние числа
   * остаются на месте. Нарисованный ноль читается как ответ.
   */
  counts?: VideoCounts | null;
};

/**
 * Документ коллекции `video_posts` как он приходит из Typesense.
 *
 * Экспортируется ради очереди модерации: она читает ту же коллекцию другим
 * ключом и дописывает к карточке автора, а поля самого ролика у неё те же.
 * Второе описание этих полей означало бы, что однажды один экран узнает про
 * новое поле, а другой нет.
 */
export type VideoRawDoc = {
  id: string | number;
  title?: string;
  description?: string;
  status?: string;
  is_verified?: boolean;
  is_active?: boolean;
  duration_seconds?: number;
  poster_url?: string;
  share_url?: string;
  error_message?: string;
  progress_percent?: number;
  width?: number;
  height?: number;
  created_at?: number;
};

/**
 * Документ индекса — в карточку.
 *
 * `id` приходит строкой: иначе Typesense не умеет. `created_at` лежит в
 * секундах, а не миллисекундах. Отсутствующий `status` намеренно превращается
 * в `null`, а не в какое-нибудь правдоподобное значение: поля кабинета
 * добавлены в схему позже, и всё, что проиндексировано до этого, приходит без
 * них — «В очереди» у давно готового ролика было бы правдоподобной ложью.
 */
export function docToVideo(doc: VideoRawDoc): VideoDoc {
  const status = doc.status as VideoStatus | undefined;
  return {
    id: Number(doc.id),
    title: doc.title || null,
    description: doc.description || null,
    status: status ?? null,
    is_verified: !!doc.is_verified,
    is_active: !!doc.is_active,
    duration_seconds: doc.duration_seconds ?? null,
    poster_url: doc.poster_url || null,
    share_url: doc.share_url || null,
    error_message: doc.error_message || null,
    progress_percent: doc.progress_percent ?? null,
    width: doc.width ?? null,
    height: doc.height ?? null,
    created_at: doc.created_at ? new Date(doc.created_at * 1000).toISOString() : null,
  };
}

function baseSearch(query: VideosQuery): SearchParams {
  return {
    collection: COLLECTION,
    q: query.search || "*",
    query_by: "title,description",
    query_by_weights: "3,1",
  };
}

/**
 * Выдача и числа вкладок — одним походом в Typesense.
 *
 * Числа нельзя вывести из фасетов основного ответа, как это сделано у товаров:
 * там вкладка — одно поле `is_published`, а здесь каждая вкладка это сочетание
 * трёх полей, и фасет о сочетаниях ничего не знает. Пять отдельных счётчиков
 * ушли бы пятью запросами на каждый символ в поиске, поэтому пакетная ручка:
 * первый поиск — сама выдача, дальше по счётчику на вкладку.
 *
 * Счётчики считаются по тому же `q`, но БЕЗ фильтра вкладки: число рядом со
 * «Скрытыми» обязано отвечать на «сколько их всего», а не «сколько их на
 * открытой вкладке».
 */
export async function searchMyVideos(
  query: VideosQuery,
  options: { withCounts?: boolean } = {},
): Promise<VideosPage> {
  const wantCounts = options.withCounts ?? true;
  const filters = FILTER_ORDER.filter((name) => name !== "all") as Exclude<
    VideoFilter,
    "all"
  >[];

  const main: SearchParams = {
    ...baseSearch(query),
    sort_by: `created_at:${query.sort === "newest" ? "desc" : "asc"}`,
    per_page: PAGE_SIZE,
    page: query.page,
    ...(query.filter === "all" ? {} : { filter_by: FILTER_EXPR[query.filter] }),
  };

  // `per_page: 1` и один возвращаемый столбец: счётчику нужно только `found`,
  // а нулевую страницу Typesense принимает не во всех версиях. Та же пара, что
  // у счётчиков вкладок в `products.ts`.
  const counter: SearchParams = { ...baseSearch(query), per_page: 1, include_fields: "id" };
  const searches: SearchParams[] = [main];
  if (wantCounts) {
    searches.push(counter);
    for (const name of filters) {
      searches.push({ ...counter, filter_by: FILTER_EXPR[name] });
    }
  }

  const results = await typesenseMultiSearch<VideoRawDoc>(searches, SCOPE);
  const feed = results[0];
  if (!feed) throw new Error("Пустой ответ поиска");
  if (feed.error) throw new Error(feed.error);

  return {
    videos: (feed.hits ?? []).map((hit) => docToVideo(hit.document)),
    found: feed.found ?? 0,
    counts: wantCounts ? readCounts(results.slice(1), filters) : undefined,
  };
}

/**
 * Числа вкладок из хвоста пакета.
 *
 * Одна упавшая проверка обнуляет весь набор: половина чисел на экране рядом с
 * другой половиной прочерков читается не как «часть не посчиталась», а как
 * «там ноль».
 */
function readCounts(
  tail: SearchResult<VideoRawDoc>[],
  filters: Exclude<VideoFilter, "all">[],
): VideoCounts | null {
  if (tail.length !== filters.length + 1) return null;
  if (tail.some((result) => result.error || typeof result.found !== "number")) {
    return null;
  }
  const counts = { all: tail[0].found as number } as VideoCounts;
  filters.forEach((name, index) => {
    counts[name] = tail[index + 1].found as number;
  });
  return counts;
}

// ── Состояние публикации ───────────────────────────────────────

export type PublicationState = "not_ready" | "hidden" | "moderation" | "published";

/**
 * Видно ли ролик людям и, если нет, по чьей воле.
 *
 * Флага два, и распоряжается ими не один человек: `is_verified` ставит
 * модератор, `is_active` — автор. Неизвестный статус (устаревший документ)
 * попадает в `not_ready`: пока не понятно, в каком состоянии ролик, состояние
 * публикации показывать нельзя.
 */
export function publicationState(video: VideoDoc): PublicationState {
  if (video.status !== "ready") return "not_ready";
  if (!video.is_active) return "hidden";
  return video.is_verified ? "published" : "moderation";
}

export type Badge = { label: string; tone: string; icon: string };

/**
 * Одна плашка на карточке вместо двух.
 *
 * Раньше их было две — стадия транскода и состояние публикации, — и на готовом
 * ролике они стояли рядом, повторяя друг друга: «Готово» плюс «На модерации».
 * «Готово» при этом значило «файл обработан», а читалось как «всё в порядке,
 * ролик в ленте». Плашка отвечает ровно на один вопрос: видно ли ролик людям, и
 * если нет, то чего он ждёт.
 */
export function badgeFor(video: VideoDoc): Badge {
  if (video.status === null) {
    // Не статус, а устаревший документ: подставить сюда осмысленное значение
    // значит соврать правдоподобно.
    return {
      label: "Нужен реиндекс",
      tone: "bg-gray-100 text-gray-600",
      icon: "sync_problem",
    };
  }
  switch (video.status) {
    case "failed":
      return { label: "Ошибка", tone: "bg-red-50 text-red-700", icon: "error" };
    case "pending_upload":
      return {
        label: "Ожидает файл",
        tone: "bg-gray-100 text-gray-600",
        icon: "schedule",
      };
    case "queued":
      return {
        label: "В очереди",
        tone: "bg-blue-50 text-blue-700",
        icon: "hourglass_empty",
      };
    case "processing":
      return { label: "Обработка", tone: "bg-blue-50 text-blue-700", icon: "autorenew" };
    case "ready":
      break;
  }
  if (!video.is_active) {
    return {
      label: "Скрыто вами",
      tone: "bg-gray-100 text-gray-600",
      icon: "visibility_off",
    };
  }
  return video.is_verified
    ? { label: "В ленте", tone: "bg-emerald-50 text-emerald-700", icon: "check_circle" }
    : { label: "На модерации", tone: "bg-amber-50 text-amber-700", icon: "hourglass_top" };
}

// ── Форматирование ─────────────────────────────────────────────

export function formatDuration(seconds: number | null): string {
  if (seconds === null) return "";
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  return `${minutes}:${String(rest).padStart(2, "0")}`;
}

export function formatDate(iso: string | null): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleDateString("ru-RU", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  });
}

export function formatSize(bytes: number): string {
  if (bytes >= 1024 * 1024 * 1024) {
    return `${(bytes / 1024 / 1024 / 1024).toFixed(2)} ГБ`;
  }
  return `${Math.round(bytes / 1024 / 1024)} МБ`;
}

export function formatNumber(value: number): string {
  return Number(value).toLocaleString("ru-RU");
}

/** «ролик / ролика / роликов» — русские правила, не `Intl.PluralRules`. */
export function pluralVideos(count: number): string {
  const abs = Math.abs(count) % 100;
  const last = abs % 10;
  if (abs > 10 && abs < 20) return "роликов";
  if (last > 1 && last < 5) return "ролика";
  if (last === 1) return "ролик";
  return "роликов";
}

// ── Файл ───────────────────────────────────────────────────────

/** Тот же гигабайт, что зашит в подпись presigned POST на стороне api-server. */
export const MAX_SIZE = 1024 * 1024 * 1024;

export const ALLOWED_TYPES: Record<string, string> = {
  "video/mp4": "MP4",
  "video/quicktime": "MOV",
  "video/x-matroska": "MKV",
};

/**
 * Chrome на Windows отдаёт для .mkv пустой `type`, а для .mov иногда
 * `video/x-quicktime` — восстанавливаем тип по расширению, иначе файл
 * отвергается ещё до init.
 */
const EXT_TYPES: Record<string, string> = {
  mp4: "video/mp4",
  mov: "video/quicktime",
  mkv: "video/x-matroska",
};

export function resolveContentType(file: File): string | null {
  if (ALLOWED_TYPES[file.type]) return file.type;
  const ext = (file.name.split(".").pop() ?? "").toLowerCase();
  return EXT_TYPES[ext] ?? null;
}

/** Что подставить в `accept` у `<input type="file">`. */
export const FILE_ACCEPT = "video/mp4,video/quicktime,video/x-matroska,.mp4,.mov,.mkv";

// ── Запросы к api-server ───────────────────────────────────────

export const NO_CONNECTION = "Нет связи с сервером";

/**
 * Тело ошибки FastAPI: `{"detail": "..."}` либо массив ошибок валидации. Не
 * JSON — отдаём запасной текст.
 */
export async function errorText(res: Response, fallback: string): Promise<string> {
  try {
    const data = (await res.json()) as { detail?: unknown };
    if (typeof data.detail === "string") return data.detail;
    if (Array.isArray(data.detail)) {
      const first = data.detail[0] as { msg?: unknown } | undefined;
      if (typeof first?.msg === "string") return first.msg;
    }
  } catch {
    /* тело не JSON */
  }
  return fallback;
}

export type InitResponse = {
  video_post_id: number;
  upload_url: string;
  upload_fields: Record<string, string>;
};

export async function initUpload(input: {
  contentType: string;
  title: string | null;
  description: string | null;
}): Promise<InitResponse> {
  const res = await apiFetch(`${API}/me/init`, {
    method: "POST",
    body: {
      content_type: input.contentType,
      title: input.title,
      description: input.description,
    },
  });
  if (!res) throw new Error(NO_CONNECTION);
  if (!res.ok) throw new Error(await errorText(res, "Не удалось начать загрузку"));
  return (await res.json()) as InitResponse;
}

/**
 * Заливка в S3: обычный XHR, без cookie — это чужой origin, и подпись уже лежит
 * в полях формы. Порядок в `FormData` строго «поля, потом file»: S3 игнорирует
 * всё, что идёт после файла.
 *
 * XHR, а не `fetch`: прогресс отправки `fetch` не отдаёт до сих пор, а на
 * файле в сотни мегабайт полоса — единственное, что отличает загрузку от
 * зависания.
 */
export function uploadToS3(
  uploadUrl: string,
  fields: Record<string, string>,
  file: File,
  onProgress: (percent: number) => void,
): { done: Promise<void>; abort: () => void } {
  const xhr = new XMLHttpRequest();
  const done = new Promise<void>((resolve, reject) => {
    const form = new FormData();
    for (const [name, value] of Object.entries(fields)) form.append(name, value);
    form.append("file", file);

    xhr.open("POST", uploadUrl, true);
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress((event.loaded / event.total) * 100);
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) resolve();
      else reject(new Error(`Хранилище отклонило файл (${xhr.status})`));
    };
    xhr.onerror = () =>
      reject(
        new Error(
          "Не удалось отправить файл в хранилище. Проверьте соединение и попробуйте ещё раз.",
        ),
      );
    xhr.onabort = () => reject(new Error("Загрузка отменена"));
    xhr.send(form);
  });
  return { done, abort: () => xhr.abort() };
}

export async function confirmUpload(videoPostId: number): Promise<void> {
  const res = await apiFetch(`${API}/me/${videoPostId}/confirm`, { method: "POST" });
  if (!res) throw new Error("Нет связи с сервером — подтверждение не отправлено");
  if (!res.ok) throw new Error(await errorText(res, "Не удалось подтвердить загрузку"));
}

export type VideoPatch = {
  title?: string | null;
  description?: string | null;
  is_active?: boolean;
};

export async function updateVideo(id: number, patch: VideoPatch): Promise<void> {
  const res = await apiFetch(`${API}/me/${id}`, { method: "PATCH", body: patch });
  if (!res) throw new Error(NO_CONNECTION);
  if (!res.ok) throw new Error(await errorText(res, "Не удалось сохранить"));
}

export async function removeVideo(id: number): Promise<void> {
  const res = await apiFetch(`${API}/me/${id}`, { method: "DELETE" });
  if (!res) throw new Error(NO_CONNECTION);
  if (!res.ok) throw new Error(await errorText(res, "Не удалось удалить ролик"));
}

/**
 * Адрес плейлиста.
 *
 * Берётся у api-server, а НЕ из документа Typesense: в индексе его нет
 * намеренно (см. VIDEO_POSTS_API.md). Ручка отвечает 307 на объект в S3,
 * редирект проходят и нативный плеер, и hls.js.
 *
 * Origin — свой, из адресной строки, а не из переменной окружения: сайт и
 * api-server стоят за одним хостом, и `window.location.origin` по построению тот
 * самый хост, на который браузер приложит куку сессии. Кука здесь нужна — по
 * ней автор открывает и своё ещё не промодерированное видео; постороннему та же
 * ручка отвечает 404. Запрос при этом свой, same-origin, так что
 * `withCredentials` ставить не надо ни плееру, ни hls.js: куку браузер приложит
 * сам, а сегменты уезжают уже в S3, где Allow-Credentials никто не отдаёт.
 */
export function playlistUrl(id: number): string {
  return `${window.location.origin}${API}/${id}/playlist`;
}
