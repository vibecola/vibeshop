import { INTERNAL_API_BASE_URL } from "./env";

/**
 * Поиск по Typesense с сервера: ключ у api-server, запрос в узел напрямую.
 *
 * Браузерный `lib/typesense.ts` сюда не годится: он берёт ключ через
 * `apiFetch`, то есть через куку сессии и адрес страницы, а у серверного рендера
 * нет ни того ни другого. Здесь ключ просится по внутреннему адресу api-server.
 *
 * **Ключ кешируется в модуле до конца срока минус минута.** Выдачу ключей
 * api-server ограничивает шестьюдесятью в минуту с одного адреса, а адрес у
 * всего этого сервиса один. Страницы статей пересобираются по одной на каждый
 * истёкший кэш, и краулер, обходящий сотню статей, без кэша ключа упёрся бы в
 * этот предел за минуту: блок «Другие статьи» пропал бы молча.
 *
 * Отказ узла сбрасывает ключ. Часы и перезапуск Typesense убивают ключ раньше
 * срока, и повторять запрос с мёртвым ключом до конца часа незачем.
 *
 * Ключи здесь только публичные: оба ограничены `is_public:true` и выдаются
 * кому угодно. Ключ кабинета на сервере не нужен и в общий кэш модуля попадать
 * не должен.
 */

export type ServerKeyPath = "/api/search/key" | "/api/search/key/widget";

type CachedKey = { key: string; nodeUrl: string; expiresAt: number };

const keys = new Map<ServerKeyPath, CachedKey>();

async function searchKey(path: ServerKeyPath, signal: AbortSignal): Promise<CachedKey | null> {
  const cached = keys.get(path);
  if (cached && Date.now() / 1000 < cached.expiresAt - 60) return cached;

  const response = await fetch(`${INTERNAL_API_BASE_URL}${path}`, { signal });
  if (!response.ok) return null;
  const data = (await response.json()) as {
    key?: string;
    node_url?: string;
    expires_at?: number;
  };
  if (!data?.key || !data?.node_url) return null;
  const fresh = {
    key: data.key,
    nodeUrl: data.node_url.replace(/\/+$/, ""),
    // Без срока ключ живёт до первого отказа узла, а не вечно: отказ его сбросит.
    expiresAt: typeof data.expires_at === "number" ? data.expires_at : Infinity,
  };
  keys.set(path, fresh);
  return fresh;
}

const LIST_PAGE_SIZE = 250;

/**
 * Потолок адресов одного раздела. Файл карты сайта вмещает 50 000 адресов, и
 * запас оставлен под страницы и соседний раздел. Когда разделы упрутся в
 * предел, карта станет индексом из нескольких файлов.
 */
const LIST_MAX_ITEMS = 45_000;

/**
 * Сколько страниц раздела запрашивать одновременно. Товаров 26 тысяч — это
 * больше ста страниц по 250, и подряд они шли дольше 30 секунд: nginx обрывал
 * первый после выката запрос `sitemap.xml` с 504 (декабрь 2026). Восемь в
 * полёте укладывают раздел в несколько секунд и не давят на узел поиска.
 */
const LIST_CONCURRENCY = 8;

/**
 * Адреса всех публичных записей коллекции — для карты сайта.
 *
 * `null` — поиск не ответил на первой же странице. Обрыв на середине отдаёт то,
 * что успели собрать: адрес, пропавший из карты, из индекса от этого не
 * выпадает. Фильтр `is_public:true` зашит в сам публичный ключ.
 *
 * Первая страница называет `found`, остальные запрашиваются параллельно и
 * складываются по номеру страницы, так что порядок адресов тот же, что был при
 * обходе подряд.
 */
export async function listPublicPaths(options: {
  collection: string;
  titleField: string;
  pathOf: (id: number, title: string) => string;
  timeoutMs: number;
}): Promise<string[] | null> {
  const fetchPage = async (page: number) => {
    const results = await serverMultiSearch(
      "/api/search/key",
      [
        {
          collection: options.collection,
          q: "*",
          per_page: LIST_PAGE_SIZE,
          page,
          include_fields: `id,${options.titleField}`,
        },
      ],
      options.timeoutMs,
    );
    if (!results) return null;
    const result = results[0] as {
      hits?: { document?: Record<string, unknown> }[];
      found?: unknown;
    } | null;
    const paths: string[] = [];
    for (const { document } of Array.isArray(result?.hits) ? result.hits : []) {
      const id = Number(document?.id);
      const title = document?.[options.titleField];
      if (Number.isInteger(id) && id > 0 && typeof title === "string" && title) {
        paths.push(options.pathOf(id, title));
      }
    }
    return { paths, found: Number(result?.found) || 0 };
  };

  const first = await fetchPage(1);
  if (!first) return null;
  const lastPage = Math.min(
    Math.ceil(first.found / LIST_PAGE_SIZE),
    Math.ceil(LIST_MAX_ITEMS / LIST_PAGE_SIZE),
  );

  const pages: (string[] | null)[] = [first.paths];
  let next = 2;
  const worker = async () => {
    while (next <= lastPage) {
      const page = next++;
      pages[page - 1] = (await fetchPage(page))?.paths ?? null;
    }
  };
  await Promise.all(Array.from({ length: LIST_CONCURRENCY }, worker));

  // Как и раньше при обходе подряд: на первой несостоявшейся странице список
  // обрывается, а не идёт дальше с дырой посередине.
  const paths: string[] = [];
  for (const chunk of pages) {
    if (!chunk) break;
    paths.push(...chunk);
  }
  return paths.slice(0, LIST_MAX_ITEMS);
}

/**
 * Несколько поисков одним запросом. `null` — не смогли: нет ключа, узел молчит
 * или ответил отказом. Вызывающий решает, чем это показать; ронять рендер
 * страницы из-за поиска нельзя.
 */
export async function serverMultiSearch(
  path: ServerKeyPath,
  searches: Record<string, unknown>[],
  timeoutMs: number,
): Promise<unknown[] | null> {
  try {
    const signal = AbortSignal.timeout(timeoutMs);
    const key = await searchKey(path, signal);
    if (!key) return null;

    const response = await fetch(`${key.nodeUrl}/multi_search`, {
      method: "POST",
      headers: {
        "X-TYPESENSE-API-KEY": key.key,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ searches }),
      signal,
    });
    if (!response.ok) {
      keys.delete(path);
      return null;
    }

    const results = ((await response.json()) as { results?: unknown }).results;
    return Array.isArray(results) && results.length === searches.length ? results : null;
  } catch {
    return null;
  }
}
