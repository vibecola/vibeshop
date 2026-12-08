/**
 * Очередь модерации роликов — порт admin_static/js/admin-video-moderation.js.
 *
 * Это НЕ «Видео редакции» с другим фильтром, хотя коллекция одна. Разница в
 * роли, и она проходит по всему: там админ автор и смотрит на свои ролики
 * ключом `/api/search/key/video-author`, здесь он модератор и смотрит на чужие
 * ключом `/api/search/key/admin` — тот выдан без фильтра `is_public` и потому
 * видит непромодерированные документы, которых публичный ключ не показывает
 * вовсе. Ручки тоже разные: автор правит своё через `/me/{id}`, модератор
 * работает админскими путями `/{id}/verify` и `/{id}`. В `routers/admin.py` про
 * это написано прямо: две роли на одном ресурсе, их легко перепутать.
 *
 * Списочной ручки у видео нет и не будет: карточку целиком рисует индекс.
 * Поля самого ролика берутся тем же `docToVideo`, что и в кабинете, — второе
 * их описание означало бы, что однажды один экран узнает про новое поле, а
 * другой нет. Здесь добавляется только автор.
 */

import { apiFetch } from "./auth-client";
import { typesenseMultiSearch, type SearchParams } from "./typesense";
import {
  badgeFor,
  docToVideo,
  errorText,
  NO_CONNECTION,
  type Badge,
  type VideoDoc,
  type VideoRawDoc,
} from "./videos";

const API = "/api/video-posts";
const COLLECTION = "video_posts";
const SCOPE = "admin" as const;

/** Порция выдачи. Столько же, сколько берёт лента кабинета. */
export const PAGE_SIZE = 24;

/**
 * Как часто перечитывать очередь, пока в ней есть незакончившийся транскод.
 *
 * Вдвое реже кабинета: там человек ждёт свой единственный ролик и смотрит на
 * полосу прогресса, здесь состояние чужих роликов — фон, а не работа.
 */
export const POLL_INTERVAL = 10000;

/**
 * Ролики самой редакции в очередь не попадают ни на одной вкладке: админ им и
 * автор, и модератор, выпускает их одной кнопкой на `/admin/videos`, и здесь
 * они были бы шумом. Фильтр базовый, а не только у «Ждут решения»: иначе «Все»
 * показывали бы то, чего нет на остальных вкладках.
 */
const BASE_FILTER = "author_type:!=admin";

export type ModerationTab = "pending" | "approved" | "working" | "all";

/**
 * Вкладки — это разные `filter_by` к одной коллекции, а не разные экраны.
 *
 * «Ждут решения» первой и по умолчанию: это работа, остальное справка. И
 * сортируется она по возрастанию даты: это очередь, и первым разбирается то,
 * что дольше всех ждёт. На остальных вкладках интересно свежее.
 */
const TABS: Record<ModerationTab, { filter: string; sort: "asc" | "desc" }> = {
  pending: { filter: "status:=ready && is_verified:=false", sort: "asc" },
  approved: { filter: "is_verified:=true", sort: "desc" },
  working: { filter: "status:!=ready", sort: "desc" },
  all: { filter: "", sort: "desc" },
};

export const TAB_LABELS: Record<ModerationTab, string> = {
  pending: "Ждут решения",
  approved: "Одобренные",
  working: "В обработке",
  all: "Все",
};

export const TAB_ORDER: ModerationTab[] = ["pending", "approved", "working", "all"];

/** Текст пустого экрана: у каждой вкладки он свой, потому что пусто по-разному. */
export const TAB_EMPTY: Record<ModerationTab, { title: string; text: string }> = {
  pending: { title: "Очередь пуста", text: "Все загруженные ролики уже размечены." },
  approved: {
    title: "Одобренных роликов нет",
    text: "Как только вы одобрите первый ролик, он появится здесь.",
  },
  working: {
    title: "Ничего не обрабатывается",
    text: "Все загруженные ролики уже прошли обработку.",
  },
  all: {
    title: "Роликов пока нет",
    text: "Компании и специалисты ещё не загрузили ни одного ролика. Ролики редакции лежат в разделе «Видео».",
  },
};

function filterFor(tab: ModerationTab): string {
  const { filter } = TABS[tab];
  return filter ? `${BASE_FILTER} && ${filter}` : BASE_FILTER;
}

/** Кем загружен ролик. Роль `admin` в очередь не попадает, но в типе она есть. */
export type AuthorType = "company" | "specialist" | "admin";

export const AUTHOR_LABELS: Record<AuthorType, string> = {
  company: "Компания",
  specialist: "Специалист",
  admin: "Редакция",
};

/**
 * Ролик глазами модератора: то же, что видит автор, плюс сам автор.
 *
 * Имя и аватар денормализованы в документ на стороне api-server, детальной
 * ручки у видео нет, и запрос за автором добавил бы поход перед отрисовкой
 * каждой карточки.
 */
export type ModerationVideo = VideoDoc & {
  author_type: AuthorType | null;
  author_id: number | null;
  author_name: string | null;
  author_avatar_url: string | null;
};

type RawDoc = VideoRawDoc & {
  author_type?: string;
  author_id?: number;
  author_name?: string;
  author_avatar_url?: string;
};

function toModerationVideo(doc: RawDoc): ModerationVideo {
  const type = doc.author_type as AuthorType | undefined;
  return {
    ...docToVideo(doc),
    author_type: type ?? null,
    author_id: doc.author_id ?? null,
    author_name: doc.author_name || null,
    author_avatar_url: doc.author_avatar_url || null,
  };
}

/** Как назвать автора, когда имени в документе нет. */
export function authorName(video: ModerationVideo): string {
  if (video.author_name) return video.author_name;
  const label = video.author_type ? AUTHOR_LABELS[video.author_type] : "Автор";
  return video.author_id === null ? label : `${label} №${video.author_id}`;
}

/**
 * Плашка на карточке очереди: одна и отвечает на один вопрос.
 *
 * Пока транскод не закончился, вопрос про решение не стоит вовсе, и плашка та
 * же, что у автора: стадия обработки. У готового ролика состояний три, а не
 * два: «одобрено, но автор скрыл» — не то же самое, что «ждёт решения», и
 * модератор должен видеть, что его решение уже принято, а ролика в ленте нет
 * по воле автора. Своей копии стадий транскода здесь нет: их формулировка одна
 * на все экраны.
 */
export function badgeForModerator(video: ModerationVideo): Badge {
  if (video.status !== "ready") return badgeFor(video);
  if (!video.is_verified) {
    return { label: "Ждёт решения", tone: "bg-amber-50 text-amber-700", icon: "hourglass_top" };
  }
  if (!video.is_active) {
    return { label: "Скрыто автором", tone: "bg-gray-100 text-gray-600", icon: "visibility_off" };
  }
  return { label: "В ленте", tone: "bg-emerald-50 text-emerald-700", icon: "check_circle" };
}

export type ModerationQuery = {
  tab: ModerationTab;
  search: string;
  page: number;
};

export const EMPTY_QUERY: ModerationQuery = { tab: "pending", search: "", page: 1 };

export type ModerationPage = {
  videos: ModerationVideo[];
  found: number;
  /**
   * Сколько роликов ждёт решения. Число нужно на любой вкладке: бейдж очереди
   * виден всегда. `null` — не посчиталось, и тогда бейджа нет вовсе:
   * нарисованный ноль читался бы как «очередь разобрана».
   */
  pending: number | null;
};

/**
 * Страница очереди и счётчик ожидающих — одним походом в Typesense.
 *
 * Счётчику документы не нужны, только `found`, поэтому `per_page: 1` и один
 * возвращаемый столбец: нулевую страницу Typesense принимает не во всех
 * версиях. Дозагрузка счётчик не спрашивает: от номера страницы он не зависит.
 */
export async function searchModerationVideos(
  query: ModerationQuery,
  options: { withPending?: boolean } = {},
): Promise<ModerationPage> {
  const wantPending = options.withPending ?? true;

  const main: SearchParams = {
    collection: COLLECTION,
    q: query.search || "*",
    // `author_name` индексируемое поле: «ролики такой-то компании» ищутся тем
    // же вводом, что и заголовок.
    query_by: "title,description,author_name",
    query_by_weights: "3,1,2",
    sort_by: `created_at:${TABS[query.tab].sort}`,
    filter_by: filterFor(query.tab),
    per_page: PAGE_SIZE,
    page: query.page,
  };

  const counter: SearchParams = {
    collection: COLLECTION,
    q: query.search || "*",
    query_by: "title,description,author_name",
    filter_by: filterFor("pending"),
    per_page: 1,
    include_fields: "id",
  };

  const searches = wantPending ? [main, counter] : [main];
  const results = await typesenseMultiSearch<RawDoc>(searches, SCOPE);

  const feed = results[0];
  if (!feed) throw new Error("Пустой ответ поиска");
  if (feed.error) throw new Error(feed.error);

  const tail = results[1];
  return {
    videos: (feed.hits ?? []).map((hit) => toModerationVideo(hit.document)),
    found: feed.found ?? 0,
    pending: !wantPending || !tail || tail.error || typeof tail.found !== "number"
      ? null
      : tail.found,
  };
}

// ── Решение модератора ─────────────────────────────────────────
//
// Три ручки, и это разные по цене вещи. `verify` — решение о публикации,
// обратимое и файлов не касается; PATCH по админскому пути — правка чужой
// карточки (опечатку дешевле исправить, чем гонять автора на перезалив);
// DELETE — снос ролика вместе с его префиксом в хранилище, необратимо.
//
// `is_active` чужого ролика админу недоступен намеренно: это выключатель
// автора, и у модератора для того же результата есть `is_verified`. Автор,
// увидевший у себя выключенный тумблер, которого не выключал, решил бы, что
// сломался кабинет.

/** Одобрить или снять с публикации. Причину ручка не принимает: поля нет. */
export async function setVerified(id: number, isVerified: boolean): Promise<void> {
  const res = await apiFetch(`${API}/${id}/verify`, {
    method: "PATCH",
    body: { is_verified: isVerified },
  });
  if (!res) throw new Error(NO_CONNECTION);
  if (!res.ok) {
    throw new Error(
      await errorText(
        res,
        isVerified ? "Не удалось одобрить ролик" : "Не удалось снять ролик с публикации",
      ),
    );
  }
}

/** Правка чужой карточки: только заголовок и описание. */
export async function updateModerated(
  id: number,
  patch: { title: string | null; description: string | null },
): Promise<void> {
  const res = await apiFetch(`${API}/${id}`, { method: "PATCH", body: patch });
  if (!res) throw new Error(NO_CONNECTION);
  if (!res.ok) throw new Error(await errorText(res, "Не удалось сохранить изменения"));
}

/** Удалить ролик вместе с файлами в хранилище. Вернуть можно только вручную. */
export async function removeModerated(id: number): Promise<void> {
  const res = await apiFetch(`${API}/${id}`, { method: "DELETE" });
  if (!res) throw new Error(NO_CONNECTION);
  if (!res.ok) throw new Error(await errorText(res, "Не удалось удалить ролик"));
}
