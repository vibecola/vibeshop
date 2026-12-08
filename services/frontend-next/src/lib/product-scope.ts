/**
 * Чьи товары на экране: адреса ручек, адреса ссылок и область ключа поиска.
 *
 * Список товаров и карточка товара одни на кабинет компании и на админку.
 * В Jinja это уже было так: `templates/admin/edit_product.html` подключал тот
 * же `static/js/edit-product.js`, что и кабинет, и различия внутри скрипта
 * разошлись по восьми `if (isAdmin)`. Флаг — это утверждение, что общий файл
 * знает, кто его открыл, и каждое следующее «а у админа ещё вот так»
 * дописывается туда же, пока экран не превратится обратно в два.
 *
 * Здесь различие названо тем, чем оно является на сервере: часть ручек берёт
 * компанию из сессии, часть — из адреса, и первая, позванная админом, отвечает
 * не отказом, а 400 «укажите company_id». Ровно так же с ключом Typesense:
 * компанейский ключ уже сужен до своей компании, админский не сужен ничем и
 * без имени компании показал бы весь каталог площадки.
 *
 * **Область — только данные, без функций.** Её отдаёт серверная страница
 * клиентскому компоненту пропом, а через эту границу проходит только то, что
 * сериализуется: метод в поле уронил бы страницу на «Functions cannot be
 * passed directly to Client Components». Поэтому адреса лежат шаблонами с
 * `{id}`, а собирают их чистые функции ниже.
 *
 * Чего здесь нет и не будет: правки, удаления, фотографий и порядка фотографий.
 * У них общий адрес `/api/products/{id}/...`, и обе роли ходят по нему —
 * `ProductService` пускает `UserType.ADMIN` мимо проверки владения
 * (`_verify_product_ownership` зовётся только для компании). Различать там
 * нечего.
 */

import type { KeyScope } from "./typesense";

export type ProductScope = {
  /**
   * Компания, чьи товары на экране, или `null` — «сервер возьмёт из сессии».
   *
   * Это не «кто смотрит», а «откуда сервер узнаёт компанию». В кабинете
   * компания известна и странице, и серверу, но называть её незачем: ключ
   * поиска уже сужен, а ручка создания читает её из сессии. Отсюда `null` —
   * он и есть ответ «называть не нужно».
   */
  companyId: number | null;
  /** Какой ключ Typesense просить: `/api/search/key/{scope}`. */
  searchKeyScope: KeyScope;
  /** Список товаров: куда ведут «Все товары» и «Отмена» у нового товара. */
  listHref: string;
  /** Карточка одного товара, шаблоном: `{id}` — номер товара. */
  productHrefTemplate: string;
  /**
   * Форма нового товара.
   *
   * С `?group_id=` это новый вариант существующей группы, и работает он у
   * обеих ролей: `create_product_as_admin` с непустым `product_group_id` не
   * спрашивает ни компанию, ни категорию — они у группы уже есть. Старый
   * скрипт в этом месте уводил админа просто в список товаров, то есть
   * варианта из админки создать было нельзя вовсе.
   */
  newProductHref: string;
  /** Ручка карточки товара для управления, шаблоном: `{id}` — номер товара. */
  loadEndpointTemplate: string;
  /** Ручка создания товара. */
  createEndpoint: string;
  /**
   * Поля, которые сервер не выведет из сессии и обязан получить в теле.
   *
   * У админа это `company_id`: без него `POST /api/admin/products` без группы
   * отвечает 400 «Необходимо указать company_id». У компании пусто — там
   * компания и так своя.
   */
  createExtra: Record<string, number>;
  /** Заголовок вкладки, когда новый товар стал существующим. */
  editDocumentTitle: string;
  /**
   * Можно ли отсюда предложить категорию, которой нет в дереве.
   *
   * Это не «я админка», а имя того, чем роли различаются на сервере:
   * `POST /api/categories/suggest` требует `UserType.COMPANY` и админу отвечает
   * 403. Предложение категории — просьба магазина к модератору, и адресована
   * она как раз тому, кто открыл админку.
   */
  canSuggestCategory: boolean;
  /**
   * Ручка балла заполненности, шаблоном: `{id}` — номер товара. `null` — балла
   * на этом экране нет.
   *
   * Балл — справка модератору для отладки ленты, компании он не показывается.
   * Ручка есть только у админа (`/api/admin/products/{id}/quality`), поэтому
   * различие названо ею, а не флагом «я админка».
   */
  qualityEndpointTemplate: string | null;
  /**
   * Профиль компании: туда ведут объяснения «профиль скрыт» и «не указан
   * город» (`lib/visibility.ts`). У админа это карточка компании в админке.
   */
  profileHref: string;
};

/** Кабинет компании: своя компания, из сессии. */
export function cabinetProductScope(): ProductScope {
  return {
    companyId: null,
    searchKeyScope: "company",
    listHref: "/products",
    productHrefTemplate: "/edit-product/{id}",
    newProductHref: "/add-product",
    loadEndpointTemplate: "/api/products/{id}/manage",
    createEndpoint: "/api/products/",
    createExtra: {},
    editDocumentTitle: "Редактирование товара — Кабинет компании",
    canSuggestCategory: true,
    qualityEndpointTemplate: null,
    profileHref: "/profile",
  };
}

/** Админка: те же экраны, но про конкретную компанию. */
export function adminProductScope(companyId: number): ProductScope {
  const base = `/admin/companies/${companyId}/products`;
  return {
    companyId,
    searchKeyScope: "admin",
    listHref: base,
    productHrefTemplate: `${base}/{id}`,
    newProductHref: `${base}/new`,
    loadEndpointTemplate: "/api/admin/products/{id}",
    createEndpoint: "/api/admin/products",
    createExtra: { company_id: companyId },
    editDocumentTitle: "Редактирование товара — Панель администратора",
    canSuggestCategory: false,
    qualityEndpointTemplate: "/api/admin/products/{id}/quality",
    profileHref: `/admin/companies/${companyId}`,
  };
}

/** Адрес карточки товара. */
export function productHref(scope: ProductScope, productId: number | string): string {
  return scope.productHrefTemplate.replace("{id}", String(productId));
}

/** Ручка карточки товара для управления. */
export function productLoadEndpoint(
  scope: ProductScope,
  productId: number | string,
): string {
  return scope.loadEndpointTemplate.replace("{id}", String(productId));
}

/** Ручка балла заполненности или `null`, если на этом экране балла нет. */
export function productQualityEndpoint(
  scope: ProductScope,
  productId: number | string,
): string | null {
  return scope.qualityEndpointTemplate?.replace("{id}", String(productId)) ?? null;
}

/**
 * Форма нового товара в существующей группе вариантов.
 *
 * `fromId` — товар, с которого нажали «Создать новый товар»: форма придёт
 * заполненной его полями (`lib/variant-template.ts`).
 */
export function newVariantHref(
  scope: ProductScope,
  groupId: number,
  fromId?: number | null,
): string {
  const from = fromId ? `&from=${fromId}` : "";
  return `${scope.newProductHref}?group_id=${groupId}${from}`;
}
