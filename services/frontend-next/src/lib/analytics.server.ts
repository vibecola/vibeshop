import { apiGetAuthed } from "./api";
import {
  DEFAULT_DAYS,
  INITIAL_AUDIENCE,
  INITIAL_SCOPE,
  INITIAL_SORT,
  INITIAL_VIDEO_SORT,
  VIDEO_PREVIEW_LIMIT,
  breakdownPath,
  overviewPath,
  productPath,
  productTimelinePath,
  productsPath,
  timelinePath,
  videoPath,
  videoTimelinePath,
  videosPath,
  type BreakdownResponse,
  type InitialAnalytics,
  type InitialProduct,
  type InitialVideo,
  type OverviewResponse,
  type ProductAnalyticsResponse,
  type ProductTimelineResponse,
  type ProductsResponse,
  type TimelineResponse,
  type VideoAnalyticsResponse,
  type VideoTimelineResponse,
  type VideosResponse,
} from "./analytics";

/**
 * Первые кадры экранов аналитики, собранные на сервере.
 *
 * Раньше все запросы делал браузер: страница приезжала пустой, и только потом
 * шли походы через nginx — то есть человек сначала видел скелетоны, а числа
 * получал на круг позже. Авторизованный серверный фетч тут уже есть
 * (`apiGetAuthed` кладёт куку сессии руками), так что первый кадр собирается
 * до отдачи HTML, а браузер догружает только то, что человек переключил сам.
 *
 * Ошибку наружу не бросаем. `unavailable` здесь — это либо лежащий api-server,
 * либо 503 от самого сервиса аналитики (он не критичный путь и падает именно
 * так). Оба случая на экране выглядят одинаково — «аналитика временно
 * недоступна», — и ни один не повод отдать вместо страницы ошибку: товары,
 * заказы и профиль в кабинете работают.
 *
 * Этот модуль ходит в `next/headers` за кукой и в клиентский бандл попасть не
 * может — клиент импортирует только типы и константы из `analytics.ts`.
 */

type CityRow = { id: number; name: string };

/**
 * Имена городов для значений разреза.
 *
 * Разрез отдаёт id города строкой (в него уезжает `X-City-Id` — выбранный в
 * приложении город, не геолокация), а имя знает только каталог. Список тянется
 * целиком одним запросом, но наружу отдаются ТОЛЬКО встреченные id: городов в
 * справочнике сотни, и класть их все в HTML ради пяти строк на экране незачем.
 */
async function loadCityNames(
  values: string[],
): Promise<Record<string, string>> {
  const wanted = new Set(values.filter(Boolean));
  if (!wanted.size) return {};

  const list = await apiGetAuthed<{ cities: CityRow[] }>("/api/cities/");
  const out: Record<string, string> = {};
  for (const city of list.data?.cities ?? []) {
    const key = String(city.id);
    if (wanted.has(key)) out[key] = city.name;
  }
  return out;
}

export async function loadInitialAnalytics(
  companyId: number | null,
  days: number = DEFAULT_DAYS,
): Promise<InitialAnalytics> {
  const empty: InitialAnalytics = {
    overview: null,
    timeline: null,
    products: null,
    videos: null,
    contacts: null,
    contactMethods: null,
    contactActions: null,
    audience: null,
    cityNames: {},
    failed: false,
  };

  // Без company_id ручкам нечего проверять: владение считается по нему, и
  // варианта «моя компания» у них нет.
  if (!companyId) return empty;

  const [
    overview,
    timeline,
    products,
    videos,
    contacts,
    contactMethods,
    contactActions,
    audience,
  ] = await Promise.all([
    // Сравнение с прошлым периодом приезжает внутри сводки (?compare=previous),
    // а не вторым запросом за сдвинутым окном: так два периода не разъедутся.
    apiGetAuthed<OverviewResponse>(overviewPath(companyId, days)),
    apiGetAuthed<TimelineResponse>(timelinePath(companyId, days, INITIAL_SCOPE)),
    apiGetAuthed<ProductsResponse>(productsPath(companyId, days, INITIAL_SORT)),
    apiGetAuthed<VideosResponse>(
      videosPath(companyId, days, INITIAL_VIDEO_SORT, VIDEO_PREVIEW_LIMIT),
    ),
    // Контакты — по объекту «компания»: нажимают на них в её карточке.
    // Три измерения, а не одно: «по какому контакту», «каким каналом» и «что
    // сделали» складывать между собой нельзя — одно нажатие попадает во все.
    //
    // `contact` и `contact_method` запрашиваются оба, хотя на экране остаётся
    // один: первый точнее (подпись из профиля), но приходит только со сборок,
    // которые шлют `contact_id`, и без второго карточка была бы пустой у всех
    // остальных.
    apiGetAuthed<BreakdownResponse>(
      breakdownPath(companyId, days, "contact", "profile"),
    ),
    apiGetAuthed<BreakdownResponse>(
      breakdownPath(companyId, days, "contact_method", "profile"),
    ),
    apiGetAuthed<BreakdownResponse>(
      breakdownPath(companyId, days, "contact_action", "profile"),
    ),
    // Города и платформы — по товарам: там основная масса показов, а профиль
    // компании открывают заметно реже, и разрез по нему был бы уже.
    apiGetAuthed<BreakdownResponse>(
      breakdownPath(companyId, days, INITIAL_AUDIENCE, "products"),
    ),
  ]);

  const cityNames =
    INITIAL_AUDIENCE === "city"
      ? await loadCityNames(
          (audience.data?.total ?? []).map((row) => row.value),
        )
      : {};

  return {
    overview: overview.data,
    timeline: timeline.data,
    products: products.data,
    // Врезки — украшение сводки: без них экран живёт, поэтому их неудача не
    // поднимает `failed` и не подменяет собой числа наверху.
    videos: videos.data,
    contacts: contacts.data,
    contactMethods: contactMethods.data,
    contactActions: contactActions.data,
    audience: audience.data,
    cityNames,
    failed: overview.status === "unavailable",
  };
}

/** Первый кадр страницы одного товара. `null` в `product` — товар не наш или его нет. */
export async function loadInitialProduct(
  companyId: number,
  productId: number,
  days: number = DEFAULT_DAYS,
): Promise<InitialProduct> {
  const [product, timeline] = await Promise.all([
    apiGetAuthed<ProductAnalyticsResponse>(
      productPath(companyId, productId, days),
    ),
    apiGetAuthed<ProductTimelineResponse>(
      productTimelinePath(companyId, productId, days),
    ),
  ]);

  return {
    product: product.data,
    timeline: timeline.data,
    // 404 — это «товара нет или он не ваш», и страница обязана отдать 404, а
    // не «отчёты недоступны» с кнопкой повтора: повторять там нечего.
    notFound: product.status === "not_found",
    failed: product.status === "unavailable",
  };
}

/** Первый кадр страницы одного ролика. */
export async function loadInitialVideo(
  companyId: number,
  videoId: number,
  days: number = DEFAULT_DAYS,
): Promise<InitialVideo> {
  const [video, timeline] = await Promise.all([
    apiGetAuthed<VideoAnalyticsResponse>(videoPath(companyId, videoId, days)),
    apiGetAuthed<VideoTimelineResponse>(
      videoTimelinePath(companyId, videoId, days),
    ),
  ]);

  return {
    video: video.data,
    timeline: timeline.data,
    notFound: video.status === "not_found",
    failed: video.status === "unavailable",
  };
}

/**
 * Первый кадр страницы «Все товары».
 *
 * Без поиска и с нулевым смещением: страница открывается всегда с начала
 * списка, а запрос человек вводит уже в браузере — держать его в адресе значило
 * бы отдавать серверу кадр, который тут же будет заменён.
 */
export async function loadInitialProductsList(
  companyId: number,
  days: number = DEFAULT_DAYS,
): Promise<{ products: ProductsResponse | null; failed: boolean }> {
  const products = await apiGetAuthed<ProductsResponse>(
    productsPath(companyId, days, INITIAL_SORT),
  );
  return { products: products.data, failed: products.status === "unavailable" };
}

/** Первый кадр полного списка роликов. */
export async function loadInitialVideos(
  companyId: number,
  days: number = DEFAULT_DAYS,
): Promise<{ videos: VideosResponse | null; failed: boolean }> {
  const videos = await apiGetAuthed<VideosResponse>(
    videosPath(companyId, days, INITIAL_VIDEO_SORT),
  );
  return { videos: videos.data, failed: videos.status === "unavailable" };
}
