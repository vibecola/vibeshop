/**
 * Браузерный доступ к Typesense по scoped-ключу.
 *
 * Списки товаров кабинета не идут через api-server: он не отдаёт list-эндпоинт
 * для товаров, и это осознанно — выборки и фасеты держит Typesense. api-server
 * выдаёт только временный ключ, ограниченный этой компанией
 * (`/api/search/key/company`), и адрес узла.
 *
 * Ключ кешируется в модуле до истечения срока минус минута: без запаса запрос
 * успевает уйти с ключом, который протухнет по дороге, и вернуть 401 там, где
 * человек ничего не делал.
 */

import { apiFetch } from "./auth-client";

type ScopedKey = { key: string; nodeUrl: string };

/**
 * Чей ключ просить. `company` ограничен товарами своей компании, `specialist` —
 * проектами своего специалиста, `video-author` — своими роликами (фильтр
 * `author_type` + `author_id`, поэтому годится только для коллекции
 * `video_posts`), `admin` видит все коллекции. Их выдают разные ручки, и кэш у
 * каждой свой: положив все в одну переменную, админский экран получил бы ключ
 * компании (или наоборот) и пустую выдачу без единой ошибки в консоли.
 *
 * Значение — это ещё и хвост адреса ручки (`/api/search/key/{scope}`), поэтому
 * `video-author` пишется через дефис: так называется ручка.
 *
 * `public` — исключение из этого правила и единственное: у публичного ключа
 * хвоста нет вовсе, ручка называется `/api/search/key`. Он ничего не
 * ограничивает и выдаётся кому угодно; нужен там, где кабинет ищет по общей
 * витрине, а не по своему — блоки-ссылки в статье выбирают товар, компанию или
 * специалиста со всей площадки.
 */
export type KeyScope = "company" | "specialist" | "video-author" | "admin" | "public";

type CachedKey = { key: string; nodeUrl: string; expiresAt: number };

const keyCache = new Map<KeyScope, CachedKey>();

/**
 * Запрос за ключом, который уже летит, по каждой области — не больше одного
 * одновременно.
 *
 * `keyCache` заполняется только когда ответ пришёл, а список товаров одним
 * рендером уходит в Typesense четырьмя параллельными поисками (основная выдача
 * плюс три счётчика вкладок). Без этой карты все четыре видят пустой кэш
 * одновременно и шлют свой `fetch` на `/api/search/key/{scope}` — на экране
 * админки с фильтром по папке это давало восемь запросов на одну загрузку
 * (ещё и повторный рендер после чтения `folder` из URL). Здесь — первый вызов
 * кладёт сюда свой промис, остальные его же и дожидаются.
 */
const pendingKeyRequests = new Map<KeyScope, Promise<ScopedKey>>();

/**
 * Сбросить ключ области.
 *
 * Часы клиента — единственное, чем кэш выше проверяет годность ключа, и этого
 * мало. Ключ умирает раньше срока, если часы браузера разошлись с серверными
 * (в api-server ради этого есть `/api/search/time`), если Typesense
 * перезапустили или если сменился родительский ключ, из которого scoped-ключи
 * подписаны. Во всех трёх случаях по календарю ключ ещё жив, а Typesense уже
 * отвечает 401, и повторять запрос с тем же ключом можно вечно.
 *
 * Поэтому отказ Typesense — второй способ узнать, что ключ мёртв, и
 * единственный, который работает, когда часы врут.
 */
function forgetSearchKey(scope: KeyScope): void {
  keyCache.delete(scope);
}

export async function getSearchKey(scope: KeyScope = "company"): Promise<ScopedKey> {
  const cached = keyCache.get(scope);
  if (cached && Date.now() / 1000 < cached.expiresAt - 60) {
    return { key: cached.key, nodeUrl: cached.nodeUrl };
  }

  const pending = pendingKeyRequests.get(scope);
  if (pending) return pending;

  const request = fetchSearchKey(scope).finally(() => {
    pendingKeyRequests.delete(scope);
  });
  pendingKeyRequests.set(scope, request);
  return request;
}

async function fetchSearchKey(scope: KeyScope): Promise<ScopedKey> {
  const res = await apiFetch(
    scope === "public" ? "/api/search/key" : `/api/search/key/${scope}`,
  );
  if (!res || !res.ok) throw new Error("Не удалось получить ключ поиска");
  const data = (await res.json()) as {
    key: string;
    node_url: string;
    expires_at: number;
  };
  keyCache.set(scope, {
    key: data.key,
    // Хвостовой слэш срезаем здесь, один раз: адрес узла приходит из
    // настроек, и `//collections/...` в пути зависел бы от того, как его там
    // записали.
    nodeUrl: data.node_url.replace(/\/+$/, ""),
    expiresAt: data.expires_at,
  });
  const stored = keyCache.get(scope)!;
  return { key: stored.key, nodeUrl: stored.nodeUrl };
}

/** Параметры поиска. Значения — то, что понимает Typesense; `collection` наше. */
export type SearchParams = Record<string, string | number | boolean | undefined>;

export type FacetCount = {
  field_name: string;
  counts?: { value: string; count: number }[];
  // Typesense считает по числовому фасету всю сводку сразу. `sum` — то, из
  // чего собран счётчик просмотров в списке статей: отдельной ручки с
  // агрегатами у api-server нет.
  stats?: { min?: number; max?: number; sum?: number; avg?: number; total_values?: number };
};

export type SearchResult<T> = {
  error?: string;
  found?: number;
  hits?: { document: T }[];
  facet_counts?: FacetCount[];
};

/**
 * Поиск через `/collections/{name}/documents/search` — обычную ручку.
 *
 * Раньше здесь был `multi_search` с пакетом из одного поиска, и держался он на
 * утверждении, что фильтр scoped-ключа применяется только к пакетной ручке.
 * Это неверно: Typesense кладёт зашитые в ключ параметры в подпись и разбирает
 * их до выбора эндпоинта. Проверено на коллекции `products` (Typesense 30.2)
 * ключом с `company_id:=17` — обычная ручка отдаёт ту же выборку, что и
 * `multi_search`, свой `filter_by` запроса складывается с зашитым через `&&`, а
 * попытка спросить чужую компанию возвращает ноль. Обёртка ради одного поиска
 * стоила лишнего уровня в теле запроса и разбора `results[0]`.
 *
 * Ручка **только GET**: `POST` на этот адрес Typesense отвечает 404. Значит все
 * параметры едут в строке запроса, а её Typesense режет на 4000 символах и сам
 * пишет в ответе, куда идти с большим запросом: «Use the /multi_search
 * end-point for larger payloads». Поэтому запрос, не влезающий в предел,
 * уезжает туда — см. `MAX_QUERY_STRING` ниже. Это не откат к пакетной ручке, а
 * её честная роль: она здесь ровно для того, для чего в Typesense и сделана.
 *
 * Обрезать сам запрос при этом нельзя: короче он станет только за счёт фильтра
 * или фасетов, то есть за счёт правильности ответа.
 *
 * Об ошибках. Пакетная ручка отвечала 200 и клала беду в поле `error` каждого
 * результата, обычная отвечает 4xx и `{"message": …}`. Приводим второе к
 * первому: вызывающий код читает `result.error` и не обязан знать, какой ответ
 * пришёл. Исключение одно — отказ по ключу (401 и 403): он приезжает таким же
 * `{"message": …}`, но означает не «запрос неверен», а «ключ мёртв», и потому
 * не превращается в `error`, а уходит в повтор со свежим ключом.
 */
/**
 * Предел длины строки запроса у Typesense. Своё число, а не предел прокси:
 * сервер отвечает 400 и «Query string exceeds max allowed length of 4000»
 * раньше, чем запрос успеет кому-то не понравиться по дороге.
 */
const MAX_QUERY_STRING = 4000;

export async function typesenseSearch<T>(
  params: SearchParams,
  scope: KeyScope = "company",
): Promise<SearchResult<T>> {
  return withFreshKey(scope, (key, nodeUrl) => runSearch<T>(params, key, nodeUrl));
}

/** Потолок фасета: владельцев на площадке сотни, запас на порядок. */
const MAX_OWNER_IDS = 10000;

/**
 * Id всех владельцев, у которых в коллекции есть хоть один документ: фасет по
 * полю владельца при `per_page: 0`, без самих документов.
 *
 * Так админка отбирает «компании без товаров» и «специалистов без проектов»
 * без счётчика в документе владельца: такой счётчик пришлось бы переписывать на
 * каждый импорт, а фасет по самим товарам верен всегда. Ключ админский, поэтому
 * черновики и товары без категории тоже считаются — «без товаров» значит «не
 * завёл ни одного», а не «ничего не видно на витрине».
 */
export async function fetchOwnerIds(
  collection: string,
  field: string,
  filterBy?: string,
): Promise<number[]> {
  const result = await typesenseSearch<never>(
    {
      collection,
      q: "*",
      per_page: 0,
      facet_by: field,
      max_facet_values: MAX_OWNER_IDS,
      ...(filterBy ? { filter_by: filterBy } : {}),
    },
    "admin",
  );
  if (result.error) throw new Error(result.error);
  const facet = result.facet_counts?.find((item) => item.field_name === field);
  return (facet?.counts ?? []).map((item) => Number(item.value)).filter(Number.isFinite);
}

/**
 * Один поиск одним ключом, без права переспросить ключ.
 *
 * Разделение с `typesenseSearch` нужно ровно затем, чтобы повтор с новым ключом
 * жил в одном месте на оба вида поиска: с двумя копиями «сбросить и повторить»
 * обычная ручка и пакетная разошлись бы в том, сколько раз пробовать.
 */
async function runSearch<T>(
  params: SearchParams,
  key: string,
  nodeUrl: string,
): Promise<SearchResult<T>> {
  const { collection, ...rest } = params;
  const query = new URLSearchParams();
  for (const [name, value] of Object.entries(rest)) {
    if (value !== undefined) query.set(name, String(value));
  }

  // Длина считается по закодированной строке — именно её видит сервер.
  if (query.toString().length > MAX_QUERY_STRING) {
    return multiSearch<T>(params, key, nodeUrl);
  }

  const res = await fetch(
    `${nodeUrl}/collections/${String(collection)}/documents/search?${query}`,
    { headers: { "X-TYPESENSE-API-KEY": key } },
  );
  if (isKeyRejected(res.status)) throw new KeyRejectedError();
  const data = (await res.json().catch(() => null)) as
    | (SearchResult<T> & { message?: string })
    | null;
  if (res.ok && data) return data;
  if (data?.message) return { error: data.message };
  throw new Error(`HTTP ${res.status}`);
}

/**
 * Отказ по ключу, а не по запросу.
 *
 * Отдельный класс, а не текст в `error`: 401 от Typesense приезжает таким же
 * `{"message": …}`, как «нет такого поля в фасете», и по строке одно от другого
 * отличалось бы английским текстом чужого сервиса. Экран товаров показывал на
 * него ту же заглушку «Проверьте соединение», а кнопка «попробовать снова»
 * била в тот же мёртвый ключ до перезагрузки страницы.
 */
class KeyRejectedError extends Error {}

/**
 * 403 здесь тоже про ключ: Typesense отвечает им, когда ключ живой, но не даёт
 * прав на эту коллекцию. Для scoped-ключа это то же самое, что протухший, —
 * ключ надо взять заново, а не повторять запрос.
 */
function isKeyRejected(status: number): boolean {
  return status === 401 || status === 403;
}

/**
 * Запрос с правом один раз переспросить ключ.
 *
 * Повтор ровно один. Второй отказ подряд означает, что дело не в ключе, и
 * крутиться дальше — это долбить Typesense за спиной у человека, который просто
 * что-то ищет.
 */
async function withFreshKey<R>(
  scope: KeyScope,
  run: (key: string, nodeUrl: string) => Promise<R>,
): Promise<R> {
  const first = await getSearchKey(scope);
  try {
    return await run(first.key, first.nodeUrl);
  } catch (error) {
    if (!(error instanceof KeyRejectedError)) throw error;
    forgetSearchKey(scope);
    const fresh = await getSearchKey(scope);
    return await run(fresh.key, fresh.nodeUrl);
  }
}

/**
 * Тот же поиск телом POST — для запросов, не влезающих в строку.
 *
 * Ответ у пакетной ручки устроен иначе: 200 и `error` внутри результата вместо
 * 4xx с `message`. Наружу разница не выходит — вызывающий код читает
 * `result.error` в обоих случаях.
 */
async function multiSearch<T>(
  params: SearchParams,
  key: string,
  nodeUrl: string,
): Promise<SearchResult<T>> {
  const results = await postMultiSearch<T>([params], key, nodeUrl);
  return results[0] ?? { error: "Пустой ответ поиска" };
}

/**
 * Пакет поисков одним запросом.
 *
 * Нужен там, где на экране висят числа, которые нельзя вывести из одной
 * выдачи: у роликов вкладки — это комбинации трёх полей (`status`,
 * `is_verified`, `is_active`), а фасет считает поля по отдельности и о
 * сочетаниях ничего не знает. Пять отдельных счётчиков ушли бы пятью
 * запросами на каждый символ в поиске; здесь это один поход.
 *
 * Порядок результатов совпадает с порядком `searches` — на этом держится
 * разбор у вызывающей стороны.
 */
export async function typesenseMultiSearch<T>(
  searches: SearchParams[],
  scope: KeyScope = "company",
): Promise<SearchResult<T>[]> {
  return withFreshKey(scope, (key, nodeUrl) => postMultiSearch<T>(searches, key, nodeUrl));
}

async function postMultiSearch<T>(
  searches: SearchParams[],
  key: string,
  nodeUrl: string,
): Promise<SearchResult<T>[]> {
  const res = await fetch(`${nodeUrl}/multi_search`, {
    method: "POST",
    headers: { "X-TYPESENSE-API-KEY": key, "Content-Type": "application/json" },
    body: JSON.stringify({ searches }),
  });
  if (isKeyRejected(res.status)) throw new KeyRejectedError();
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const data = (await res.json()) as { results?: SearchResult<T>[] };
  return data.results ?? [];
}
