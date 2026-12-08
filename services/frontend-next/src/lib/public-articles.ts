import { cache } from "react";

import { parseBlocks, type ArticleBlock } from "./articles";
import { INTERNAL_API_BASE_URL } from "./env";
import { failureReason } from "./fetch-failure";
import { articlePath, shortLinkPath } from "./public-url";
import { listPublicPaths, serverMultiSearch } from "./search-server";

/**
 * Публичные статьи для серверного рендера: сама статья, соседние и список для
 * карты сайта.
 *
 * Статья приходит из `GET /api/articles/{id}`, а не из поиска: документ блоков и
 * живые карточки товаров (цена, название, снимок) есть только там.
 *
 * **Эта ручка прибавляет `views_count` на каждый вызов.** Число это не аналитика
 * (просмотры приложение шлёт событием, разбор в CLAUDE.md api-server), но
 * специалист видит его в кабинете. Поэтому вызов один на рендер
 * (`cache` делит его между метаданными и страницей), а сама страница живёт в
 * кэше и пересобирается раз в несколько минут. Краулер, пришедший сто раз за
 * час, прибавит к счётчику не сто, а десяток.
 */

const FETCH_TIMEOUT_MS = 4000;
const MAX_BODY_CHARS = 2_000_000;
const SEARCH_TIMEOUT_MS = 3000;

export type PublicArticle = {
  id: number;
  title: string;
  excerpt: string;
  coverUrl: string | null;
  /** ISO-строка, как пришла. `null` у статьи, опубликованной до этого поля. */
  publishedAt: string | null;
  readingMinutes: number;
  createdByAdmin: boolean;
  author: {
    name: string;
    avatar: string | null;
    /** Есть только у статьи специалиста: у статьи редакции профиля нет. */
    specialistId: number | null;
  };
  /** Короткая ссылка `/a/{код}`: по ней открывается приложение. */
  appPath: string | null;
  blocks: ArticleBlock[];
};

export type PublicArticleLoad =
  | { state: "found"; article: PublicArticle }
  | { state: "missing" }
  | { state: "unavailable"; reason: string };

const text = (value: unknown): string => (typeof value === "string" ? value : "");
const link = (value: unknown): string | null =>
  typeof value === "string" && value ? value : null;
const integer = (value: unknown): number | null =>
  typeof value === "number" && Number.isInteger(value) ? value : null;

function toArticle(raw: Record<string, unknown>, id: number): PublicArticle {
  const createdByAdmin = raw.created_by_admin === true;
  return {
    id: integer(raw.id) ?? id,
    title: text(raw.title),
    excerpt: text(raw.excerpt),
    coverUrl: link(raw.cover_url),
    publishedAt: link(raw.published_at),
    readingMinutes: integer(raw.reading_minutes) ?? 0,
    createdByAdmin,
    author: {
      // У статьи редакции api-server кладёт подпись автора в `specialist_name`.
      name: text(raw.specialist_name) || text(raw.author_name),
      avatar: link(raw.specialist_avatar),
      specialistId: createdByAdmin ? null : integer(raw.specialist_id),
    },
    appPath: shortLinkPath(raw.share_url, "a"),
    blocks: parseBlocks(raw.content),
  };
}

/**
 * Статья по номеру. Исходов три, а не два, по той же причине, что у `/a/`:
 * 404 значит «статьи нет», любая другая неудача значит «мы не знаем», и
 * отвечать на неё 404 нельзя, иначе живой адрес выпадет из индекса.
 */
export const loadPublicArticle = cache(async (id: number): Promise<PublicArticleLoad> => {
  let response: Response;
  try {
    response = await fetch(`${INTERNAL_API_BASE_URL}/api/articles/${id}`, {
      headers: { Accept: "application/json" },
      signal: AbortSignal.timeout(FETCH_TIMEOUT_MS),
    });
  } catch (error) {
    return { state: "unavailable", reason: failureReason(error, FETCH_TIMEOUT_MS) };
  }
  if (response.status === 404) return { state: "missing" };
  if (!response.ok) return { state: "unavailable", reason: `HTTP ${response.status}` };

  try {
    // Предел размера не формальность: тело приезжает из другого сервиса, и
    // читать его без границы значит отдать ему память рендера.
    const body = await response.text();
    if (body.length > MAX_BODY_CHARS) return { state: "unavailable", reason: "ответ слишком большой" };
    const raw = JSON.parse(body) as unknown;
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
      return { state: "unavailable", reason: "ответ не объект" };
    }
    return { state: "found", article: toArticle(raw as Record<string, unknown>, id) };
  } catch (error) {
    return { state: "unavailable", reason: failureReason(error, FETCH_TIMEOUT_MS) };
  }
});

export type ArticleCard = {
  id: number;
  title: string;
  coverUrl: string | null;
  readingMinutes: number;
  path: string;
};

const CARD_FIELDS = "id,title,cover_url,reading_minutes";

function toCards(result: unknown): ArticleCard[] {
  const hits = (result as { hits?: { document?: Record<string, unknown> }[] } | null)?.hits;
  if (!Array.isArray(hits)) return [];
  return hits.flatMap(({ document }) => {
    const id = Number(document?.id);
    const title = text(document?.title);
    if (!Number.isInteger(id) || id <= 0 || !title) return [];
    return [
      {
        id,
        title,
        coverUrl: link(document?.cover_url),
        readingMinutes: integer(document?.reading_minutes) ?? 0,
        path: articlePath(id, title),
      },
    ];
  });
}

/**
 * Свежие статьи, кроме открытой. Пустой список, если поиск не ответил: блок
 * «Другие статьи» тогда просто не рисуется, а статья остаётся на месте.
 *
 * Фильтр `is_public:true` зашит в сам ключ, здесь его повторять незачем.
 */
export async function loadOtherArticles(excludeId: number, limit = 3): Promise<ArticleCard[]> {
  const results = await serverMultiSearch(
    "/api/search/key",
    [
      {
        collection: "articles",
        q: "*",
        sort_by: "published_at:desc",
        per_page: limit + 1,
        include_fields: CARD_FIELDS,
      },
    ],
    SEARCH_TIMEOUT_MS,
  );
  if (!results) return [];
  return toCards(results[0])
    .filter((card) => card.id !== excludeId)
    .slice(0, limit);
}

/**
 * Свежие статьи для блока «Журнал» на главной. Пустой список, если поиск не
 * ответил: блок тогда не рисуется. Без этого блока статьи связаны с сайтом
 * только картой сайта, и ни одна страница на них не ссылается.
 */
export function loadLatestArticles(limit = 4): Promise<ArticleCard[]> {
  return loadOtherArticles(0, limit);
}

/** Адреса всех публичных статей для карты сайта. `null` — поиск не ответил. */
export function listPublicArticlePaths(): Promise<string[] | null> {
  return listPublicPaths({
    collection: "articles",
    titleField: "title",
    pathOf: articlePath,
    timeoutMs: SEARCH_TIMEOUT_MS,
  });
}
