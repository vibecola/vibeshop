/**
 * Аналитика контента платформы — типы и запросы для /admin/content-analytics.
 *
 * Источник один: `GET /api/admin/analytics/content/*` в api-server
 * (services/api-server/app/routers/admin_content_analytics.py), который сам —
 * тонкая обёртка над внутренним API сервиса аналитики. Числа лежат в дневных
 * агрегатах `view_daily`/`action_daily` (миграции 008 и 017 сервиса аналитики),
 * подписи объектов приезжают отдельным join'ом в `mydb` на стороне api-server.
 *
 * **Почему экран глобальный, а не под компанией.** У статьи нет `company_id`
 * вовсе — автор это специалист или админ; у ролика автор полиморфный
 * (`author_type` + `author_id`). Разрезать отчёт по владельцу нечем, поэтому он
 * отвечает про весь контент платформы разом.
 *
 * Чего здесь нет и не появится, сколько бы ни просил макет:
 *
 *  * **перехода «из статьи в товар»**. Он приезжает как `view` товара с
 *    `source='article'` — то есть без id конкретной статьи. Приписать его
 *    статье нечем, и «переходы» в её строке были бы выдумкой;
 *  * **охвата в таблице**. Уникальные не складываются: сумма `devices` по трём
 *    статьям это не число людей, читавших хотя бы одну — читавший две посчитан
 *    дважды. Сервис аналитики поэтому и считает их только для одного объекта
 *    (`Uniques` в reports.go), и в списке их быть не может;
 *  * **счётчика карточки вместо аналитики**. `views_count` статьи едет рядом и
 *    подписан отдельно: он инкрементится в `mydb` на каждом открытии, включая
 *    веб, а события шлёт только приложение. Числа обязаны расходиться.
 *
 * Клиентский модуль: `next/headers` сюда не импортируется, всё через `apiFetch`.
 */

import { apiFetch } from "./auth-client";

/** Что показывает вкладка. Значение уезжает в путь ручки как есть. */
export type ContentKind = "articles" | "videos";

export type Period = {
  date_from: string;
  date_to: string;
  days: number;
};

/**
 * Накопительные корзины удержания: `reached_50` — «дошёл до половины И ДАЛЬШЕ».
 *
 * Знаменатель `base` разный у сущностей и приходит с сервера посчитанным: у
 * ролика это засчитанные просмотры, у статьи — засчитанные ЧТЕНИЯ. Делить
 * корзины статьи на открытия значило бы включить в знаменатель тех, кто закрыл
 * её на первом экране.
 *
 * Тип берётся из `analytics.ts`, а не объявляется здесь второй раз: форма у
 * кривой одна на все экраны, и вторая копия разошлась бы с первой ровно тогда,
 * когда сервер добавит в неё поле.
 */
import type { RetentionCurve, RetentionPoint } from "./analytics";

export type { RetentionCurve, RetentionPoint };

export type ArticleRow = {
  article_id: number;
  title: string | null;
  /** Обложка из `mydb.article_images`. `null` — её не загружали. */
  cover_url: string | null;
  /** Специалист или подпись админа. `null` — автора по id не нашли. */
  author_name: string | null;
  specialist_id: number | null;
  is_published: boolean;
  published_at: string | null;
  reading_minutes: number | null;
  /** Счётчик карточки из `mydb`, НЕ из аналитики. Считает и веб тоже. */
  views_count: number | null;
  card_impressions: number;
  views: number;
  /** Открытий на показ карточки. `null` — показов меньше порога значимости. */
  ctr: number | null;
  /** Засчитанные сессии чтения — не открытия. Порог в services/article_reads.py. */
  reads: number;
  /** Доля открытий, ставших чтением. */
  read_rate: number | null;
  avg_read_time_ms: number | null;
  /** Средняя доля прочитанного текста. `null` — чтений не было. */
  avg_depth: number | null;
  /** Дочитывания: глубина ≥ 0.9 (ARTICLE_READ_COMPLETION_DEPTH). */
  completions: number;
  completion_rate: number | null;
};

export type VideoRow = {
  video_post_id: number;
  title: string | null;
  author_name: string | null;
  author_type: string | null;
  author_id: number | null;
  cover_url: string | null;
  duration_ms: number | null;
  is_published: boolean;
  status: string | null;
  card_impressions: number;
  /** Запуски плеера. Знаменатель удержания — не показы карточки. */
  video_impressions: number;
  /** У ролика это ДОСМОТРЫ, а не открытия карточки. */
  views: number;
  retention: number | null;
  completions: number;
  completion_rate: number | null;
  watch_time_ms: number;
  avg_watch_time_ms: number | null;
};

export type TimelinePoint = {
  day: string;
  card_impressions: number;
  views: number;
  reads: number;
  read_time_ms: number;
  watch_time_ms: number;
  completions: number;
};

export type ArticlesResponse = {
  period: Period;
  sort: string;
  published_only: boolean;
  data_source_note: string;
  items: ArticleRow[];
};

export type VideosResponse = {
  period: Period;
  sort: string;
  published_only: boolean;
  data_source_note: string;
  items: VideoRow[];
};

export type ArticleDetailResponse = {
  period: Period;
  data_source_note: string;
  article: ArticleRow;
  totals: ArticleRow;
  retention_curve: RetentionCurve;
  timeline: TimelinePoint[];
};

export type VideoDetailResponse = {
  period: Period;
  data_source_note: string;
  video: VideoRow;
  totals: VideoRow;
  retention_curve: RetentionCurve;
  timeline: TimelinePoint[];
};

/**
 * Сортировки. Считаются на стороне api-server, а не в сервисе аналитики: его
 * белый список не знает ни чтений, ни средней глубины, а набор объектов и так
 * забирается целиком (см. services/content_analytics.py).
 *
 * Обратные (`low_depth`, `low_retention`) отвечают на вопрос, который прямая
 * сортировка не задаёт вовсе: «что открывают, но бросают».
 *
 * `col` — как называется большое число строки на телефоне, `hint` — объяснение
 * пункта в шторке сортировки (`SortControl`): на широком экране подписи хватает,
 * а в шторке выбор делают, читая, что именно он значит.
 */
export const ARTICLE_SORTS = [
  { value: "views", label: "Открытия", col: "Открытий", hint: "Статьи, которые открывали чаще других." },
  { value: "card_impressions", label: "Показы", col: "Показов", hint: "Карточки, которые чаще попадались в ленте и поиске." },
  { value: "reads", label: "Чтения", col: "Чтений", hint: "Засчитанные сессии чтения: с порогом по времени и скорости прокрутки." },
  { value: "read_time", label: "Время чтения", col: "Ср. время", hint: "Среднее время засчитанного чтения." },
  { value: "depth", label: "Глубина", col: "Глубина", hint: "Какая доля текста прочитана в среднем." },
  { value: "completions", label: "Дочитывания", col: "Дочитали", hint: "Сколько раз дочитали до 90% и дальше." },
  { value: "low_depth", label: "Бросают раньше всех", col: "Глубина", hint: "Открывают, но закрывают на первых экранах: самая малая глубина первой." },
] as const;

export const VIDEO_SORTS = [
  { value: "views", label: "Досмотры", col: "Досмотров", hint: "Просмотры дольше порога, а не запуски плеера." },
  { value: "card_impressions", label: "Показы", col: "Показов", hint: "Обложки, которые чаще попадались в ленте." },
  { value: "video_impressions", label: "Запуски", col: "Запусков", hint: "Сколько раз включали плеер." },
  { value: "watch_time", label: "Время просмотра", col: "Ср. время", hint: "Среднее время просмотра на запуск." },
  { value: "completions", label: "Досмотры до конца", col: "До конца", hint: "Сколько раз досмотрели до конца." },
  { value: "retention", label: "Удержание", col: "Удержание", hint: "Доля досмотров от запусков плеера." },
  { value: "low_retention", label: "Бросают раньше всех", col: "Удержание", hint: "Запускают, но не досматривают: самое низкое удержание первым." },
] as const;

export type ArticleSort = (typeof ARTICLE_SORTS)[number]["value"];
export type VideoSort = (typeof VIDEO_SORTS)[number]["value"];

/** Периоды страницы. Те же значения, что в остальной аналитике. */
export const PERIODS = [
  { value: 7, label: "7 дней" },
  { value: 30, label: "30 дней" },
  { value: 90, label: "90 дней" },
] as const;

const BASE = "/api/admin/analytics/content";

function periodQuery(days: number): string {
  const to = new Date();
  const from = new Date(to);
  from.setDate(from.getDate() - (days - 1));
  const fmt = (d: Date) => d.toISOString().slice(0, 10);
  return `date_from=${fmt(from)}&date_to=${fmt(to)}`;
}

/**
 * Ошибка запроса со статусом. Статус нужен снаружи, чтобы отличить «аналитика
 * лежит» от «такого объекта нет»: первое лечится кнопкой «повторить», второе —
 * никогда, и одинаковый экран на оба случая врал бы в одну из сторон.
 */
export class ContentAnalyticsError extends Error {
  readonly status?: number;

  constructor(message: string, status?: number) {
    super(message);
    this.name = "ContentAnalyticsError";
    this.status = status;
  }
}

/** Сервис недоступен: сети не было вовсе либо ответ 5xx. */
export function isServiceDown(error: unknown): boolean {
  const status = (error as ContentAnalyticsError)?.status;
  return status === undefined || status >= 500;
}

async function get<T>(path: string): Promise<T> {
  // `apiFetch` отдаёт null, когда до сервера не дошло вовсе, — это не тот же
  // случай, что 4xx, и молча превращать его в «ошибка запроса» нельзя.
  const response = await apiFetch(path);
  if (!response) {
    throw new ContentAnalyticsError("Не удалось связаться с сервером.");
  }
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    const detail = typeof body?.detail === "string" ? body.detail : "";
    throw new ContentAnalyticsError(
      detail || "Не удалось загрузить аналитику контента.",
      response.status,
    );
  }
  return (await response.json()) as T;
}

export function fetchArticles(
  days: number,
  sort: ArticleSort,
  publishedOnly: boolean,
): Promise<ArticlesResponse> {
  return get<ArticlesResponse>(
    `${BASE}/articles?${periodQuery(days)}&sort=${sort}&published_only=${publishedOnly}`,
  );
}

export function fetchVideos(
  days: number,
  sort: VideoSort,
  publishedOnly: boolean,
): Promise<VideosResponse> {
  return get<VideosResponse>(
    `${BASE}/videos?${periodQuery(days)}&sort=${sort}&published_only=${publishedOnly}`,
  );
}

export function fetchArticle(id: number, days: number): Promise<ArticleDetailResponse> {
  return get<ArticleDetailResponse>(`${BASE}/articles/${id}?${periodQuery(days)}`);
}

export function fetchVideo(id: number, days: number): Promise<VideoDetailResponse> {
  return get<VideoDetailResponse>(`${BASE}/videos/${id}?${periodQuery(days)}`);
}

/**
 * Подпись объекта в строке. Заголовка может не быть у обоих: у статьи он
 * обязателен в схеме, но у ролика `title` необязателен с самого начала.
 */
export function contentLabel(title: string | null, id: number): string {
  const trimmed = (title ?? "").trim();
  return trimmed || `Без названия · #${id}`;
}

/** Подпись автора. `null` значит «автора по id не нашли», а не «автора нет». */
export function authorLabel(name: string | null, authorType?: string | null): string {
  const trimmed = (name ?? "").trim();
  if (trimmed) return trimmed;
  if (authorType === "admin") return "Редакция";
  return "Автор не найден";
}

/**
 * Среднее время в человеческом виде. Отдельно от `watchTime` в format.ts:
 * там формат под ролики (мин:сек), здесь — под чтение, где счёт идёт на минуты
 * и секунда роли не играет.
 */
export function readTime(ms: number | null): string | null {
  if (ms === null || ms <= 0) return null;
  const seconds = Math.round(ms / 1000);
  if (seconds < 60) return `${seconds} с`;
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  return rest ? `${minutes} мин ${rest} с` : `${minutes} мин`;
}
