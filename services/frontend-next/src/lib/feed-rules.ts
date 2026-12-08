/**
 * Правила источника — типы, запросы и подписи (NEC-547).
 *
 * Правило это соглашение конкретного магазина: где у него лежит цена, что
 * считать осью варианта, с каких складов брать остаток, откуда артикул. Слаг
 * отвечает на вопрос «какого формата выгрузка», правило — «как этот магазин
 * им пользуется», и раньше второе решалось покомпанийным форком парсера, то
 * есть выкладкой.
 *
 * Лежит отдельным файлом: правило принадлежит ИСТОЧНИКУ, и ставят его из
 * карточки источника в админке.
 *
 * Ставит правило админ, а не компания: выбор поля это часть разговора о том,
 * что у магазина в выгрузке, а не настройка вроде интервала.
 *
 * Источник: `GET /api/import/admin/feeds/{id}/rule-suggestions` и
 * `PATCH /api/import/admin/feeds/{id}/rules`.
 */

import { apiFetch } from "./auth-client";

export class FeedRuleError extends Error {
  status?: number;

  constructor(message: string, status?: number) {
    super(message);
    this.name = "FeedRuleError";
    this.status = status;
  }
}

async function detail(response: Response, fallback: string): Promise<string> {
  const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
  const text = body?.detail;
  return typeof text === "string" && text.trim() ? text : fallback;
}

/** Один товар из предпросмотра: им человек сверяет найденное с витриной. */
export type RuleSample = {
  sku: string;
  name: string;
  price: string;
  /**
   * Прежняя цена, если правило её не добавило, а поменяло (типы цен 1С).
   * «Было 500, стало 900» проверяется по витрине, а просто «900» ни о чём не
   * говорит.
   */
  price_before: string | null;
  /** Цена «от»: товар под заказ, и покупатель увидит её с этим префиксом. */
  is_custom: boolean;
};

export type RuleSuggestion = {
  rules: Record<string, unknown>;
  total: number;
  with_price_now: number;
  with_price_after: number;
  adds: number;
  /**
   * Сколько товаров получат ДРУГУЮ цену. У Tilda обычно ноль (правило цену
   * добавляет), у 1С — главное число: цена есть у всех, вопрос лишь чья.
   */
  changes: number;
  /** Не «правило всё чинит», а «после него останется столько-то». */
  still_without_price: number;
  /**
   * Название типа цены, как его назвал сам магазин, и сколько товаров его
   * несут. Только у 1С: у Tilda выбирать не из чего, шаблон один.
   *
   * `covers: 0` — тип объявлен в справочнике, а цен по нему нет ни у одного
   * товара («Закупочная» встречается постоянно). Выбрав такой вслепую, админ
   * обнулил бы каталог, поэтому число обязано быть на экране.
   */
  name: string | null;
  covers: number | null;
  samples: RuleSample[];
};

/**
 * Склад выгрузки 1С как вариант, а не как подсказка.
 *
 * Тип цены магазин выбирает один, а складов держит сколько угодно, и «Витрина
 * + Магазин на Ленина» — обычный ответ. Поэтому сервер отдаёт список с
 * числами, а правило собирается из галочек здесь.
 *
 * `name` пуст, когда склад встречается в остатках, но в справочнике не
 * объявлен. Умолчать о таком нельзя: остаток фильтруется по ид из остатков, и
 * часть суммы иначе не собрать ни одним сочетанием галочек.
 */
export type WarehouseOption = {
  id: string;
  name: string | null;
  products: number;
  /** Строкой: 0.001 кг не должен доехать до экрана как 0.0009999999. */
  quantity: string;
};

/**
 * Поле артикула и сколько товаров его несут.
 *
 * Товар без артикула не загружается вовсе, поэтому `covers` меньше `total` —
 * это не «часть данных беднее», а «столько товаров не появится в каталоге».
 */
export type SkuFieldOption = {
  source: string;
  covers: number;
  total: number;
};

export type RuleSuggestions = {
  feed_source_id: string;
  current_rules: Record<string, unknown>;
  suggestions: RuleSuggestion[];
  /**
   * Склады и поля артикула стоят отдельно от подсказок по цене: правило склада
   * цену не меняет, и пройдя через тот же предпросмотр, оно показало бы
   * «изменится у 0» — то есть убедило бы админа, что не работает.
   */
  warehouses: WarehouseOption[];
  sku_fields: SkuFieldOption[];
  /**
   * Почему предлагать нечего. Пустой список без причины экран прочитать не
   * может: «фид ещё не качали», «фид не разбирается вовсе» и «всё и так в
   * порядке» — три разных ответа с тремя разными следующими шагами.
   */
  reason: "no_feed" | "unreadable" | "nothing_to_offer" | null;
};

export const RULE_REASONS: Record<string, string> = {
  no_feed: "Фид ещё ни разу не скачивался: подбирать не по чему.",
  unreadable: "Фид не разбирается вовсе. Это про формат, и правило его не чинит.",
  nothing_to_offer: "Известные правила ничего не добавляют: цены на месте.",
};

/** Название склада, как его назвал магазин. Не объявлен в справочнике — ид. */
export function warehouseLabel(warehouse: WarehouseOption): string {
  return warehouse.name || warehouse.id;
}

/**
 * Остаток в штуках с разрядами.
 *
 * Приезжает строкой десятичного числа: товар может лежать метрами и
 * килограммами, и «0.001» округлять до целого нельзя. Дробную часть
 * показываем, только если она есть.
 */
export function quantityLabel(quantity: string): string {
  const value = Number(quantity);
  if (!Number.isFinite(value)) return quantity;
  return value.toLocaleString("ru-RU", { maximumFractionDigits: 3 });
}

/** Что предложить источнику. Ничего не меняет: считается по скачанному фиду. */
export async function fetchRuleSuggestions(
  feedSourceId: string,
): Promise<RuleSuggestions> {
  const response = await apiFetch(
    `/api/import/admin/feeds/${feedSourceId}/rule-suggestions`,
  );
  if (!response) throw new FeedRuleError("Не удалось связаться с сервером.");
  if (!response.ok) {
    throw new FeedRuleError(
      await detail(response, "Не удалось подобрать правило."),
      response.status,
    );
  }
  const data = (await response.json()) as RuleSuggestions;
  return {
    ...data,
    suggestions: Array.isArray(data.suggestions) ? data.suggestions : [],
    warehouses: Array.isArray(data.warehouses) ? data.warehouses : [],
    sku_fields: Array.isArray(data.sku_fields) ? data.sku_fields : [],
  };
}

/** Записать правило на источник. Это и есть «без выкладки». */
export async function saveFeedRules(
  feedSourceId: string,
  rules: Record<string, unknown>,
): Promise<void> {
  const response = await apiFetch(`/api/import/admin/feeds/${feedSourceId}/rules`, {
    method: "PATCH",
    body: { rules },
  });
  if (!response) throw new FeedRuleError("Не удалось связаться с сервером.");
  if (!response.ok) {
    throw new FeedRuleError(
      await detail(response, "Не удалось включить правило."),
      response.status,
    );
  }
}

/** Человеческое имя правила: в интерфейсе не должно быть ключей JSON. */
export function ruleLabel(
  rules: Record<string, unknown>,
  name?: string | null,
): string {
  if ("price_from_descr" in rules) return "Брать цену из краткого описания («от N ₽»)";
  if ("edition_axes" in rules) return "Различать варианты по опциям товара";
  // Тип цены называет сам магазин: «Интернет-магазин», «Опт 1». Показывать
  // вместо этого GUID из 1С бессмысленно — по нему человек ничего не решит.
  if ("price_type" in rules) return name ? `Тип цены «${name}»` : "Другой тип цены";
  if ("stock" in rules) return "Считать остаток не по всем складам";
  if ("sku_field" in rules) return "Брать артикул из другого поля";
  return Object.keys(rules).join(", ");
}

/**
 * Цена из примера в рублях с разрядами.
 *
 * Приезжает она строкой десятичного числа («120000»), а не копейками, поэтому
 * общий `money()` тут не подходит: он делит на сто. Разряды нужны, чтобы
 * человек мог сверить число с витриной глазами — «120000» и «12000»
 * различаются одним взглядом только с пробелами.
 */
export function rublesLabel(price: string): string {
  const value = Number(price);
  if (!Number.isFinite(value)) return `${price} ₽`;
  return `${value.toLocaleString("ru-RU")} ₽`;
}
