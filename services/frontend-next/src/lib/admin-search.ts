/**
 * Поиск по админке: разделы меню и всё, что ищет приложение.
 *
 * Разделы ищутся здесь же, по подписям меню: их сорок, и запрос на сервер ради
 * них был бы дольше, чем перебор. Компании, специалисты, товары и проекты идут
 * одним запросом в `POST /api/search`, ту же ручку, что у экрана поиска
 * приложения (`lib/app-search.ts`). Прямой Typesense здесь не годится: компании
 * там находятся только по названию, а ручка находит и тех, кто продаёт
 * искомое. Админ, который ищет «стул», хочет видеть продавцов стульев.
 *
 * Обратная сторона: ручка публичная и сама добавляет `is_public`. Скрытая
 * компания, снятый с публикации товар и черновик проекта сюда не попадут. Это
 * сказано под выдачей словами, чтобы пустой ответ не читался как «такого нет».
 *
 * Ветки собирают те же функции, что у экрана `/admin/app-search`: одна неверная
 * ветка отвечает 422 на весь запрос, и вторая копия сборки однажды отняла бы
 * выдачу у всех четырёх.
 */

import { productsBranch, secondaryBranch } from "@/app/admin/app-search/branches";
import type { CabinetNavItem } from "@/components/cabinet/CabinetChrome";
import type { IconName } from "@/components/icons";

import { editHref } from "./admin-projects";
import {
  searchAll,
  type BranchResult,
  type SearchCompany,
  type SearchProduct,
  type SearchProject,
  type SearchSpecialist,
} from "./app-search";
import { fetchAdminOrders, type AdminOrderRow } from "./admin-orders";
import { orderNumber, phonePretty, statusLabel } from "./orders";

/** Вкладки выдачи, в том порядке, в каком они стоят на экране. */
export const SEARCH_KINDS = ["screens", "companies", "specialists", "products", "projects", "orders"] as const;

export type SearchKind = (typeof SEARCH_KINDS)[number];

/**
 * Значок и подпись вкладки. У сущностей значок тот же, что у их пункта в меню:
 * компания в выдаче и «Компании» в сайдбаре обязаны выглядеть одним и тем же.
 * У разделов значок боковой панели: найденное там и живёт.
 */
export const KIND_META: Record<SearchKind, { icon: IconName; label: string }> = {
  screens: { icon: "side_navigation", label: "Разделы" },
  companies: { icon: "storefront", label: "Компании" },
  specialists: { icon: "engineering", label: "Специалисты" },
  products: { icon: "inventory_2", label: "Товары" },
  projects: { icon: "photo_library", label: "Проекты" },
  orders: { icon: "shopping_bag", label: "Заказы" },
};

/** Одна строка выдачи, какой бы сущностью она ни была. */
export type SearchRow = {
  key: string;
  kind: SearchKind;
  href: string;
  title: string;
  subtitle: string;
  /** Картинка вместо значка: логотип, портрет, фото товара или проекта. */
  image: string | null;
  icon: IconName;
  /** Круглая картинка: портрет специалиста. */
  round?: boolean;
};

export type KindResult =
  | { ok: true; found: number; rows: SearchRow[] }
  | { ok: false; error: string };

/**
 * Сколько просить у каждой ветки. Один запрос на все вкладки, а не запрос на
 * вкладку: переключение между ними мгновенное, и число во вкладке сходится с
 * тем, что под ней.
 */
export const PER_BRANCH = 10;

/* ─── Разделы ─────────────────────────────────────────────────────────────── */

/**
 * Раздел для поиска — четыре поля пункта меню, а не пункт целиком.
 *
 * Отдельными объектами, а не ссылками на пункты `nav`: сервер отдаёт меню в
 * клиент дважды, каркасу и поиску, и общие объекты сериализатор серверных
 * компонентов передаёт ссылкой. В разработке React принимает такую ссылку за
 * список без ключей и ругается на `CabinetChrome` на каждой загрузке.
 */
export type SearchScreen = Pick<CabinetNavItem, "href" | "label" | "group" | "icon">;

export function screensOf(nav: CabinetNavItem[]): SearchScreen[] {
  return nav.map(({ href, label, group, icon }) => ({ href, label, group, icon }));
}

function fold(text: string): string {
  return text.toLowerCase().replaceAll("ё", "е").trim();
}

/**
 * Совпадение по началу слова сильнее совпадения внутри: «кат» должно поставить
 * «Категории» выше «Импорта каталога». Название группы тоже в счёт, но слабее:
 * «аналитика» находит все четыре экрана группы, а не только «Аналитику
 * контента».
 */
function screenScore(item: SearchScreen, q: string): number {
  const label = fold(item.label);
  if (label.startsWith(q)) return 4;
  if (label.split(/[\s.,-]+/).some((word) => word.startsWith(q))) return 3;
  if (label.includes(q)) return 2;
  if (item.group && fold(item.group).includes(q)) return 1;
  return 0;
}

export function searchScreens(screens: SearchScreen[], query: string): SearchRow[] {
  const q = fold(query);
  const rows = screens
    .map((item, index) => ({ item, index, score: q ? screenScore(item, q) : 1 }))
    .filter((entry) => entry.score > 0)
    .sort((a, b) => b.score - a.score || a.index - b.index);
  return rows.map(({ item }) => ({
    key: `screen:${item.href}`,
    kind: "screens",
    href: item.href,
    title: item.label,
    subtitle: item.group ?? "Админка",
    image: null,
    icon: item.icon,
  }));
}

/* ─── Сущности ────────────────────────────────────────────────────────────── */

const ROLE_LABEL: Record<string, string> = { expert: "Эксперт", master: "Мастер" };

function price(value: number): string {
  return value > 0 ? `${value.toLocaleString("ru-RU", { maximumFractionDigits: 2 })} ₽` : "";
}

function joined(...parts: (string | undefined | null | false)[]): string {
  return parts.filter(Boolean).join(" · ");
}

function companyRow(doc: SearchCompany): SearchRow {
  return {
    key: `company:${doc.id}`,
    kind: "companies",
    href: `/admin/companies/${doc.id}`,
    title: doc.name,
    subtitle: joined(doc.is_verified && "Проверена", doc.description?.slice(0, 120)),
    image: doc.logo_thumbnail ?? null,
    icon: "storefront",
  };
}

function specialistRow(doc: SearchSpecialist): SearchRow {
  return {
    key: `specialist:${doc.id}`,
    kind: "specialists",
    href: `/admin/specialists/${doc.id}/edit`,
    title: doc.full_name,
    subtitle: joined(ROLE_LABEL[doc.role] ?? doc.role, doc.specializations?.slice(0, 3).join(", ")),
    image: doc.avatar_thumbnail ?? null,
    icon: "engineering",
    round: true,
  };
}

/**
 * Товар без компании открыть негде: карточка товара в админке живёт внутри
 * компании. В индексе таких нет, но строка без адреса выпадает, а не ведёт
 * на 404.
 */
function productRow(doc: SearchProduct): SearchRow | null {
  if (!doc.company_id) return null;
  return {
    key: `product:${doc.id}`,
    kind: "products",
    href: `/admin/companies/${doc.company_id}/products/${doc.id}`,
    title: doc.name,
    subtitle: joined(doc.company_name, price(doc.price)),
    image: doc.image_thumbnail ?? null,
    icon: "inventory_2",
  };
}

/** Адрес правки — тот же, что у карточки в списке всех проектов. */
function projectRow(doc: SearchProject): SearchRow | null {
  const href = editHref(doc);
  if (!href) return null;
  return {
    key: `project:${doc.id}`,
    kind: "projects",
    href,
    title: doc.name,
    subtitle: joined(doc.is_idea ? "Интерьер" : "Проект", doc.specialist_name),
    image: doc.thumbnail_url ?? null,
    icon: doc.is_idea ? "chair" : "photo_library",
  };
}

function kindResult<T>(branch: BranchResult | undefined, toRow: (doc: T) => SearchRow | null): KindResult {
  if (!branch) return { ok: false, error: "Поиск не вернул этот раздел." };
  if (!branch.ok) return { ok: false, error: branch.error };
  return {
    ok: true,
    found: branch.found,
    rows: branch.hits
      .map((hit) => toRow(hit.document as T))
      .filter((row): row is SearchRow => row !== null),
  };
}

export type EntityResults =
  | { ok: true; byKind: Record<Exclude<SearchKind, "screens">, KindResult> }
  | { ok: false; error: string };

/**
 * Заказ в выдаче: номер, кто и у кого заказал, статус. Ведёт на ленту с
 * открытой карточкой: у заказа своего экрана нет, карточка живёт в адресе
 * ленты. Заказы ищет api-server, а не Typesense: их там нет, и жалоба с
 * номером заказа или телефоном клиента раньше заставляла идти в раздел
 * заказов и искать там.
 */
function orderRow(row: AdminOrderRow): SearchRow {
  return {
    key: `order:${row.id}`,
    kind: "orders",
    href: `/admin/orders?order=${row.id}`,
    title: `Заказ ${orderNumber(row)}`,
    subtitle: joined(
      row.customer_name || null,
      phonePretty(row.phone) || null,
      row.company?.name,
      statusLabel(row.status),
    ),
    image: null,
    icon: "shopping_bag",
  };
}

async function ordersBranch(query: string, signal?: AbortSignal): Promise<KindResult> {
  try {
    const page = await fetchAdminOrders({ q: query, include_test: false }, signal);
    return { ok: true, found: page.total, rows: page.items.slice(0, PER_BRANCH).map(orderRow) };
  } catch (error) {
    return { ok: false, error: error instanceof Error ? error.message : "Поиск заказов не ответил." };
  }
}

export async function searchEntities(query: string, signal?: AbortSignal): Promise<EntityResults> {
  const options = { cityId: "", page: 1, perPage: PER_BRANCH };
  const [result, orders] = await Promise.all([
    searchAll(
      [
        secondaryBranch("companies", query, options),
        secondaryBranch("specialists", query, options),
        productsBranch(query, "", PER_BRANCH),
        secondaryBranch("projects", query, options),
      ],
      signal,
    ),
    ordersBranch(query, signal),
  ]);
  if (!result.ok) {
    return {
      ok: false,
      error:
        result.status === 429
          ? "Слишком много запросов. Подождите немного."
          : result.status === null
            ? "Нет связи с сервером."
            : "Поиск не ответил.",
    };
  }
  const [companies, specialists, products, projects] = result.results;
  return {
    ok: true,
    byKind: {
      companies: kindResult(companies, companyRow),
      specialists: kindResult(specialists, specialistRow),
      products: kindResult(products, productRow),
      projects: kindResult(projects, projectRow),
      orders,
    },
  };
}
