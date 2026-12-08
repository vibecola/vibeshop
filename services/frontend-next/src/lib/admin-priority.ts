/**
 * Кураторский приоритет выдачи: один вопрос, заданный про две сущности.
 *
 * `/admin/specialists/priority` и `/admin/companies/priority` — порт
 * admin-specialist-priority.js (445 строк) и admin-company-priority.js (422
 * строки). Эти два файла отличаются друг от друга коллекцией Typesense,
 * адресом сохранения и подписями: устройство состояния, порядок перетаскивания,
 * панель кандидатов, отметка «не сохранено» и разбор ответа в них совпадают
 * построчно. Такая пара — это будущее расхождение: правка порога, подписи или
 * поведения кнопки «Отменить» попадала бы в один файл и не попадала в другой.
 *
 * Поэтому экран один (`components/admin/PriorityBoard.tsx`), а различия
 * приезжают областью — тем же приёмом, каким разведены аналитика
 * (`analytics-scope.ts`), ролики (`videos-scope.ts`) и импорт каталога
 * (`catalog-import-scope.ts`). Флага «я компания» внутри общего файла нет: он
 * означал бы, что общий файл знает, кто его открыл, и первое же «если компания,
 * то ещё вот это» развалило бы один экран обратно на два.
 *
 * Ручки на стороне api-server:
 *
 *  • `PUT /api/specialists/priority?role=expert|master` — `set_specialists_priority`
 *    в app/routers/specialists.py. Тело — `{"ids": [...]}` (`PriorityRankSetRequest`),
 *    ответ 204. Порядок id и есть порядок выдачи, ранг = индекс + 1. Роли
 *    независимы: специалисты другой роли ранги не теряют;
 *  • `PUT /api/companies/priority` — `set_companies_priority` в
 *    app/routers/companies.py. То же тело, тот же 204, роли нет.
 *
 * Обе отвечают 403 не-админу и 400 с внятным текстом, если в списке есть
 * повторы, несуществующие id или чужая роль. Этот текст показывается как есть:
 * он написан по-русски и говорит, какие именно id виноваты.
 *
 * Читается приоритет **не** из api-server: ручки «отдай текущий порядок» нет, и
 * ранг лежит в документе поиска (`priority_rank`, его пишет `ts_sync` сразу
 * после сохранения). Поэтому список берётся из Typesense по админскому ключу,
 * фильтром `priority_rank:>=1` и сортировкой по нему же.
 */

import { apiFetch, errorFrom } from "./auth-client";
import { typesenseSearch } from "./typesense";

/** Одна строка на экране: и в очереди приоритета, и в панели кандидатов. */
export type PriorityCard = {
  id: number;
  title: string;
  /** Вторая строка: специализации у специалиста, описание у компании. */
  subtitle: string;
  image: string | null;
  badges: { icon: string; label: string; className: string }[];
};

/** Подписи экрана. Всё, что на нём написано словами, приезжает отсюда. */
export type PriorityCopy = {
  /** Надзаголовок над «Порядок в выдаче». */
  kicker: string;
  kickerClass: string;
  /** Номер позиции в очереди. */
  rankClass: string;
  /** Значок и подпись панели кандидатов. */
  addIcon: string;
  addIconClass: string;
  addTitle: string;
  addCaption: string;
  searchPlaceholder: string;
  searchLabel: string;
  /** Подпись кнопки сохранения: «Сохранить экспертов», «Сохранить компании». */
  saveLabel: string;
  savedToast: string;
  /** Пустая очередь. */
  emptyIcon: string;
  emptyTitle: string;
  emptyText: string;
  /** Пустая выдача кандидатов. */
  candidateEmptyIcon: string;
  candidateEmptyTitle: string;
  /** Заглушка вместо портрета или логотипа. */
  placeholderIcon: string;
  /** Портрет круглый, логотип — со скруглением. */
  round: boolean;
  hoverClass: string;
  /** «добавлен» / «добавлена»: строка для незрячих читается вслух. */
  addedWord: string;
  removedWord: string;
};

export type PriorityScope<TDoc> = {
  /**
   * Ключ состояния. У специалистов их два, по роли, и они живут на одном
   * экране одновременно: у каждого свой набор, своя отметка «не сохранено» и
   * своя кнопка.
   */
  key: string;
  collection: string;
  queryBy: string;
  /** Общий фильтр обоих запросов: роль у специалистов, у компаний ничего. */
  filterBy?: string;
  /** Куда уходит порядок. */
  savePath: string;
  toCard: (doc: TDoc) => PriorityCard;
  copy: PriorityCopy;
};

/** Документ коллекции `specialists` в той части, что нужна этому экрану. */
export type SpecialistPriorityDoc = {
  id: string;
  full_name?: string;
  specializations?: string[];
  avatar_thumbnail?: string;
  priority_rank?: number;
};

/** Документ коллекции `companies` — то же самое про компанию. */
export type CompanyPriorityDoc = {
  id: string;
  name?: string;
  description?: string;
  logo_thumbnail?: string;
  is_verified?: boolean;
  is_nationwide?: boolean;
  priority_rank?: number;
};

function specialistCard(doc: SpecialistPriorityDoc): PriorityCard {
  const specs = doc.specializations ?? [];
  return {
    id: Number(doc.id),
    title: doc.full_name || "Без имени",
    subtitle: specs.length ? specs.slice(0, 2).join(" · ") : "Специализация не указана",
    image: doc.avatar_thumbnail ?? null,
    badges: [],
  };
}

function companyCard(doc: CompanyPriorityDoc): PriorityCard {
  const badges: PriorityCard["badges"] = [];
  if (doc.is_verified) {
    badges.push({
      icon: "verified",
      label: "Проверена",
      className: "bg-emerald-50 text-emerald-700",
    });
  }
  if (doc.is_nationwide) {
    badges.push({ icon: "public", label: "Вся Россия", className: "bg-blue-50 text-blue-700" });
  }
  return {
    id: Number(doc.id),
    title: doc.name || "Без названия",
    subtitle: doc.description || (doc.is_nationwide ? "Работает по всей России" : "Компания-поставщик"),
    // `logo_url` и `logo` оригинал читал запасными вариантами, но
    // `company_to_doc` кладёт только `logo_thumbnail`: две ветки из трёх были
    // мёртвыми с самого начала.
    image: doc.logo_thumbnail ?? null,
    badges,
  };
}

export function specialistPriorityScope(
  role: "expert" | "master",
): PriorityScope<SpecialistPriorityDoc> {
  const expert = role === "expert";
  return {
    key: role,
    collection: "specialists",
    queryBy: "full_name,specializations",
    filterBy: `role:${role}`,
    savePath: `/api/specialists/priority?role=${role}`,
    toCard: specialistCard,
    copy: {
      kicker: expert ? "Эксперты" : "Мастера",
      kickerClass: expert ? "text-violet-600" : "text-amber-600",
      rankClass: expert ? "bg-violet-50 text-violet-700" : "bg-amber-50 text-amber-700",
      addIcon: "person_add",
      addIconClass: expert
        ? "bg-violet-100 text-violet-700"
        : "bg-amber-100 text-amber-700",
      addTitle: "Добавить в приоритет",
      addCaption: expert ? "Поиск среди экспертов" : "Поиск среди мастеров",
      searchPlaceholder: "Имя или специализация",
      searchLabel: "Поиск специалиста",
      saveLabel: expert ? "Сохранить экспертов" : "Сохранить мастеров",
      savedToast: expert ? "Приоритет экспертов сохранён" : "Приоритет мастеров сохранён",
      emptyIcon: "format_list_numbered",
      emptyTitle: "Приоритет пока не настроен",
      emptyText:
        "Найдите специалиста в панели поиска и добавьте его в очередь. Первый в списке показывается выше остальных.",
      candidateEmptyIcon: "person_search",
      candidateEmptyTitle: "Подходящих специалистов нет",
      placeholderIcon: "person",
      round: true,
      hoverClass: "hover:bg-blue-50",
      addedWord: "добавлен",
      removedWord: "убран",
    },
  };
}

export const COMPANY_PRIORITY_SCOPE: PriorityScope<CompanyPriorityDoc> = {
  key: "companies",
  collection: "companies",
  queryBy: "name",
  savePath: "/api/companies/priority",
  toCard: companyCard,
  copy: {
    kicker: "Компании",
    kickerClass: "text-indigo-600",
    rankClass: "bg-indigo-50 text-indigo-700",
    addIcon: "add_business",
    addIconClass: "bg-indigo-100 text-indigo-700",
    addTitle: "Добавить компанию",
    // Шаблон обещал «Поиск среди публичных компаний», а фильтра по публичности
    // в запросе не было никогда: искались все компании индекса. Подпись
    // приведена к тому, что происходит, а не наоборот: скрытой компании ранг
    // задать можно, и запрещать это на ровном месте незачем.
    addCaption: "Поиск по всем компаниям",
    searchPlaceholder: "Название компании",
    searchLabel: "Поиск компании",
    saveLabel: "Сохранить компании",
    savedToast: "Приоритет компаний сохранён",
    emptyIcon: "storefront",
    emptyTitle: "Приоритет пока не настроен",
    emptyText:
      "Найдите компанию в панели поиска и добавьте её в очередь. Первая в списке показывается выше остальных.",
    candidateEmptyIcon: "domain_disabled",
    candidateEmptyTitle: "Подходящих компаний нет",
    placeholderIcon: "storefront",
    round: false,
    hoverClass: "hover:bg-indigo-50",
    addedWord: "добавлена",
    removedWord: "убрана",
  },
};

/** Сколько документов берём за раз и сколько страниц готовы пройти. */
const PRIORITY_PAGE_SIZE = 250;
const MAX_PRIORITY_PAGES = 40;
/** Кандидатов в панели поиска: столько же, сколько показывал оригинал. */
export const CANDIDATE_LIMIT = 60;

/**
 * Текущая очередь: все документы с рангом, по возрастанию ранга.
 *
 * Страницами, потому что per_page у Typesense ограничен, а очередь в теории
 * длиннее одной страницы. Предел в сорок страниц — из оригинала: это защита от
 * бесконечного цикла, если `found` вдруг разойдётся с числом выданных
 * документов.
 */
export async function loadPriority<TDoc>(
  scope: PriorityScope<TDoc>,
): Promise<PriorityCard[]> {
  const docs: TDoc[] = [];
  const rankFilter = "priority_rank:>=1";
  const filter = scope.filterBy ? `${scope.filterBy} && ${rankFilter}` : rankFilter;

  let page = 1;
  let found = 0;
  do {
    const result = await typesenseSearch<TDoc>(
      {
        collection: scope.collection,
        q: "*",
        query_by: scope.queryBy,
        filter_by: filter,
        sort_by: "priority_rank:asc",
        per_page: PRIORITY_PAGE_SIZE,
        page,
      },
      "admin",
    );
    if (result.error) throw new Error(result.error);
    docs.push(...(result.hits ?? []).map((hit) => hit.document));
    found = result.found ?? 0;
    page += 1;
  } while (docs.length < found && page <= MAX_PRIORITY_PAGES);

  return docs.map(scope.toCard);
}

/** Кого можно добавить: та же коллекция, тот же фильтр, без условия про ранг. */
export async function searchCandidates<TDoc>(
  scope: PriorityScope<TDoc>,
  query: string,
): Promise<PriorityCard[]> {
  const result = await typesenseSearch<TDoc>(
    {
      collection: scope.collection,
      q: query || "*",
      query_by: scope.queryBy,
      ...(scope.filterBy ? { filter_by: scope.filterBy } : {}),
      per_page: CANDIDATE_LIMIT,
      page: 1,
    },
    "admin",
  );
  if (result.error) throw new Error(result.error);
  return (result.hits ?? []).map((hit) => scope.toCard(hit.document));
}

/**
 * Сохранить порядок. Возвращает текст отказа или `null`, если всё прошло.
 *
 * Ответ 204 — без тела, поэтому проверяется именно статус, а не разбор JSON.
 */
export async function savePriority<TDoc>(
  scope: PriorityScope<TDoc>,
  ids: number[],
): Promise<string | null> {
  const response = await apiFetch(scope.savePath, { method: "PUT", body: { ids } });
  if (response && (response.ok || response.status === 204)) return null;
  return await errorFrom(response, "Не удалось сохранить приоритет");
}

/** Совпадает ли порядок двух списков: на этом держится «есть несохранённое». */
export function sameOrder(left: PriorityCard[], right: PriorityCard[]): boolean {
  return (
    left.length === right.length && left.every((card, index) => card.id === right[index].id)
  );
}
