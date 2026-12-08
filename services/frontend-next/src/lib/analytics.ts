import { apiFetch } from "./auth-client";
import { periodParams } from "./format";

/**
 * Ручки аналитики компании. Типы сняты с
 * api-server/app/models/company_analytics.py — поля, которые сервер помечает
 * `| None`, здесь обязаны быть `| null`, иначе прочерки на экране превратятся
 * в нули незаметно для типов.
 *
 * Ручек девять: сводка (с необязательным сравнением), график, топ товаров,
 * товар и его график, список роликов, ролик и его график, разрезы. Чего наружу
 * по-прежнему нет — списком в docs/analytics-api-gaps.md; главное из
 * оставшегося: `share_channel` («куда поделились») не отдаётся сознательно, и
 * блока про это в кабинете не будет.
 */

export type Period = { date_from: string; date_to: string; days: number };

export type Uniques = {
  /**
   * Уникальные устройства — то, что показано в кабинете как охват: гость
   * попадает сюда, а в `accounts_*` нет.
   */
  devices_per_day_avg: number;
  devices_per_day_max: number;
  users_per_day_avg: number;
  users_per_day_max: number;
  /**
   * Уникальные аккаунты мобильного приложения. Отдельно от `users_*`, где id
   * из mydb (веб-кабинеты): для трафика из приложения там всегда 0, и показать
   * его значило бы написать «покупателей нет». Складывать нельзя — это люди из
   * разных систем аутентификации.
   */
  accounts_per_day_avg: number;
  accounts_per_day_max: number;
};

export type ProfileMetrics = {
  card_impressions: number;
  views: number;
  ctr: number | null;
  contacts_clicks: number;
  favorites_added: number;
  favorites_removed: number;
  checkout_started: number;
  uniques: Uniques | null;
};

export type ProductsSummary = {
  objects: number;
  published: number;
  drafts: number;
  card_impressions: number;
  views: number;
  ctr: number | null;
  add_to_cart: number;
  favorites_added: number;
  cart_rate: number | null;
};

export type VideoSummary = {
  objects: number;
  card_impressions: number;
  views: number;
  ctr: number | null;
  video_impressions: number;
  watch_time_ms: number;
  completions: number;
  retention: number | null;
};

export type FunnelStep = {
  key: string;
  label: string;
  value: number;
  rate_from_previous: number | null;
};

export type OrdersSummary = { count: number; total_kopecks: number };

/**
 * action → source → сколько раз.
 *
 * У сводки разрез считается по объекту «компания»: товары и ролики уезжают в
 * аналитику отдельными наборами id и своего by_source там не оставляют. Поэтому
 * «Откуда приходят» на главной — про открытия профиля. У страницы товара и
 * ролика это уже разрез по самому объекту.
 */
export type BySource = Record<string, Record<string, number>>;

/**
 * Предыдущий период — только то, с чем сравнивают: ни воронки, ни by_source.
 * Приезжает вместе со сводкой по `?compare=previous`, одним запросом: два
 * отдельных похода за сдвинутыми окнами разъезжались бы на границе суток.
 */
export type OverviewComparison = {
  period: Period;
  profile: ProfileMetrics;
  products: ProductsSummary;
  video_posts: VideoSummary;
  orders: OrdersSummary;
};

export type OverviewResponse = {
  period: Period;
  data_source_note: string;
  profile: ProfileMetrics;
  products: ProductsSummary;
  video_posts: VideoSummary;
  funnel: FunnelStep[];
  orders: OrdersSummary;
  by_source: BySource;
  previous: OverviewComparison | null;
};

export type TimelinePoint = {
  day: string;
  card_impressions: number;
  views: number;
  contacts_clicks: number;
  add_to_cart: number;
  checkout_started: number;
  watch_time_ms: number;
};

export type TimelineResponse = { points: TimelinePoint[] };

export type ProductRow = {
  product_id: number;
  name: string | null;
  sku: string | null;
  price: number | null;
  unit: string | null;
  image_url: string | null;
  card_impressions: number;
  views: number;
  ctr: number | null;
  add_to_cart: number;
  cart_rate: number | null;
  favorites_added: number;
};

/**
 * `total` — сколько строк даёт текущая пара «сортировка + поиск» целиком, а не
 * сколько приехало в `items`. Без него страницу «Все товары» не нарисовать:
 * кнопка «Показать ещё» существует ровно пока `offset + items.length < total`.
 *
 * Число меняется при смене сортировки, и это не ошибка: у сортировок по долям
 * свой порог значимости, и товары ниже него в выборку не попадают.
 */
export type ProductsResponse = { total: number; items: ProductRow[] };

/**
 * Порог «слабой» доли открытий.
 *
 * Живёт здесь, а не рядом с таблицей: этим числом таблица сводной подсвечивает
 * строку, а страница товара делает по нему вывод словами. Разъехавшись, они
 * говорили бы про один и тот же товар разное.
 */
export const WEAK_CTR = 0.03;

/**
 * Ниже этой доли подсвечивается «кладут в корзину»: внутрь карточки заходят, а
 * товар не берут.
 */
export const WEAK_CART = 0.05;

/**
 * Ниже этой доли подсвечивается досмотр ролика: обложка обещает не то, что
 * внутри.
 *
 * Оба порога переехали сюда из вёрстки таблиц вместе с телефонным списком:
 * там же число подсвечивается крупно, и держать один порог в двух файлах
 * значило бы получить две разные границы «слабо» на одном экране.
 */
export const WEAK_RETENTION = 0.2;

/**
 * Средняя позиция в выдаче — тремя числами, а не одним средним.
 *
 * Позицию несут не все события: старые сборки её не шлют, у показа из «похожих»
 * или из пуша её нет по смыслу. Поэтому знаменатель обязан быть на экране рядом
 * со средней: «позиция 5» и «позиция 5, посчитанная по двум событиям из тысячи»
 * — разные утверждения.
 */
export type Position = {
  average: number | null;
  events_with_position: number;
  events_total: number;
};

/** С чем сравнивать: тот же период, весь каталог компании. */
export type CatalogAverage = {
  ctr: number | null;
  cart_rate: number | null;
  retention: number | null;
  completion_rate: number | null;
  position_average: number | null;
};

/**
 * Место товара среди своих же — вместо отношения итогов каталога.
 *
 * Отношение итогов («сумма открытий на сумму показов») — доля одного
 * гипотетического товара размером со всю компанию: хит с 50 000 показов задаёт
 * её в одиночку, и остальные триста оказываются «хуже среднего». Ранг и
 * медиана говорят про товары, а не про их сумму.
 *
 * `total` — сколько товаров вообще участвовало в сравнении. Без него «12-й» не
 * читается: 12-й из 15 и 12-й из 400 — противоположные утверждения. `rank`
 * пуст, когда показов у товара меньше порога значимости: это прочерк, а не
 * последнее место.
 */
export type CatalogRank = {
  rank: number | null;
  total: number;
  median_ctr: number | null;
  median_cart_rate: number | null;
  /** Медиана времени карточки на экране — в МИЛЛИСЕКУНДАХ на один показ. */
  median_visible_ms_per_impression: number | null;
};

export type ProductCard = {
  product_id: number;
  name: string | null;
  sku: string | null;
  price: number | null;
  unit: string | null;
  image_url: string | null;
  is_published: boolean;
};

export type ProductTotals = {
  card_impressions: number;
  views: number;
  ctr: number | null;
  add_to_cart: number;
  cart_rate: number | null;
  favorites_added: number;
  favorites_removed: number;
  /** Нажатия на «поделиться». Куда ушла ссылка — неизвестно, см. README раздела. */
  shares: number;
  /** Суммарное время карточки на экране: объясняет низкий CTR. */
  card_visible_ms: number;
};

/**
 * Итоги товара за предыдущее окно той же длины.
 *
 * Долей здесь нет намеренно: если и показы, и открытия упали вдвое, CTR не
 * изменился, и «−50%» рядом с ним читалось бы как ошибка.
 */
export type ProductComparison = {
  card_impressions: number;
  views: number;
  add_to_cart: number;
  favorites_added: number;
};

export type ProductAnalyticsResponse = {
  period: Period;
  data_source_note: string;
  product: ProductCard;
  totals: ProductTotals;
  position: Position;
  catalog_average: CatalogAverage;
  catalog_rank: CatalogRank;
  by_source: BySource;
  /** null — сравнение не запрошено; сравнивать не с чем — это нули внутри объекта. */
  previous: ProductComparison | null;
};

export type ProductTimelinePoint = {
  day: string;
  card_impressions: number;
  views: number;
  add_to_cart: number;
  favorites_added: number;
};

export type ProductTimelineResponse = { points: ProductTimelinePoint[] };

export type VideoCard = {
  video_post_id: number;
  title: string | null;
  cover_url: string | null;
  duration_ms: number | null;
  is_published: boolean;
};

/**
 * Строка списка роликов. `views` здесь — ДОСМОТРЫ, а не открытия карточки,
 * поэтому удержание считается от `video_impressions` (запусков плеера).
 */
export type VideoRow = VideoCard & {
  card_impressions: number;
  video_impressions: number;
  views: number;
  retention: number | null;
  completions: number;
  watch_time_ms: number;
};

export type VideosResponse = { items: VideoRow[] };

export type VideoTotals = {
  card_impressions: number;
  video_impressions: number;
  views: number;
  retention: number | null;
  completions: number;
  completion_rate: number | null;
  watch_time_ms: number;
  avg_watch_ms: number;
  loops: number;
  sound_on_rate: number | null;
  shares: number;
};

/**
 * Накопительные корзины: `reached_50` — «дошёл до половины И ДАЛЬШЕ», поэтому
 * ряд невозрастающий и каждая цифра читается сама по себе.
 */
/**
 * Одна точка кривой удержания: докуда дошли и сколько сессий туда дошло.
 *
 * `share` — доля объекта, а не подпись: сетку выбирает сервер (десятые доли
 * миграции 027 сервиса аналитики либо четверти миграции 017, если день старше),
 * и зашивать её в клиент значило бы держать одно правило в двух местах.
 */
export type RetentionPoint = {
  /** 0.1 — десятая часть, 1.0 — конец. */
  share: number;
  /** Дошли до этой доли И ДАЛЬШЕ: ряд накопительный и не растёт. */
  sessions: number;
};

export type RetentionCurve = {
  base: number;
  /** Сетка четвертей: осталась от миграции 017, рисует её только сервер. */
  reached_25: number;
  reached_50: number;
  reached_75: number;
  reached_100: number;
  /** То, что рисует экран. Пусто, если знаменатель нулевой. */
  points: RetentionPoint[];
};

export type VideoAnalyticsResponse = {
  period: Period;
  data_source_note: string;
  video: VideoCard;
  totals: VideoTotals;
  retention_curve: RetentionCurve;
  position: Position;
  catalog_average: CatalogAverage;
  by_source: BySource;
};

export type VideoTimelinePoint = {
  day: string;
  card_impressions: number;
  video_impressions: number;
  views: number;
  watch_time_ms: number;
};

export type VideoTimelineResponse = { points: VideoTimelinePoint[] };

export type BreakdownValue = { value: string; count: number };

/**
 * Разрез по ОДНОМУ измерению — и это свойство данных, а не ручки: в агрегате
 * измерения складываются, а не перемножаются, поэтому пересечений («показы из
 * Ростова на iPhone») не существует.
 */
export type BreakdownResponse = {
  period: Period;
  scope: Scope;
  dimension: Dimension;
  total: BreakdownValue[];
  by_action: Record<string, BreakdownValue[]>;
};

export type Scope = "products" | "profile" | "video_posts";
export type Sort =
  | "views"
  | "card_impressions"
  | "ctr"
  | "low_ctr"
  | "low_cart"
  | "unseen";
export type VideoSort = "views" | "video_impressions" | "retention" | "watch_time_ms";
/**
 * `contact` — конкретный контакт из профиля. Сервер отдаёт уже подпись, какую
 * компания вписала сама («ВКонтакте», «Макс»), а не код канала: в агрегате
 * лежит id строки контакта, подстановка делается на чтении.
 */
export type Dimension =
  | "city"
  | "platform"
  | "contact"
  | "contact_method"
  | "contact_action";

/** Метрика главной карточки. Все три приходят одним запросом графика. */
export type Metric = "card_impressions" | "views" | "add_to_cart";

export const DEFAULT_DAYS = 30;

export const METRICS: Record<
  Metric,
  { tab: string; title: string; hero: string; desc: string }
> = {
  card_impressions: {
    tab: "Показы",
    title: "Показы",
    hero: "Товары показывали в ленте и поиске",
    desc: "Сколько раз карточки ваших товаров попались людям на глаза. Это ещё не интерес, товар просто увидели.",
  },
  views: {
    tab: "Открытия",
    title: "Открытия карточек",
    hero: "Карточки товаров открывали",
    desc: "Сколько раз покупатели зашли внутрь карточки товара. Показ в ленте открытием не считается.",
  },
  add_to_cart: {
    tab: "В корзину",
    title: "Добавления в корзину",
    hero: "Товары клали в корзину",
    desc: "Сколько раз товар добавили в корзину. Это ещё не заказ: оформление считается отдельным шагом.",
  },
};

/**
 * Сортировка списка — это ещё и выбор числа, которое список показывает.
 *
 * `col` — как называется столбец, по которому список отсортирован. На широком
 * экране это подпись колонки таблицы, на телефоне — подпись над единственным
 * крупным числом строки: там шесть колонок не помещаются, и строка отвечает на
 * один вопрос — тот, который задала сортировка. Поэтому `col` живёт здесь,
 * рядом с `label` и `hint`, а не в вёрстке: разъехавшись, два экрана называли
 * бы одно и то же число по-разному.
 */
export type SortOption<T extends string> = {
  value: T;
  label: string;
  col: string;
  hint: string;
};

/**
 * Подписи под переключателем сортировки. Два «диагностических» списка ценнее
 * топа: свои бестселлеры компания и так знает, а вот какие карточки показывают
 * и пролистывают — нет.
 */
export const SORTS: SortOption<Sort>[] = [
  {
    value: "views",
    label: "Больше всего открытий",
    col: "Открытий",
    hint: "Товары, карточки которых открывали чаще других.",
  },
  {
    // Список был у специалиста и отсутствовал здесь, хотя сервер принимает
    // `card_impressions` с самого начала (`PRODUCT_SORTS` в
    // company_analytics.py). Пара «чаще показывают» и «не открывают» читается
    // только целиком: первая говорит, что каталог вообще показывают, вторая —
    // что снаружи карточка не цепляет.
    value: "card_impressions",
    label: "Чаще показывают",
    col: "Показов",
    hint: "Товары, которые чаще других попадались покупателям в ленте и поиске. Много показов при слабых открытиях значит, что снаружи карточка не цепляет.",
  },
  {
    value: "ctr",
    label: "Лучше открывают",
    col: "Открывают",
    hint: "Из ста показов такой товар открывают чаще остальных. Считаем только товары со 100 показами и больше. На меньшем числе процент ничего не значит.",
  },
  {
    value: "low_ctr",
    label: "Не открывают",
    col: "Открывают",
    hint: "Показов много, а внутрь карточки заходят редко. Обычно дело в том, что видно снаружи: обложка, название, цена. Только товары со 100 и более показами.",
  },
  {
    value: "low_cart",
    label: "Не кладут в корзину",
    col: "Кладут",
    hint: "Внутрь заходят, а в корзину не кладут. Смотрите фото, описание, наличие и условия доставки. Только товары со 100 и более открытиями.",
  },
  {
    value: "unseen",
    label: "Не показывались",
    col: "Показов",
    hint: "Товары каталога, которых за период не показали ни разу. Нули в строке настоящие: показов правда не было. Проценты остаются прочерком, потому что считать их не от чего.",
  },
];

/**
 * Сортировки списка роликов. «Просмотры» у видео — досмотры дольше порога, а
 * «запуски» — сколько раз плеер начал играть; это два разных вопроса, поэтому
 * оба в списке. Удержание отдаётся только для роликов с достаточным числом
 * запусков — иначе доля ничего не значит.
 */
export const VIDEO_SORTS: SortOption<VideoSort>[] = [
  {
    value: "views",
    label: "Больше всего просмотров",
    col: "Просмотров",
    hint: "Ролики, которые досматривали дольше порога чаще других.",
  },
  {
    value: "video_impressions",
    label: "Чаще запускают",
    col: "Запусков",
    hint: "Сколько раз плеер начал играть. Много запусков при слабых досмотрах значит, что обложка обещает не то, что внутри.",
  },
  {
    value: "retention",
    label: "Лучше досматривают",
    col: "Досматривают",
    hint: "Сколько запусков дошло до конца. Считаем только ролики со 100 запусками и больше. На меньшем числе процент ничего не значит.",
  },
  {
    value: "watch_time_ms",
    label: "Дольше смотрят",
    col: "Времени",
    hint: "Сколько всего времени смотрели ролик. Длинный ролик набирает больше, даже если его редко досматривают.",
  },
];

/**
 * Человеческие названия поверхностей приложения. Ключи — закрытый список
 * `SOURCES` из api-server/app/models/analytics_sources.py; незнакомый ключ
 * показываем как есть, а не прячем: пропавшая строка выглядела бы как «оттуда
 * не приходят», хотя приходят.
 */
const SOURCE_LABELS: Record<string, string> = {
  feed: "Лента",
  search: "Поиск",
  catalog: "Каталог",
  category: "Категория",
  room: "Подбор по комнате",
  sales: "Акции",
  similar: "Похожие",
  recommendations: "Рекомендации",
  product: "Карточка товара",
  company: "Страница компании",
  specialist: "Профиль специалиста",
  project: "Проект",
  article: "Статья",
  author_profile: "Профиль автора",
  cart: "Корзина",
  favorites: "Избранное",
  direct: "Прямой заход",
  // Два внешних входа в приложение, и различает их не способ открытия, а чья
  // это ссылка: `share` — наша короткая ссылка, которой поделились из
  // приложения (кнопка «Поделиться» сработала), `deeplink` — вход по любой
  // другой внешней ссылке: письмо, чужое приложение, набрали руками. Слить их
  // в одну строку нельзя: тогда кнопке «Поделиться» припишутся переходы, к
  // которым она не имеет отношения.
  share: "По ссылке",
  deeplink: "Ссылка в приложение",
  // `push` здесь был и убран вместе со строкой в SOURCES api-server:
  // пуш-уведомлений в приложении нет, и строка отчёта обещала поверхность,
  // которой не существует.
  other: "Прочее",
  // Пустой ключ приходит от событий без источника: веб и старые сборки.
  "": "Источник не указан",
};

export function sourceLabel(key: string): string {
  return SOURCE_LABELS[key] ?? key;
}

/**
 * Что стоит за источником — текст для всплывающего пояснения.
 *
 * Подпись отвечает «как это называется», а здесь — «что человек сделал», и это
 * разные тексты: «Каталог» и «Категория» из названий не различить, а разница
 * между ними как раз и есть ответ, ради которого смотрят разрез.
 *
 * Ключей меньше, чем в SOURCE_LABELS, и это нормально: пояснение не нужно там,
 * где название самодостаточно («Избранное»), а расшифровать нечего — у
 * незнакомого ключа строка просто не появится.
 */
const SOURCE_HINTS: Record<string, string> = {
  feed: "листали главную и нажали на карточку прямо в ленте",
  search: "нашли поиском и открыли из результатов",
  catalog: "пришли из общего каталога товаров",
  category: "открыли из конкретной категории каталога",
  room: "пришли из подбора по комнате",
  sales: "открыли из раздела «Акции», то есть пришли за скидкой",
  similar: "перешли из блока «похожие» на чужой карточке",
  recommendations: "нажали на карточку в рекомендациях приложения",
  product: "перешли со страницы вашего товара",
  company: "перешли со страницы компании",
  specialist: "перешли из профиля специалиста",
  project: "перешли из проекта",
  article: "перешли из статьи",
  author_profile: "перешли из профиля автора",
  cart: "перешли из корзины",
  favorites: "открыли из избранного",
  // `direct` пояснения не имеет намеренно. В вебе это «из истории или по
  // прямому адресу», в приложении нет ни того, ни другого, и что именно
  // означал бы такой переход — неизвестно; выдуманное пояснение хуже, чем его
  // отсутствие. Подпись в SOURCE_LABELS оставлена: если значение всё же
  // придёт, строка обязана показаться (пропав, она читалась бы как «оттуда не
  // приходят»), просто без расшифровки.
  share: "перешли по ссылке, которой поделились из приложения",
  // Приложение это значение пока не шлёт ни на одном экране (в
  // api-server/docs/analytics-mobile-todo.md — что доделать), так что строка в
  // отчёте появится только после сборки с разметкой. Пояснение написано
  // заранее и намеренно: пустой строки в отчёте оно не создаёт.
  deeplink: "пришли по внешней ссылке, не из «Поделиться»: письмо, другое приложение, набранный адрес",
  other: "поверхность, которой ещё нет в списке: приложение обновляется раньше отчёта",
  "": "приложение не передало источник: так приходят события со старых сборок",
};

export function sourceHint(key: string): string | null {
  return SOURCE_HINTS[key] ?? null;
}

/**
 * Способ связи — закрытый список CONTACT_METHODS из
 * api-server/app/models/analytics_details.py. Конкретные мессенджеры стоят
 * рядом с обобщённым «мессенджер» намеренно: приложение различает канал не
 * всегда, и свалить их в одну строку значило бы потерять разницу там, где она
 * есть.
 */
const CONTACT_METHOD_LABELS: Record<string, string> = {
  phone: "Телефон",
  email: "Почта",
  website: "Сайт",
  whatsapp: "WhatsApp",
  telegram: "Telegram",
  viber: "Viber",
  max: "Max",
  messenger: "Мессенджер",
  vk: "ВКонтакте",
  social: "Соцсеть",
  map: "Карта",
  other: "Прочее",
};

/**
 * Что сделали с контактом.
 *
 * Полосок с этими подписями на экране больше нет: действие почти целиком
 * выводится из канала («открыли ссылку» у WhatsApp — это и есть «нажали на
 * WhatsApp»), и колонка рядом со списком каналов пересказывала его же другими
 * словами. Из разреза берутся два числа, `reveal` и `call`, — см. `ContactsPanel`.
 *
 * Таблица остаётся: измерение живёт на сервере, и без неё разрез, если его
 * когда-нибудь снова понадобится нарисовать, показал бы голые коды.
 */
const CONTACT_ACTION_LABELS: Record<string, string> = {
  reveal: "Раскрыли контакт",
  call: "Нажали «позвонить»",
  copy: "Скопировали",
  open: "Открыли ссылку",
  other: "Прочее",
};

const PLATFORM_LABELS: Record<string, string> = {
  ios: "iPhone и iPad",
  android: "Android",
  // Веб аналитику не шлёт вовсе; строка появится, только если её начнёт слать
  // будущая сборка, и прятать её заранее незачем.
  web: "Веб",
  other: "Прочее",
};

/**
 * Подпись значения разреза. Город приходит id-строкой, и его имя знает только
 * каталог — поэтому имена городов передаются отдельным словарём, а не живут
 * здесь.
 */
export function dimensionLabel(
  dimension: Dimension,
  value: string,
  cityNames?: Record<string, string>,
): string {
  if (dimension === "city") {
    if (!value) return "Город не выбран";
    return cityNames?.[value] ?? `Город #${value}`;
  }
  // Контакт подписывать нечем и не нужно: сервер уже подставил название из
  // профиля вместо id, и любой словарь здесь только исказил бы то, что компания
  // написала сама.
  if (dimension === "contact") return value || "Не указано";
  const table =
    dimension === "platform"
      ? PLATFORM_LABELS
      : dimension === "contact_method"
        ? CONTACT_METHOD_LABELS
        : CONTACT_ACTION_LABELS;
  if (!value) return "Не указано";
  return table[value] ?? value;
}

/** Значения разреза → строки для полосок. Порядок уже задан сервером. */
export function breakdownRows(
  values: BreakdownValue[] | undefined,
  dimension: Dimension,
  cityNames?: Record<string, string>,
): { key: string; label: string; value: number }[] {
  return (values ?? [])
    .filter((row) => row.count > 0)
    .map((row) => ({
      key: row.value || "—",
      label: dimensionLabel(dimension, row.value, cityNames),
      value: row.count,
    }));
}

/** Разрез действия по источникам → строки для полосок, от большего к меньшему. */
export function sourceRows(
  bySource: BySource | undefined,
  action: string,
): { key: string; label: string; value: number }[] {
  const raw = bySource?.[action];
  if (!raw) return [];
  return Object.entries(raw)
    .filter(([, value]) => value > 0)
    .map(([key, value]) => ({ key, label: sourceLabel(key), value }))
    .sort((a, b) => b.value - a.value);
}

/** Сумма по всем источникам одного действия. */
export function actionTotal(
  bySource: BySource | undefined,
  action: string,
): number {
  const raw = bySource?.[action];
  if (!raw) return 0;
  return Object.values(raw).reduce((sum, value) => sum + value, 0);
}

/**
 * Первый экран сводной страницы, собранный на сервере (см. analytics.server.ts).
 *
 * Тип живёт здесь, а не рядом с загрузчиком: его читает клиентский компонент,
 * а загрузчик тянет за собой `next/headers` и в браузерный бандл попасть не
 * может.
 */
export type InitialAnalytics = {
  overview: OverviewResponse | null;
  timeline: TimelineResponse | null;
  products: ProductsResponse | null;
  videos: VideosResponse | null;
  /** Разрез по конкретным контактам; пусто, пока сборки не шлют `contact_id`. */
  contacts: BreakdownResponse | null;
  contactMethods: BreakdownResponse | null;
  contactActions: BreakdownResponse | null;
  audience: BreakdownResponse | null;
  /** id города → название: разрез отдаёт id, имя знает только каталог. */
  cityNames: Record<string, string>;
  failed: boolean;
};

/**
 * Первый кадр страницы одного товара.
 *
 * `notFound` и `failed` — разные исходы, и путать их нельзя: первое значит
 * «такого товара у вас нет» (страница отдаёт 404), второе — «отчёты лежат»
 * (страница живёт и предлагает повторить).
 */
export type InitialProduct = {
  product: ProductAnalyticsResponse | null;
  timeline: ProductTimelineResponse | null;
  notFound: boolean;
  failed: boolean;
};

/** Первый кадр страницы одного ролика. Те же два исхода, что у товара. */
export type InitialVideo = {
  video: VideoAnalyticsResponse | null;
  timeline: VideoTimelineResponse | null;
  notFound: boolean;
  failed: boolean;
};

/** Разрез и сортировка первого кадра. Клиент от них же и пляшет при перезагрузке. */
export const INITIAL_SCOPE: Scope = "products";
export const INITIAL_SORT: Sort = "views";
export const INITIAL_VIDEO_SORT: VideoSort = "views";
export const INITIAL_AUDIENCE: Dimension = "city";

/** Сколько роликов показывать на сводной — там это врезка, а не список. */
export const VIDEO_PREVIEW_LIMIT = 5;

/**
 * Страница списка товаров. Одна и та же и для врезки на сводной, и для «Все
 * товары»: потолок ручки — 200 строк, и просить их разом ради экрана, который
 * листают сверху вниз, незачем.
 */
export const PRODUCTS_PAGE_SIZE = 20;

const base = (companyId: number) => `/api/companies/${companyId}/analytics`;

/**
 * Сводка. `compare=previous` считает предыдущий период на сервере: тем же
 * запросом, теми же датами минус длина периода. Второй запрос за сдвинутым
 * окном экономил бы нам ноль и добавлял риск, что два периода разъедутся на
 * границе суток.
 */
export function overviewPath(companyId: number, days: number, compare = true) {
  return `${base(companyId)}/overview?${periodParams(days)}${
    compare ? "&compare=previous" : ""
  }`;
}

export function timelinePath(companyId: number, days: number, scope: Scope) {
  return `${base(companyId)}/timeline?${periodParams(days)}&scope=${scope}`;
}

/**
 * Список товаров.
 *
 * `offset` и `q` нужны только полной странице «Все товары» — врезке на сводной
 * хватает первой страницы без поиска, поэтому они со значениями по умолчанию.
 *
 * Пустой запрос не уезжает параметром вовсе: сервер различает «искали и ничего
 * не нашли» и «не искали», а `q=` стёрло бы это различие — и экран не смог бы
 * выбрать, какой из двух текстов показать вместо таблицы.
 */
export function productsPath(
  companyId: number,
  days: number,
  sort: Sort,
  {
    limit = PRODUCTS_PAGE_SIZE,
    offset = 0,
    q = "",
  }: { limit?: number; offset?: number; q?: string } = {},
) {
  const search = q.trim() ? `&q=${encodeURIComponent(q.trim())}` : "";
  return `${base(companyId)}/products?${periodParams(days)}&sort=${sort}&limit=${limit}&offset=${offset}${search}`;
}

/**
 * Один товар. `compare=previous` — по той же причине, что и у сводки: прошлое
 * окно режет сервер, а не браузер, иначе два периода разъедутся на границе
 * суток.
 */
export function productPath(companyId: number, productId: number, days: number) {
  return `${base(companyId)}/products/${productId}?${periodParams(days)}&compare=previous`;
}

export function productTimelinePath(
  companyId: number,
  productId: number,
  days: number,
) {
  return `${base(companyId)}/products/${productId}/timeline?${periodParams(days)}`;
}

export function videosPath(
  companyId: number,
  days: number,
  sort: VideoSort,
  limit = 20,
) {
  return `${base(companyId)}/videos?${periodParams(days)}&sort=${sort}&limit=${limit}`;
}

export function videoPath(companyId: number, videoId: number, days: number) {
  return `${base(companyId)}/videos/${videoId}?${periodParams(days)}`;
}

export function videoTimelinePath(
  companyId: number,
  videoId: number,
  days: number,
) {
  return `${base(companyId)}/videos/${videoId}/timeline?${periodParams(days)}`;
}

export function breakdownPath(
  companyId: number,
  days: number,
  dimension: Dimension,
  scope: Scope,
) {
  return `${base(companyId)}/breakdown?${periodParams(days)}&dimension=${dimension}&scope=${scope}`;
}

/**
 * 404 — отдельным типом: «такого объекта у вас нет» и «отчёты лежат» — разные
 * экраны, и свести их к одному «не удалось загрузить» значило бы предлагать
 * повторить запрос там, где повторять нечего.
 */
export class NotFoundError extends Error {}

/**
 * Запрос из браузера, общий для аналитики компании и специалиста.
 *
 * Через `apiFetch`, а не сырым `fetch`: он обновляет токен на 401 под общим
 * локом. Раньше здесь стоял свой `fetch` с уводом на /login по первому же 401,
 * и вернувшийся к уснувшему ноутбуку человек вылетал на вход вместо тихого
 * обновления куки. Исчерпанную сессию объявляет `auth-client`, и окно
 * `SessionGuard` предлагает войти заново, не теряя страницу.
 */
export async function getJson<T>(url: string): Promise<T> {
  const response = await apiFetch(url);
  if (!response) throw new Error(`${url} -> нет связи`);
  if (response.status === 404) throw new NotFoundError(url);
  if (!response.ok) throw new Error(`${url} -> ${response.status}`);
  return (await response.json()) as T;
}

export function fetchOverview(companyId: number, days: number) {
  return getJson<OverviewResponse>(overviewPath(companyId, days));
}

export function fetchTimeline(companyId: number, days: number, scope: Scope) {
  return getJson<TimelineResponse>(timelinePath(companyId, days, scope));
}

export function fetchProducts(
  companyId: number,
  days: number,
  sort: Sort,
  options: { limit?: number; offset?: number; q?: string } = {},
) {
  return getJson<ProductsResponse>(productsPath(companyId, days, sort, options));
}

export function fetchProduct(companyId: number, productId: number, days: number) {
  return getJson<ProductAnalyticsResponse>(productPath(companyId, productId, days));
}

export function fetchProductTimeline(
  companyId: number,
  productId: number,
  days: number,
) {
  return getJson<ProductTimelineResponse>(
    productTimelinePath(companyId, productId, days),
  );
}

export function fetchVideos(
  companyId: number,
  days: number,
  sort: VideoSort,
  limit?: number,
) {
  return getJson<VideosResponse>(videosPath(companyId, days, sort, limit));
}

export function fetchVideo(companyId: number, videoId: number, days: number) {
  return getJson<VideoAnalyticsResponse>(videoPath(companyId, videoId, days));
}

export function fetchVideoTimeline(
  companyId: number,
  videoId: number,
  days: number,
) {
  return getJson<VideoTimelineResponse>(videoTimelinePath(companyId, videoId, days));
}

export function fetchBreakdown(
  companyId: number,
  days: number,
  dimension: Dimension,
  scope: Scope,
) {
  return getJson<BreakdownResponse>(breakdownPath(companyId, days, dimension, scope));
}

/**
 * Названия городов для разреза. Список публичный и один на всех, поэтому
 * тянется целиком и один раз: разрез отдаёт id, а сопоставлять их по одному
 * значило бы столько запросов, сколько городов на экране.
 */
export async function fetchCityNames(): Promise<Record<string, string>> {
  const data = await getJson<{ cities: { id: number; name: string }[] }>(
    "/api/cities/",
  );
  return Object.fromEntries(
    (data.cities ?? []).map((city) => [String(city.id), city.name]),
  );
}
