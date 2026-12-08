import { serverMultiSearch } from "./search-server";

/**
 * Счётчики «Уже в Благоустрое» для серверного рендера главной — порт
 * services/frontend/home_stats.py.
 *
 * Зачем вообще на сервере: единственные цифры на странице раньше появлялись
 * только после ответа Typesense в браузере, то есть краулеры и языковые модели
 * не видели на главной ни одного числа. Статистика же ровно то, что они охотнее
 * всего цитируют.
 *
 * Почему это не бьёт по TTFB: у главной стоит `revalidate`, поэтому в сеть
 * ходит не запрос посетителя, а фоновая перерисовка страницы раз в час —
 * ровно та же схема, что фоновая задача в FastAPI, только средствами Next.
 * Посетитель всегда получает готовый HTML из кэша.
 *
 * Пока чисел нет (первая сборка, поиск недоступен) возвращается null: секция
 * тогда скрыта, и её как раньше дорисовывает home-beta.js. Показывать нули
 * вместо неизвестного нельзя — «0 компаний» это не «мы ещё не посчитали».
 */

export const STAT_KEYS = ["companies", "experts", "masters", "products"] as const;
export type StatKey = (typeof STAT_KEYS)[number];

export type HomeStat = { value: string; label: string };
export type HomeStats = Record<StatKey, HomeStat>;

const FETCH_TIMEOUT_MS = 5000;

function plural(count: number, one: string, few: string, many: string): string {
  const mod10 = count % 10;
  const mod100 = count % 100;
  if (mod10 === 1 && mod100 !== 11) return one;
  if (mod10 >= 2 && mod10 <= 4 && !(mod100 >= 12 && mod100 <= 14)) return few;
  return many;
}

/**
 * 6566 → «6 500+ товаров».
 *
 * Округление вниз до сотен и склонение по показанному числу повторяют
 * home-beta.js: иначе после подстановки на клиенте цифры прыгали бы на глазах
 * у посетителя. Разделитель — неразрывный пробел, как в toLocaleString('ru-RU').
 */
function format(count: number, one: string, few: string, many: string): HomeStat {
  let shown = count;
  let suffix = "";
  if (count >= 1000) {
    shown = Math.floor(count / 100) * 100;
    suffix = "+";
  }
  return {
    value: shown.toString().replace(/\B(?=(\d{3})+(?!\d))/g, " ") + suffix,
    label: plural(shown, one, few, many),
  };
}

export async function getHomeStats(): Promise<HomeStats | null> {
  try {
    const results = await serverMultiSearch(
      "/api/search/key/widget",
      // per_page=0: нужны только счётчики, сами документы не нужны.
      [
        { collection: "specialists", q: "*", per_page: 0, facet_by: "role" },
        { collection: "companies", q: "*", per_page: 0 },
        { collection: "products", q: "*", per_page: 0 },
      ],
      FETCH_TIMEOUT_MS,
    );
    if (!results) return null;

    const specialists = results[0] as {
      facet_counts?: Array<{ counts?: Array<{ value: string; count: number }> }>;
    };
    const byRole = new Map(
      (specialists.facet_counts?.[0]?.counts ?? []).map((f) => [f.value, f.count]),
    );

    const counts = {
      companies: (results[1] as { found?: number }).found ?? 0,
      experts: byRole.get("expert") ?? 0,
      masters: byRole.get("master") ?? 0,
      products: (results[2] as { found?: number }).found ?? 0,
    };
    if (!Object.values(counts).some((n) => n > 0)) return null;

    return {
      companies: format(counts.companies, "компания", "компании", "компаний"),
      experts: format(counts.experts, "эксперт", "эксперта", "экспертов"),
      masters: format(counts.masters, "мастер", "мастера", "мастеров"),
      products: format(counts.products, "товар", "товара", "товаров"),
    };
  } catch {
    // Не смогли — не страшно: секцию дорисует home-beta.js. Ронять из-за этого
    // рендер главной нельзя.
    return null;
  }
}
