/**
 * Ручки аналитики специалиста. Типы сняты с
 * api-server/app/models/specialist_analytics.py — поля, которые сервер помечает
 * `| None`, здесь обязаны быть `| null`, иначе прочерки на экране превратятся
 * в нули незаметно для типов.
 *
 * Экран отвечает на два вопроса, и они устроены по-разному:
 *
 *   * **визитка** — показы карточки специалиста, открытия профиля, нажатия на
 *     контакты. Объект один, поэтому у него есть охват (`uniques`);
 *   * **портфолио** — показы карточек работ, открытия, избранное, репосты. Это
 *     множество объектов, свёрнутое в один ряд, и охвата у него нет: уникальные
 *     не складываются.
 *
 * Чего здесь нет и не будет: корзины, оформления и заказа — проект нельзя
 * купить, — а также перехода «из работы в товар»: он приезжает как `view`
 * товара с `source='project'`, без id конкретной работы, и приписать его этой
 * работе нечем.
 *
 * Разрезы, подписи источников и городов берутся из `analytics.ts`: это общие
 * понятия отчёта, а не свойства кабинета, и вторая копия словаря источников
 * разошлась бы с первой на первом же новом значении.
 */

import { getJson } from "./analytics";
import { periodParams } from "./format";

// Запрос и тип «такого объекта нет» общие с аналитикой компании: у двух
// копий уже разошлось поведение на 404.
export { NotFoundError } from "./analytics";

export type {
  BreakdownResponse,
  BreakdownValue,
  Dimension,
  Position,
  Uniques,
} from "./analytics";

import type { BreakdownResponse, Dimension, Position, Uniques } from "./analytics";

export type Period = { date_from: string; date_to: string; days: number };

export type ProfileMetrics = {
  card_impressions: number;
  views: number;
  ctr: number | null;
  contacts_clicks: number;
  favorites_added: number;
  favorites_removed: number;
  shares: number;
  uniques: Uniques | null;
};

export type ProjectsSummary = {
  objects: number;
  published: number;
  drafts: number;
  /** Идеи — соседний раздел кабинета; в остальные числа блока они не входят. */
  ideas: number;
  card_impressions: number;
  views: number;
  ctr: number | null;
  favorites_added: number;
  shares: number;
};

export type FunnelStep = {
  key: string;
  label: string;
  value: number;
  /** Доля от ПРЕДЫДУЩЕГО шага, не от первого. null — предыдущий шаг пуст. */
  rate_from_previous: number | null;
};

/** action → source → сколько раз. Разрез сводки считается по профилю. */
export type BySource = Record<string, Record<string, number>>;

/** Предыдущий период — только то, с чем сравнивают: ни воронок, ни by_source. */
export type OverviewComparison = {
  period: Period;
  profile: ProfileMetrics;
  projects: ProjectsSummary;
};

export type OverviewResponse = {
  period: Period;
  data_source_note: string;
  profile: ProfileMetrics;
  projects: ProjectsSummary;
  profile_funnel: FunnelStep[];
  projects_funnel: FunnelStep[];
  by_source: BySource;
  previous: OverviewComparison | null;
};

export type TimelinePoint = {
  day: string;
  card_impressions: number;
  views: number;
  contacts_clicks: number;
  favorites_added: number;
  shares: number;
};

export type TimelineResponse = { period: Period; scope: Scope; points: TimelinePoint[] };

export type ProjectType =
  | "design_project"
  | "architectural_solution"
  | "landscape_project";

export type ProjectCard = {
  project_id: number;
  name: string | null;
  type: ProjectType | null;
  is_published: boolean;
  is_active: boolean;
  is_idea: boolean;
  thumbnail_url: string | null;
  /** Товары интерьера. Работа с товарами и без — разные объекты по поведению. */
  product_count: number;
  created_at: string | null;
};

export type ProjectRow = ProjectCard & {
  card_impressions: number;
  views: number;
  ctr: number | null;
  favorites_added: number;
  shares: number;
};

/**
 * `total` — сколько строк даёт текущая пара «сортировка + поиск» целиком, а не
 * сколько приехало в `items`. Без него кнопку «Показать ещё» не нарисовать: она
 * существует ровно пока `offset + items.length < total`.
 */
export type ProjectsResponse = {
  period: Period;
  sort: ProjectSort;
  total: number;
  items: ProjectRow[];
};

export type ProjectTotals = {
  card_impressions: number;
  views: number;
  ctr: number | null;
  favorites_added: number;
  favorites_removed: number;
  shares: number;
  /** Суммарное время карточки на экране: объясняет низкий CTR. */
  card_visible_ms: number;
};

/**
 * Итоги работы за предыдущее окно той же длины.
 *
 * Долей здесь нет намеренно: если и показы, и открытия упали вдвое, CTR не
 * изменился, и «−50%» рядом с ним читалось бы как ошибка.
 */
export type ProjectComparison = {
  card_impressions: number;
  views: number;
  favorites_added: number;
  shares: number;
};

/**
 * Мерки, по которым читаются числа одной работы.
 *
 * `rank` и `total` **на экране не показываются**: место работы среди своих же
 * видно и без плитки — список работ сортируется теми же числами, и строка сама
 * говорит, где работа стоит. Поля остаются в ответе (сервер их считает, и
 * убирать их отдельной правкой ради одного экрана незачем), но рисовать их не
 * надо: плитка повторяла список другим способом и стоила четверти карточки.
 *
 * Что действительно нужно и используется — две медианы. Без них соседние числа
 * не читаются: «0,4 с на показ» ничего не значит, пока не известно, что обычная
 * карточка держится 1,2 с.
 */
export type PortfolioRank = {
  rank: number | null;
  total: number;
  median_ctr: number | null;
  /** Медиана времени карточки на экране — в МИЛЛИСЕКУНДАХ на один показ. */
  median_visible_ms_per_impression: number | null;
};

/** Товар интерьера. Чисел у строки нет и не будет — см. заголовок модуля. */
export type ProjectProductRow = {
  product_id: number;
  name: string | null;
  sku: string | null;
  price: number | null;
  unit: string | null;
  thumbnail_url: string | null;
  company_name: string | null;
};

export type ProjectAnalyticsResponse = {
  period: Period;
  data_source_note: string;
  project: ProjectCard;
  totals: ProjectTotals;
  position: Position;
  portfolio_rank: PortfolioRank;
  products: ProjectProductRow[];
  by_source: BySource;
  /** null — сравнение не запрошено; сравнивать не с чем — это нули внутри объекта. */
  previous: ProjectComparison | null;
};

export type ProjectTimelinePoint = {
  day: string;
  card_impressions: number;
  views: number;
  favorites_added: number;
  shares: number;
};

export type ProjectTimelineResponse = {
  period: Period;
  points: ProjectTimelinePoint[];
};

/**
 * Разрез графика.
 *
 * Три последних — одно портфолио, разрезанное по наличию привязанных товаров.
 * «Сборный интерьер» это работа, из которой можно собрать корзину; обычный
 * проект — работа, которую только смотрят. Своего поля у признака нет, сервер
 * выводит его из `project_products`, поэтому работа переезжает из одного набора
 * в другой в ту же секунду, когда специалист привязал первый товар.
 */
export type Scope =
  | "profile"
  | "projects"
  | "projects_with_products"
  | "projects_without_products";

/** Набор работ под графиком портфолио. Порядок как на экране. */
export const PROJECT_SCOPES: { value: Scope; label: string; hint: string }[] = [
  {
    value: "projects",
    label: "Все работы",
    hint: "Всё портфолио одним рядом: и работы с товарами, и без них.",
  },
  {
    value: "projects_without_products",
    label: "Проекты",
    hint: "Работы без привязанных товаров. Их смотрят, но собрать из них ничего нельзя.",
  },
  {
    value: "projects_with_products",
    label: "Сборные интерьеры",
    hint: "Работы, к которым привязаны товары: из такой можно собрать корзину. Работа попадает сюда сразу, как только вы привязали первый товар.",
  },
];

export type ProjectSort = "views" | "card_impressions" | "ctr" | "low_ctr" | "unseen";

/** Метрика главного графика. Все три приходят в одной точке таймлайна. */
export type ProfileMetric = "card_impressions" | "views" | "contacts_clicks";

export const DEFAULT_DAYS = 30;

export const PERIODS = [
  { value: 7, label: "7 дней" },
  { value: 30, label: "30 дней" },
  { value: 90, label: "90 дней" },
] as const;

/**
 * Порог «слабой» доли открытий. Живёт здесь, а не рядом с таблицей: этим числом
 * таблица подсвечивает строку, а страница работы делает по нему вывод словами.
 * Разъехавшись, они говорили бы про одну и ту же работу разное.
 */
export const WEAK_CTR = 0.03;

/** Сколько работ показывать во врезке на сводной — там это врезка, а не список. */
export const PROJECTS_PREVIEW_LIMIT = 5;

/** Страница полного списка работ. */
export const PROJECTS_PAGE_SIZE = 20;

export const PROFILE_METRICS: Record<
  ProfileMetric,
  { tab: string; title: string; hero: string; desc: string }
> = {
  card_impressions: {
    tab: "Показы",
    title: "Показы карточки",
    hero: "Вашу карточку показывали в ленте и поиске",
    desc: "Сколько раз карточка специалиста попалась людям на глаза. Это ещё не интерес: вас просто увидели в списке.",
  },
  views: {
    tab: "Открытия",
    title: "Открытия профиля",
    hero: "Ваш профиль открывали",
    desc: "Сколько раз зашли внутрь профиля и увидели работы, специализации и контакты. Показ в списке открытием не считается.",
  },
  contacts_clicks: {
    tab: "Контакты",
    title: "Клики по контактам",
    hero: "Нажимали на ваши контакты",
    desc: "Сколько раз нажали на телефон, мессенджер или сайт. Дальше разговор уходит в телефон, и что там было, мы не видим.",
  },
};

/** Метрика графика портфолио. Те же три поля, но про работы, а не про визитку. */
export type ProjectsMetric = "card_impressions" | "views" | "favorites_added";

export const PROJECTS_METRICS: Record<
  ProjectsMetric,
  { tab: string; title: string }
> = {
  card_impressions: { tab: "Показы", title: "Показы работ" },
  views: { tab: "Открытия", title: "Открытия работ" },
  favorites_added: { tab: "В избранное", title: "Сохранения в избранное" },
};

export const PROJECT_TYPE_LABELS: Record<ProjectType, string> = {
  design_project: "Дизайн-проект",
  architectural_solution: "Архитектурное решение",
  landscape_project: "Ландшафтный проект",
};

/**
 * Подписи под переключателем сортировки. Диагностический список ценнее топа:
 * свои лучшие работы человек и так знает, а вот какие карточки показывают и
 * пролистывают — нет.
 */
export const PROJECT_SORTS: { value: ProjectSort; label: string; hint: string }[] = [
  {
    value: "views",
    label: "Больше всего открытий",
    hint: "Работы, карточки которых открывали чаще других.",
  },
  {
    value: "card_impressions",
    label: "Чаще показывают",
    hint: "Работы, которые чаще других попадались людям в ленте и поиске. Много показов при редких открытиях значит, что снаружи карточка не цепляет.",
  },
  {
    value: "ctr",
    label: "Лучше открывают",
    hint: "Из ста показов такую работу открывают чаще остальных. Считаем только работы со 100 показами и больше. На меньшем числе процент ничего не значит.",
  },
  {
    value: "low_ctr",
    label: "Не открывают",
    hint: "Показов много, а внутрь заходят редко. Обычно дело в том, что видно снаружи: обложка и название. Считаем только работы со 100 показами и больше.",
  },
  {
    value: "unseen",
    label: "Не показывались",
    hint: "Работы, которых за период не показали ни разу. Нули в строке настоящие: показов правда не было. Проценты остаются прочерком, потому что считать их не от чего.",
  },
];

const base = "/api/specialists/me/analytics";

/**
 * Сводка. `compare=previous` считает предыдущий период на сервере: тем же
 * запросом, теми же датами минус длина периода. Второй запрос за сдвинутым
 * окном экономил бы нам ноль и добавлял риск, что два периода разъедутся на
 * границе суток.
 */
export function overviewPath(days: number, compare = true) {
  return `${base}/overview?${periodParams(days)}${compare ? "&compare=previous" : ""}`;
}

export function timelinePath(days: number, scope: Scope) {
  return `${base}/timeline?${periodParams(days)}&scope=${scope}`;
}

/**
 * Список работ.
 *
 * Пустой запрос не уезжает параметром вовсе: сервер различает «искали и ничего
 * не нашли» и «не искали», а `q=` стёрло бы это различие — и экран не смог бы
 * выбрать, какой из двух текстов показать вместо таблицы.
 */
export function projectsPath(
  days: number,
  sort: ProjectSort,
  {
    limit = PROJECTS_PAGE_SIZE,
    offset = 0,
    q = "",
    projectType = null,
  }: {
    limit?: number;
    offset?: number;
    q?: string;
    projectType?: ProjectType | null;
  } = {},
) {
  const search = q.trim() ? `&q=${encodeURIComponent(q.trim())}` : "";
  const type = projectType ? `&project_type=${projectType}` : "";
  return `${base}/projects?${periodParams(days)}&sort=${sort}&limit=${limit}&offset=${offset}${search}${type}`;
}

export function projectPath(projectId: number, days: number) {
  return `${base}/projects/${projectId}?${periodParams(days)}&compare=previous`;
}

export function projectTimelinePath(projectId: number, days: number) {
  return `${base}/projects/${projectId}/timeline?${periodParams(days)}`;
}

export function breakdownPath(days: number, dimension: Dimension, scope: Scope) {
  return `${base}/breakdown?${periodParams(days)}&dimension=${dimension}&scope=${scope}`;
}

export function fetchOverview(days: number) {
  return getJson<OverviewResponse>(overviewPath(days));
}

export function fetchTimeline(days: number, scope: Scope) {
  return getJson<TimelineResponse>(timelinePath(days, scope));
}

export function fetchProjects(
  days: number,
  sort: ProjectSort,
  options: {
    limit?: number;
    offset?: number;
    q?: string;
    projectType?: ProjectType | null;
  } = {},
) {
  return getJson<ProjectsResponse>(projectsPath(days, sort, options));
}

export function fetchProject(projectId: number, days: number) {
  return getJson<ProjectAnalyticsResponse>(projectPath(projectId, days));
}

export function fetchProjectTimeline(projectId: number, days: number) {
  return getJson<ProjectTimelineResponse>(projectTimelinePath(projectId, days));
}

export function fetchBreakdown(days: number, dimension: Dimension, scope: Scope) {
  return getJson<BreakdownResponse>(breakdownPath(days, dimension, scope));
}


/* -------------------------------------------------------------------------- *
 * Статьи и ролики
 *
 * Специалист публикует не только работы. Числа по его статьям и роликам лежали
 * в тех же дневных агрегатах с самого начала, читать их было негде: единственный
 * экран про контент — админский, и он про всю платформу разом.
 *
 * Типы приезжают из `content-analytics.ts` целиком, а не объявляются здесь
 * второй раз: ответы этих ручек считает тот же сервис api-server, что и
 * админский экран, и вторая копия типов разошлась бы с первой на первом же
 * новом поле. Отличается кабинет ровно одним — набором объектов, и это решение
 * сервера, а не клиента.
 * -------------------------------------------------------------------------- */

export type {
  ArticleRow,
  VideoRow as VideoContentRow,
  ArticlesResponse,
  VideosResponse,
  ArticleDetailResponse,
  VideoDetailResponse,
  RetentionCurve,
} from "./content-analytics";

import type {
  ArticleDetailResponse,
  ArticlesResponse,
  VideoDetailResponse,
  VideosResponse,
} from "./content-analytics";

/** Что смотрим. Значение уезжает в путь ручки как есть. */
export type ContentKind = "articles" | "videos";

export type ArticleSort =
  | "views"
  | "card_impressions"
  | "reads"
  | "depth"
  | "low_depth";
export type VideoSort =
  | "views"
  | "card_impressions"
  | "video_impressions"
  | "retention"
  | "low_retention";

/**
 * Сортировки списков. Как и у работ, диагностика идёт вперёд топа: свои лучшие
 * статьи автор и так знает, а вот какие открывают и бросают на первом экране —
 * нет.
 *
 * Белый список у сервера шире (там ещё `read_time`, `completions`,
 * `watch_time`), но экран предлагает не всё подряд: каждая лишняя таблетка это
 * вопрос, который надо задать словами, а на два соседних вопроса ответ один и
 * тот же список.
 */
export const CONTENT_ARTICLE_SORTS: {
  value: ArticleSort;
  label: string;
  hint: string;
}[] = [
  {
    value: "views",
    label: "Больше всего открытий",
    hint: "Статьи, которые открывали чаще других.",
  },
  {
    value: "reads",
    label: "Больше всего читают",
    hint: "Открытие это ещё не чтение. Здесь статьи, которые правда читали: с порогом по времени и скорости.",
  },
  {
    value: "depth",
    label: "Дочитывают дальше",
    hint: "Статьи, у которых в среднем прочитывают большую часть текста.",
  },
  {
    value: "low_depth",
    label: "Бросают в начале",
    hint: "Открывают, но закрывают на первых экранах. Обычно дело в первом абзаце или в том, что заголовок обещал другое.",
  },
  {
    value: "card_impressions",
    label: "Чаще показывают",
    hint: "Статьи, карточки которых чаще попадались людям в ленте и поиске. Много показов при редких открытиях значит, что снаружи карточка не цепляет.",
  },
];

export const CONTENT_VIDEO_SORTS: {
  value: VideoSort;
  label: string;
  hint: string;
}[] = [
  {
    value: "views",
    label: "Больше всего досмотров",
    hint: "Просмотром считается досмотр дольше порога, а не запуск. Поэтому запусков всегда больше.",
  },
  {
    value: "video_impressions",
    label: "Чаще запускают",
    hint: "Ролики, у которых плеер начинал играть чаще других.",
  },
  {
    value: "retention",
    label: "Досматривают чаще",
    hint: "Из ста запусков такой ролик досматривают чаще остальных.",
  },
  {
    value: "low_retention",
    label: "Бросают в начале",
    hint: "Запускают, но быстро закрывают. Смотрите на первые секунды: обычно там обещано не то, что дальше.",
  },
  {
    value: "card_impressions",
    label: "Чаще показывают",
    hint: "Ролики, обложки которых чаще попадались людям в ленте.",
  },
];

/** Сколько строк показывать во врезке на сводной. Там это врезка, а не список. */
export const CONTENT_PREVIEW_LIMIT = 5;

export function articlesPath(days: number, sort: ArticleSort) {
  return `${base}/articles?${periodParams(days)}&sort=${sort}`;
}

export function articlePath(articleId: number, days: number) {
  return `${base}/articles/${articleId}?${periodParams(days)}`;
}

export function videosPath(days: number, sort: VideoSort) {
  return `${base}/videos?${periodParams(days)}&sort=${sort}`;
}

export function videoPath(videoId: number, days: number) {
  return `${base}/videos/${videoId}?${periodParams(days)}`;
}

export function fetchArticles(days: number, sort: ArticleSort = "views") {
  return getJson<ArticlesResponse>(articlesPath(days, sort));
}

export function fetchArticle(articleId: number, days: number) {
  return getJson<ArticleDetailResponse>(articlePath(articleId, days));
}

export function fetchVideos(days: number, sort: VideoSort = "views") {
  return getJson<VideosResponse>(videosPath(days, sort));
}

export function fetchVideo(videoId: number, days: number) {
  return getJson<VideoDetailResponse>(videoPath(videoId, days));
}
