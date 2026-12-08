/**
 * Поиск по площадке для блоков-ссылок статьи.
 *
 * Порт `searchSources` из `services/frontend/static/js/article-editor.js`.
 * Блок-ссылка хранит не `id`, а снимок карточки целиком — название, фото,
 * цену: статья обязана рисоваться без похода в каталог, даже если товар потом
 * переименуют или снимут с продажи. Поэтому источники здесь возвращают сразу
 * то, что ляжет в документ, а не сырые документы индекса.
 *
 * Ключи разные и это важно: товары, компании и специалисты ищутся публичным
 * ключом (витрина общая — автор ссылается на чужие карточки), а проекты и
 * соседние статьи — ключом кабинета. У специалиста в его подпись зашит
 * `specialist_id`, и там это «своё портфолио и свои статьи»; у редакции ключ
 * админский и не сужен ничем, то есть сослаться можно на любую работу
 * площадки. Поэтому ключ сюда приезжает параметром из области
 * (`ArticlesScope.searchKey`), а не выбирается здесь: выбирать его на месте
 * значило бы спрашивать, кто открыл экран.
 */

import type { CardSnapshot, ProductSnapshot, RefKind } from "./articles";
import { typesenseSearch, type KeyScope } from "./typesense";

/** Строка выдачи в шторке выбора. `value` — то, что уедет в блок. */
export type PickerRow<T> = {
  id: string;
  title: string;
  subtitle: string;
  /** Правая колонка: цена товара, время чтения статьи. */
  right?: string;
  photo: string;
  value: T;
};

/** Подписи типов проекта — те же, что в кабинете и в подстановке на бэкенде. */
const PROJECT_TYPE_LABELS: Record<string, string> = {
  design_project: "Дизайн-проект",
  architectural_solution: "Архитектурное решение",
  landscape_project: "Ландшафтный проект",
};

type ProductDoc = {
  id: number | string;
  name?: string;
  company_name?: string;
  price?: number;
  image_thumbnail?: string;
};

export async function findProducts(query: string): Promise<PickerRow<ProductSnapshot>[]> {
  const result = await typesenseSearch<ProductDoc>(
    {
      collection: "products",
      q: query || "*",
      query_by: "name,search_text",
      query_by_weights: "4,1",
      per_page: 12,
    },
    "public",
  );
  if (result.error) throw new Error(result.error);
  return (result.hits ?? []).map(({ document: d }) => {
    const value: ProductSnapshot = {
      id: String(d.id),
      name: d.name ?? "",
      company_name: d.company_name ?? "",
      price: typeof d.price === "number" ? d.price : null,
      photo: d.image_thumbnail ?? "",
    };
    return {
      id: value.id,
      title: value.name,
      subtitle: value.company_name,
      right:
        value.price != null
          ? `${value.price.toLocaleString("ru-RU", { maximumFractionDigits: 0 })} ₽`
          : "",
      photo: value.photo,
      value,
    };
  });
}

type ProjectDoc = {
  id: number | string;
  name?: string;
  type?: string;
  product_count?: number;
  thumbnail_url?: string;
};

export async function findProjects(
  key: KeyScope,
  query: string,
): Promise<PickerRow<CardSnapshot>[]> {
  const result = await typesenseSearch<ProjectDoc>(
    { collection: "projects", q: query || "*", query_by: "name", per_page: 12 },
    key,
  );
  if (result.error) throw new Error(result.error);
  return (result.hits ?? []).map(({ document: d }) => {
    const meta = [
      PROJECT_TYPE_LABELS[d.type ?? ""] ?? d.type ?? "",
      d.product_count ? `${d.product_count} товаров` : "",
    ]
      .filter(Boolean)
      .join(" · ");
    const value: CardSnapshot = {
      id: String(d.id),
      name: d.name ?? "",
      meta,
      cover: d.thumbnail_url ?? "",
    };
    return { id: value.id, title: value.name, subtitle: meta, photo: value.cover, value };
  });
}

type ArticleIndexDoc = {
  id: number | string;
  title?: string;
  excerpt?: string;
  reading_minutes?: number;
  cover_url?: string;
};

/**
 * Опубликованные статьи, доступные ключу кабинета. Черновики отсекаем сами:
 * ссылка на неопубликованный материал повела бы читателя в никуда. Текущая
 * статья исключается — «читайте также» на саму себя это тупик.
 */
export async function findArticles(
  key: KeyScope,
  query: string,
  excludeId: number | null,
): Promise<PickerRow<CardSnapshot>[]> {
  const result = await typesenseSearch<ArticleIndexDoc>(
    {
      collection: "articles",
      q: query || "*",
      query_by: "title,excerpt",
      filter_by: "is_published:true",
      sort_by: "published_at:desc",
      per_page: 12,
    },
    key,
  );
  if (result.error) throw new Error(result.error);
  return (result.hits ?? [])
    .map(({ document }) => document)
    .filter((d) => String(d.id) !== String(excludeId ?? ""))
    .map((d) => {
      const meta = [
        d.reading_minutes ? `${d.reading_minutes} мин чтения` : "",
        d.excerpt ?? "",
      ]
        .filter(Boolean)
        .join(" · ");
      const value: CardSnapshot = {
        id: String(d.id),
        name: d.title ?? "",
        meta,
        cover: d.cover_url ?? "",
      };
      return { id: value.id, title: value.name, subtitle: meta, photo: value.cover, value };
    });
}

/** Что нужно карточке человека или компании из выдачи. */
export type PersonPick = { id: string; name: string; note: string; photo: string };

type SpecialistDoc = {
  id: number | string;
  full_name?: string;
  specializations?: string[];
  avatar_thumbnail?: string;
};

type CompanyDoc = {
  id: number | string;
  name?: string;
  description?: string;
  logo_thumbnail?: string;
};

export async function findPeople(
  kind: RefKind,
  query: string,
): Promise<PickerRow<PersonPick>[]> {
  if (kind === "company") {
    const result = await typesenseSearch<CompanyDoc>(
      {
        collection: "companies",
        q: query || "*",
        query_by: "name,description",
        per_page: 12,
      },
      "public",
    );
    if (result.error) throw new Error(result.error);
    return (result.hits ?? []).map(({ document: d }) => {
      const value: PersonPick = {
        id: String(d.id),
        name: d.name ?? "",
        note: d.description ?? "",
        photo: d.logo_thumbnail ?? "",
      };
      return { id: value.id, title: value.name, subtitle: value.note, photo: value.photo, value };
    });
  }

  const result = await typesenseSearch<SpecialistDoc>(
    { collection: "specialists", q: query || "*", query_by: "full_name,about", per_page: 12 },
    "public",
  );
  if (result.error) throw new Error(result.error);
  return (result.hits ?? []).map(({ document: d }) => {
    const value: PersonPick = {
      id: String(d.id),
      name: d.full_name ?? "",
      note: (d.specializations ?? []).join(", "),
      photo: d.avatar_thumbnail ?? "",
    };
    return { id: value.id, title: value.name, subtitle: value.note, photo: value.photo, value };
  });
}

/**
 * Фотография профиля по id — чтобы вернуть её в карточку после авторского
 * кадра, не перезагружая статью. Своё фото хранится в блоке, а снимок профиля
 * в нём не лежит: его подставляет чтение статьи.
 */
export async function profilePhoto(kind: RefKind, id: string): Promise<string> {
  const company = kind === "company";
  try {
    const result = await typesenseSearch<SpecialistDoc & CompanyDoc>(
      {
        collection: company ? "companies" : "specialists",
        q: "*",
        query_by: company ? "name" : "full_name",
        filter_by: `id:=${id}`,
        per_page: 1,
      },
      "public",
    );
    const doc = result.hits?.[0]?.document;
    if (!doc) return "";
    return (company ? doc.logo_thumbnail : doc.avatar_thumbnail) ?? "";
  } catch {
    // Аватар — украшение карточки: не нашли, значит карточка будет с
    // инициалами, а не с ошибкой на весь экран.
    return "";
  }
}
