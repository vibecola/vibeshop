/**
 * Почему опубликованное не видят покупатели: причины и слова о них (NEC-412).
 *
 * «Опубликован» значит только то, что человек нажал кнопку. Видно ли товар в
 * каталоге, решает ещё несколько условий, и все они лежат не в товаре:
 * категория, проверка и показ профиля компании, город. Раньше экран говорил
 * «Опубликован», а покупатели товара не видели, и компания не знала почему.
 *
 * Условия повторяют `product_is_public` и `project_is_public` из
 * `api-server/app/typesense/visibility.py`. Город в `is_public` не входит, но
 * лента приложения фильтрует по нему (`select_scope` в
 * `app/services/feed/product_catalog.py`): компания без города и без «по всей
 * России» не попадает ни в один город.
 *
 * Слова живут здесь, а не в экранах: одну и ту же причину называют плашка
 * списка, баннер над ним и объяснение в карточке, и назвать её по-разному им
 * нельзя. Голос нейтральный («профиль компании»), потому что те же экраны
 * открывает админка. Про специалиста голос «ваш»: его экраны у админа свои.
 */

export type HiddenReason =
  | "no_category"
  | "category_pending"
  | "company_unverified"
  | "company_hidden"
  | "no_city"
  | "specialist_unverified"
  | "specialist_hidden"
  | "project_blocked";

export type ReasonCopy = {
  title: string;
  /** Что происходит. */
  text: string;
  /** Что сделать. */
  fix: string;
  /** Подпись действия, если у причины оно есть. Куда оно ведёт, решает экран. */
  actionLabel?: string;
};

export const REASON_COPY: Record<HiddenReason, ReasonCopy> = {
  no_category: {
    title: "Не выбрана категория",
    text: "Без категории товар не попадает ни на одну полку каталога.",
    fix: "Выберите категорию. Если товар пришёл из выгрузки, разложите его папку по полкам.",
    actionLabel: "Выбрать категорию",
  },
  category_pending: {
    title: "Категория ещё на проверке",
    text: "Это новая категория, и модератор её пока не одобрил. До одобрения товары в ней скрыты.",
    fix: "Дождитесь проверки или выберите похожую категорию из списка.",
    actionLabel: "Выбрать другую",
  },
  company_unverified: {
    title: "Компания ещё на проверке",
    text: "Модератор проверяет профиль компании. Пока проверка идёт, покупатели не видят её товары.",
    fix: "Ничего делать не нужно. Товары появятся сами, когда проверка закончится.",
  },
  company_hidden: {
    title: "Профиль компании скрыт",
    text: "Пока профиль скрыт, покупатели не видят ни его, ни товары компании.",
    fix: "Опубликуйте профиль, и товары вернутся в каталог.",
    actionLabel: "Открыть профиль",
  },
  no_city: {
    title: "Не указан город",
    text: "Покупатели видят товары своего города. Компания без города не попадает ни в один.",
    fix: "Укажите в профиле города, где вы работаете, или включите работу по всей России.",
    actionLabel: "Указать город",
  },
  specialist_unverified: {
    title: "Профиль ещё на проверке",
    text: "Модератор проверяет ваш профиль. Пока проверка идёт, ваши работы видите только вы.",
    fix: "Ничего делать не нужно. Работы появятся сами, когда проверка закончится.",
  },
  specialist_hidden: {
    title: "Профиль скрыт",
    text: "Пока профиль скрыт, люди не видят ни его, ни ваши работы.",
    fix: "Опубликуйте профиль, и работы снова станут видны.",
    actionLabel: "Открыть профиль",
  },
  project_blocked: {
    title: "Скрыто модератором",
    text: "Модератор снял эту публикацию с показа. Сейчас её видите только вы.",
    fix: "Напишите в поддержку: там объяснят причину и что поправить.",
    actionLabel: "Написать в поддержку",
  },
};

/** Всё, что нужно знать о компании, чтобы сказать, видны ли её товары. */
export type CompanyVisibility = {
  is_verified: boolean | null;
  is_published: boolean | null;
  is_nationwide: boolean | null;
  cities: unknown[] | null;
};

/**
 * Причины уровня компании: они прячут все её товары разом.
 *
 * Везде `=== false`, а не `!== true`. `null` у гейта значит «api-server
 * промолчал», и сказать компании «ваши товары никто не видит» на основании
 * молчания нельзя. С городами так же: `null` вместо списка — не пустой список.
 */
export function companyHiddenReasons(company: CompanyVisibility | null): HiddenReason[] {
  if (!company) return [];
  const reasons: HiddenReason[] = [];
  if (company.is_verified === false) reasons.push("company_unverified");
  if (company.is_published === false) reasons.push("company_hidden");
  if (
    company.is_nationwide === false &&
    Array.isArray(company.cities) &&
    company.cities.length === 0
  ) {
    reasons.push("no_city");
  }
  return reasons;
}

/** Причины уровня специалиста: они прячут все его работы разом. */
export function specialistHiddenReasons(
  specialist: { is_verified: boolean | null; is_published: boolean | null } | null,
): HiddenReason[] {
  if (!specialist) return [];
  const reasons: HiddenReason[] = [];
  if (specialist.is_verified === false) reasons.push("specialist_unverified");
  if (specialist.is_published === false) reasons.push("specialist_hidden");
  return reasons;
}

/** Где товар стоит для покупателя. Одно правило на плитки кабинета и админки. */
export type ProductShelf = "no_category" | "draft" | "hidden" | "on_shelf";

export const PRODUCT_SHELF_LABEL: Record<ProductShelf, string> = {
  no_category: "Ждёт категории",
  draft: "Черновик",
  hidden: "Не виден покупателям",
  on_shelf: "На витрине",
};

/**
 * Состояние товара по документу Typesense.
 *
 * «Опубликован» среди состояний нет: это нажатая кнопка, а не факт о витрине.
 * Админская плитка писала его по одному `is_published`, а карточка того же
 * товара отвечала «Покупатели не видят этот товар».
 *
 * `is_public` из индекса покрывает категорию, проверку и показ компании. Город
 * в него не входит, и его видно по `is_nationwide` и `city_ids` того же
 * документа: по ним же отсекает лента приложения. Кабинет знает про город ещё и
 * по карточке компании и передаёт `shelfBlocked`. Админка листает товары разных
 * компаний, и у неё есть только документ.
 */
export function productShelf(
  doc: {
    category_id?: number;
    is_published?: boolean;
    is_public?: boolean;
    is_nationwide?: boolean;
    city_ids?: unknown[];
  },
  shelfBlocked = false,
): ProductShelf {
  if (doc.category_id === 0) return "no_category";
  if (doc.is_published !== true) return "draft";
  const noCity =
    doc.is_nationwide === false && Array.isArray(doc.city_ids) && doc.city_ids.length === 0;
  if (shelfBlocked || doc.is_public === false || noCity) return "hidden";
  return "on_shelf";
}

/**
 * Причины уровня товара. Категория принадлежит группе, и `null` у неё значит
 * «папка выгрузки ещё не разложена». Неодобренную категорию видно по дереву;
 * без дерева (`isVerified` неизвестен) эту причину не называем.
 */
export function productHiddenReasons(product: {
  categoryId: number | null;
  categoryVerified: boolean | null;
}): HiddenReason[] {
  if (product.categoryId === null) return ["no_category"];
  if (product.categoryVerified === false) return ["category_pending"];
  return [];
}
