/**
 * Аналитика: два набора на один вопрос.
 *
 * Весь смысл этих фикстур в разнице между «событий не было» и «посчитать не
 * удалось». Первое — честный ноль, второе — `null`, и на экране они обязаны
 * выглядеть по-разному: `0` там, где сервер сказал `null`, это ложь в самом
 * заметном месте кабинета.
 *
 * Поля и их обнуляемость взяты из типов в `src/lib/analytics.ts`, которые
 * руками держат в согласии с `api-server/app/models/company_analytics.py`.
 * Всё, что там помечено `| null`, здесь имеет вариант с `null`: иначе набор
 * сторожил бы только половину договора, причём лёгкую.
 */

const period = { date_from: "2026-08-10", date_to: "2026-09-08", days: 30 };

const uniques = {
  devices_per_day_avg: 120,
  devices_per_day_max: 210,
  users_per_day_avg: 18,
  users_per_day_max: 31,
  accounts_per_day_avg: 44,
  accounts_per_day_max: 77,
};

/* --------------------------------------------------------------- */
/* Всё посчиталось                                                  */
/* --------------------------------------------------------------- */

const profile = {
  card_impressions: 4200,
  views: 630,
  ctr: 0.15,
  contacts_clicks: 84,
  favorites_added: 51,
  favorites_removed: 7,
  checkout_started: 22,
  uniques,
};

const products = {
  objects: 240,
  published: 231,
  drafts: 9,
  card_impressions: 18400,
  views: 2760,
  ctr: 0.15,
  add_to_cart: 305,
  favorites_added: 410,
  cart_rate: 0.11,
};

const videoPosts = {
  objects: 12,
  card_impressions: 3100,
  views: 940,
  ctr: 0.3,
  video_impressions: 1500,
  watch_time_ms: 4_500_000,
  completions: 260,
  retention: 0.42,
};

const orders = { count: 18, total_kopecks: 4_560_000 };

const funnel = [
  { key: "impressions", label: "Показы карточек", value: 18400, rate_from_previous: null },
  { key: "views", label: "Открытия карточек", value: 2760, rate_from_previous: 0.15 },
  { key: "add_to_cart", label: "Кладут в корзину", value: 305, rate_from_previous: 0.11 },
  { key: "checkout", label: "Начали оформление", value: 22, rate_from_previous: 0.07 },
];

export const overview = {
  period,
  data_source_note: "Данные приложения",
  profile,
  products,
  video_posts: videoPosts,
  funnel,
  orders,
  by_source: { profile_open: { search: 320, feed: 210 } },
  previous: {
    period: { date_from: "2026-07-11", date_to: "2026-08-09", days: 30 },
    profile,
    products,
    video_posts: videoPosts,
    orders,
  },
};

export const timeline = {
  points: Array.from({ length: 7 }, (_, index) => ({
    day: `2026-09-0${index + 1}`,
    card_impressions: 600 + index * 12,
    views: 90 + index,
    contacts_clicks: 12,
    add_to_cart: 10,
    checkout_started: 1,
    watch_time_ms: 150_000,
  })),
};

export const productList = {
  total: 2,
  items: [
    {
      product_id: 101,
      name: "Стол дубовый «Ясень»",
      sku: "ST-1201",
      price: 1_890_000,
      unit: "шт",
      image_url: null,
      card_impressions: 2400,
      views: 360,
      ctr: 0.15,
      add_to_cart: 40,
      cart_rate: 0.11,
      favorites_added: 55,
    },
    {
      // Товар, которого не показывали ни разу: доля открытий у него `null`,
      // потому что делить не на что. Это не «плохой товар», это «неизвестно».
      product_id: 102,
      name: "Стул венский",
      sku: "ST-1802",
      price: 490_000,
      unit: "шт",
      image_url: null,
      card_impressions: 0,
      views: 0,
      ctr: null,
      add_to_cart: 0,
      cart_rate: null,
      favorites_added: 0,
    },
  ],
};

export const videoList = {
  items: [
    {
      video_post_id: 7,
      title: "Сборка стола",
      cover_url: null,
      duration_ms: 42_000,
      is_published: true,
      card_impressions: 900,
      video_impressions: 400,
      views: 170,
      retention: 0.43,
      completions: 60,
      watch_time_ms: 900_000,
    },
  ],
};

export function breakdown(dimension, scope) {
  return {
    period,
    scope,
    dimension,
    total: [
      { value: "1", count: 140 },
      { value: "2", count: 60 },
    ],
    by_action: { profile_open: [{ value: "1", count: 90 }] },
  };
}

export const cities = { cities: [{ id: 1, name: "Ростов-на-Дону" }, { id: 2, name: "Москва" }] };

/* --------------------------------------------------------------- */
/* Посчитать не удалось                                             */
/* --------------------------------------------------------------- */

/**
 * Тот же ответ, но каждое обнуляемое поле — `null`.
 *
 * Событий при этом НЕ ноль: показы и открытия на месте. Так и бывает в
 * действительности — показов слишком мало, чтобы доля что-то значила, и сервер
 * честно отказывается её считать. Набор с нулями во всех полях этот случай не
 * поймал бы вовсе: там `0` был бы правдой.
 */
const unknownProfile = { ...profile, ctr: null, uniques: null };
const unknownProducts = { ...products, ctr: null, cart_rate: null };
const unknownVideoPosts = { ...videoPosts, ctr: null, retention: null };

export const overviewUnknown = {
  ...overview,
  profile: unknownProfile,
  products: unknownProducts,
  video_posts: unknownVideoPosts,
  funnel: funnel.map((step) => ({ ...step, rate_from_previous: null })),
  // Сравнивать не с чем: у компании нет прошлого периода, и стрелка «+12%»
  // здесь была бы выдумана из ничего.
  previous: null,
};

export const productListUnknown = {
  total: 1,
  items: [{ ...productList.items[0], ctr: null, cart_rate: null }],
};

export const videoListUnknown = {
  items: [{ ...videoList.items[0], retention: null }],
};
