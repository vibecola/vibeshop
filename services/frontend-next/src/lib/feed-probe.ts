/**
 * Проба ссылки: что мы прочитаем по ней, до создания источника (NEC-545).
 *
 * До неё узнать это можно было единственным способом: завести источник и
 * дождаться прогона. Компания 41 так и не поняла, работает ли общий фид, и
 * завела девять источников по одному на категорию, каждый с `delete_missing`.
 * Каждая синхронизация удаляла товары соседей. Плохой ответ на вопрос «а что
 * там внутри» стал причиной потери данных.
 *
 * Ручка ничего не пишет, поэтому её и можно звать сколько угодно раз.
 */

import { authedFetch } from "@/lib/auth-client";
import { pluralize } from "@/lib/catalog-import";
import type { ImportScope } from "@/lib/catalog-import-scope";
import { apiDetail, ImportApiError } from "@/lib/import-api";

export type ProbeSample = {
  sku: string;
  name: string;
  /** Строкой: 0.001 не должно приехать на экран как 0.0009999999. */
  price: string | null;
};

/**
 * Ответ пробы.
 *
 * Числа `null`, а не ноль, во всех неудачных исходах. «Товаров ноль» и «мы их
 * не считали» — разные новости, и вторая на месте первой отправит компанию
 * искать пропажу, которой нет.
 */
export type FeedProbe = {
  /**
   * Ссылка, про которую отвечали.
   *
   * Ответ приходит асинхронно, а в поле к этому времени может стоять уже
   * другая: без сверки экран показал бы числа чужого магазина.
   */
  url: string;
  /**
   * На какой вопрос это ответ.
   *
   * `format` — только «что это за формат», по первым килобайтам: дёшево и
   * быстро. `full` — с числами: качает фид целиком и разбирает его, до
   * полуминуты. Незнакомый формат до второго шага не доходит вовсе.
   */
  stage: "format" | "full";
  /** `null` — вопрос этого шага получил ответ. Остальные значения ниже. */
  reason: string | null;
  format: string | null;
  format_label: string | null;
  importer_slug: string | null;
  products: number | null;
  with_price: number | null;
  with_sku: number | null;
  /** Строки, которые не прочитались. Отдельно от `products`, а не в сумме. */
  skipped: number | null;
  without_price: number | null;
  without_sku: number | null;
  samples: ProbeSample[];
  /** Первые строки ответа: без образца разговор о незнакомом формате пуст. */
  head: string | null;
  message: string | null;
};

/** Причины отказа. Совпадают со строками `services/feed_probe.py`. */
export const PROBE_FETCH_FAILED = "fetch_failed";
export const PROBE_FETCH_RETRY = "fetch_retry";
export const PROBE_NOT_A_FEED = "not_a_feed";
export const PROBE_NO_PARSER = "no_parser";
export const PROBE_FORMAT_UNKNOWN = "format_unknown";
export const PROBE_UNREADABLE = "unreadable";
export const PROBE_EMPTY = "empty";
export const PROBE_BAD_URL = "bad_url";
export const PROBE_DRIVE_FOLDER = "drive_folder";

export async function probeFeedUrl(
  scope: ImportScope,
  url: string,
  options: { formatOnly?: boolean; signal?: AbortSignal } = {},
): Promise<FeedProbe> {
  const { formatOnly = false, signal } = options;
  const response = await authedFetch(scope.probeEndpoint, {
    method: "POST",
    json: { url, format_only: formatOnly },
    signal,
  });
  if (!response) throw new ImportApiError("Не удалось связаться с сервером.");
  if (!response.ok) {
    throw new ImportApiError(
      await apiDetail(response, "Не удалось проверить ссылку."),
      response.status,
    );
  }
  return (await response.json()) as FeedProbe;
}

/** Что делать с этим ответом: сохранять или чинить ссылку. */
export type ProbeExit = "save" | "fix";

export type ProbeVerdict = {
  tone: "ok" | "warn" | "error";
  title: string;
  text: string;
  exit: ProbeExit;
};

/**
 * Ответ пробы человеческими словами и один вывод из него.
 *
 * Разводить исходы по двум выходам, а не по девяти причинам, — не упрощение:
 * выход это то единственное, что человеку сейчас надо сделать. Сами причины
 * при этом не схлопываются: у каждой свои слова, и «по ссылке страница
 * магазина» никогда не превратится в «незнакомый формат». Первое чинится
 * другой ссылкой, второе таблицей.
 */
export function probeVerdict(
  probe: FeedProbe,
  options: { counting?: boolean } = {},
): ProbeVerdict {
  switch (probe.reason) {
    case null:
      // Первый шаг отвечает только про формат, и говорить «нашли 0 товаров»
      // тут было бы враньём: их ещё не считали.
      return probe.stage === "format"
        ? {
            tone: "ok",
            title: `Узнали формат: ${probe.format_label ?? "он нам знаком"}`,
            // Формат узнаётся сам, ещё до нажатия, и товары в этот момент
            // никто не считает. «Считаем товары…» обещало бы там работу,
            // которая не идёт.
            text: options.counting ? "Считаем товары…" : "",
            exit: "save",
          }
        : {
            tone: "ok",
            title: "Ссылка рабочая",
            text: readable(probe),
            exit: "save",
          };
    case PROBE_EMPTY:
      return {
        tone: "warn",
        title: "Ссылка открылась, товаров в ней нет",
        text: "Файл читается, но он пустой. Проверьте, что выгрузка собралась и в ней есть товары.",
        exit: "save",
      };
    case PROBE_NOT_A_FEED:
      return {
        tone: "error",
        title: "Это страница сайта, а не выгрузка",
        text: "По ссылке лежит обычная страница магазина. Нужен адрес файла выгрузки: он обычно заканчивается на .xml или .yml.",
        exit: "fix",
      };
    case PROBE_NO_PARSER:
      return {
        tone: "error",
        title: `Узнали формат: ${probe.format_label ?? "он нам знаком"}`,
        text: "Такую выгрузку по ссылке мы пока не читаем. По ссылке работают каталог Tilda и YML-файл. Товары можно загрузить таблицей.",
        exit: "fix",
      };
    case PROBE_FORMAT_UNKNOWN:
      return {
        tone: "error",
        title: "Мы такой формат ещё не знаем",
        text: "Файл открылся, но что в нём лежит, мы не поняли. По ссылке работают каталог Tilda и YML-файл. Товары можно загрузить таблицей.",
        exit: "fix",
      };
    case PROBE_UNREADABLE:
      return {
        tone: "error",
        title: "Формат наш, а файл не читается",
        text: "Выгрузка собралась с ошибкой. Покажите строку ниже тому, кто её делает.",
        exit: "fix",
      };
    case PROBE_FETCH_RETRY:
      return {
        tone: "error",
        title: "Сейчас не открылось",
        text: "Сайт не ответил вовремя. Попробуйте ещё раз через минуту.",
        exit: "fix",
      };
    case PROBE_BAD_URL:
      return {
        tone: "error",
        title: "В ссылке чего-то не хватает",
        text: "Скопируйте адрес выгрузки целиком, вместе со всем, что идёт после знака вопроса.",
        exit: "fix",
      };
    case PROBE_DRIVE_FOLDER:
      return {
        tone: "warn",
        title: "Это папка Google Диска",
        text: "Такие выгрузки подключает поддержка. Напишите нам, и мы всё настроим.",
        exit: "fix",
      };
    default:
      return {
        tone: "error",
        title: "Ссылка не открылась",
        text: "Проверьте адрес. Файл должен открываться в браузере без пароля.",
        exit: "fix",
      };
  }
}

/**
 * Ответ сервера дословно, если он есть.
 *
 * Отдельной строкой, а не внутри нашей фразы. Тексты качалки и парсеров писаны
 * нашим словарём («фид вернул 403»), и вклеенные в предложение для компании
 * они звучат как обвинение на чужом языке. Как улика они при этом незаменимы:
 * «В YML отсутствует элемент <offers>» человек перешлёт поставщику, и тот
 * поймёт с первого раза.
 */
export function probeDetail(probe: FeedProbe): string | null {
  if (!probe.message) return null;
  return probe.message.charAt(0).toUpperCase() + probe.message.slice(1);
}

/**
 * Числа удачной пробы одной фразой.
 *
 * Прочитанные и непрочитанные строки называются раздельно. «Нашли 202 товара»
 * на фиде из 223 — правда, из которой компания сделает неверный вывод, а
 * сложенные в одно число они обещали бы 223 приехавших товара.
 */
function readable(probe: FeedProbe): string {
  const parts = [`Нашли ${plural(probe.products ?? 0)}.`];

  if (probe.with_price !== null && probe.with_price < (probe.products ?? 0)) {
    parts.push(`Цена есть у ${probe.with_price}.`);
  }
  if (probe.with_sku !== null && probe.with_sku < (probe.products ?? 0)) {
    parts.push(`Артикул есть у ${probe.with_sku}.`);
  }
  if (probe.skipped) {
    const why =
      probe.without_price === probe.skipped
        ? " У них не заполнена цена."
        : probe.without_sku === probe.skipped
          ? " У них не заполнен артикул."
          : "";
    parts.push(`Ещё ${plural(probe.skipped)} прочитать не вышло.${why}`);
  }
  return parts.join(" ");
}

function plural(count: number): string {
  return `${count} ${pluralize(count, ["товар", "товара", "товаров"])}`;
}

/**
 * Ответ про СОДЕРЖИМОЕ, а не про доступность ссылки.
 *
 * Формат экран узнаёт сам, пока ссылку вставляют, и говорить в этот момент
 * «ссылка не открылась» нельзя: в поле может лежать недописанный адрес, и
 * человек прочитает нашу поспешность как свою ошибку. Про формат, страницу
 * магазина и папку Диска сказать при этом можно: это ответы про то, что лежит
 * по адресу, и раньше они не приходят.
 */
export function tellsFormat(probe: FeedProbe): boolean {
  return (
    probe.reason === null ||
    probe.reason === PROBE_NO_PARSER ||
    probe.reason === PROBE_FORMAT_UNKNOWN ||
    probe.reason === PROBE_NOT_A_FEED ||
    probe.reason === PROBE_DRIVE_FOLDER
  );
}

/**
 * Похоже ли на адрес настолько, чтобы идти за ним на сервер самим.
 *
 * Порог низкий намеренно: это не проверка ссылки, а отсечка на «за этим ещё
 * нечего идти». Проверяет ссылку сервер, и он же единственный, кто знает
 * правду. Без схемы не пропускаем: `AnyUrl` на той стороне ответит `bad_url`,
 * а молчаливый отказ на каждый набранный символ это запрос впустую.
 */
export function looksLikeFeedUrl(url: string): boolean {
  if (!/^https?:\/\//i.test(url)) return false;
  try {
    const host = new URL(url).hostname;
    return host.includes(".") && !host.startsWith(".") && !host.endsWith(".");
  } catch {
    return false;
  }
}
