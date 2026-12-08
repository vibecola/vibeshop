/**
 * Чей импорт на экране: адреса ручек и ссылок раздела.
 *
 * NEC-544 требует, чтобы кабинет и админка показывали про один импорт одно и
 * то же. До этого они показывали разное: компания видела пульт с источниками,
 * а админ — список задач без единого источника, и на вопрос «почему у них
 * товары не обновляются» отвечал по переписке, а не по экрану.
 *
 * Разводим адресами, а не флагом «я админка». Флаг означал бы, что общий
 * компонент знает, кто его открыл, и первое же «если админ, то ещё и вот это»
 * превратило бы один экран обратно в два. Здесь же различие ровно в том, в чём
 * оно есть на сервере: часть ручек импорта берёт компанию из сессии, часть —
 * из адреса, и company-версия, позванная админом, отдаёт не отказ, а пустоту.
 *
 * Правка, удаление и запуск ленты сюда не попали намеренно: у них общий адрес
 * `/api/import/feeds/{id}`, и обе роли ходят по нему (`_require_company_or_admin`
 * в `api-server/app/routers/imports.py`). Различать там нечего.
 */

export type ImportScope = {
  /**
   * Компания, чей импорт на экране. Есть всегда, даже в кабинете: список задач
   * берёт её параметром запроса, а не из сессии.
   */
  companyId: number;
  /**
   * Та же компания, когда её приходится называть серверу явно, и `null`, когда
   * он берёт её из сессии.
   *
   * Отдельно от `companyId`, потому что это не «кто смотрит», а «откуда сервер
   * узнаёт компанию», и от этого зависят два разных ответа. Ключ поиска
   * кабинета уже сужен до своей компании, и фильтр поверх него был бы вторым
   * замком на той же двери; админский ключ не сужен ничем, и без имени
   * компании посчитал бы весь каталог сайта. Со списком парсеров та же
   * история: компанейский адрес идёт без id, админский — с id и отвечает 403
   * сессии компании.
   */
  pathCompanyId: number | null;
  /** Ленты: список и заведение. */
  feedsEndpoint: string;
  /**
   * Проба ссылки (NEC-545): что мы прочитаем по ней, до создания источника.
   *
   * Отдельным полем, а не `${feedsEndpoint}/probe`: у админского адреса
   * компания стоит в пути перед `feeds`, и склейка суффиксом работала бы
   * случайно, пока кто-нибудь не поменяет форму одного из двух адресов.
   */
  probeEndpoint: string;
  /** Очередь категорий: список и ответ. */
  mappingEndpoint: string;
  /** Пульт. */
  dashboardHref: string;
  /** Очередь категорий. */
  mappingHref: string;
  /**
   * Раскладка товаров папки по полкам: обзор с подсказками и запись.
   *
   * Отдельным полем, как `probeEndpoint`: у админского адреса компания стоит в
   * пути, и склейка суффиксом держалась бы на совпадении формы двух адресов.
   */
  placementEndpoint: string;
  /** Какие папки ещё лежат в общих разделах. Одним запросом на очередь и пульт. */
  placementSummaryEndpoint: string;
  /** Экран «Разложить по полкам». Папка приезжает параметром `folder`. */
  placementHref: string;
  /**
   * Инструкция по заполнению файла, или `null`, когда её отсюда не открыть.
   *
   * `/catalog-import/guide` — страница кабинета компании, и админа её гейт
   * отправляет на `/login`. Кнопка, которая выкидывает из админки, хуже её
   * отсутствия; инструкция при этом адресована компании, а не поддержке.
   */
  guideHref: string | null;
  /**
   * Можно ли отсюда ставить правила источника (NEC-547).
   *
   * Это не флаг «я админка», а имя того, чем экраны различаются: подбор и
   * запись правил живут на админских адресах (`/api/import/admin/feeds/...`)
   * и сессии компании отвечают 403. Правило — часть разговора о том, что у
   * магазина в выгрузке, и ставит его тот, кто этот разговор ведёт.
   */
  canSetFeedRules: boolean;
  /**
   * Товары этой компании: куда ведёт «К товарам» после удачного импорта.
   *
   * Адрес здесь, а не в мастере, потому что мастер один на оба кабинета, а
   * админский `/admin/companies/{id}/products` компании отвечает редиректом на
   * `/login`. Кнопка «Готово, посмотреть товары» выкидывала бы её из кабинета.
   */
  productsHref: string;
  /** Выгрузка каталога в шаблон: файл. Выбор категорий — параметрами запроса. */
  exportEndpoint: string;
  /** Выгрузка каталога: из чего выбирать (категории с числом товаров). */
  exportCategoriesEndpoint: string;
};

/** Кабинет компании: свой импорт, компания в основном из сессии. */
export function cabinetImportScope(companyId: number): ImportScope {
  return {
    companyId,
    pathCompanyId: null,
    feedsEndpoint: "/api/import/companies/feeds",
    probeEndpoint: "/api/import/companies/feeds/probe",
    mappingEndpoint: "/api/import/companies/category-mappings",
    dashboardHref: "/catalog-import",
    mappingHref: "/catalog-import/mapping",
    placementEndpoint: "/api/import/companies/category-mappings/placement",
    placementSummaryEndpoint: "/api/import/companies/category-mappings/placement-summary",
    placementHref: "/catalog-import/mapping/place",
    guideHref: "/catalog-import/guide",
    canSetFeedRules: false,
    productsHref: "/products",
    exportEndpoint: "/api/import/companies/export",
    exportCategoriesEndpoint: "/api/import/companies/export/categories",
  };
}

/** Админка: тот же импорт, но про конкретную компанию. */
export function adminImportScope(companyId: number): ImportScope {
  return {
    companyId,
    pathCompanyId: companyId,
    feedsEndpoint: `/api/import/admin/companies/${companyId}/feeds`,
    probeEndpoint: `/api/import/admin/companies/${companyId}/feeds/probe`,
    mappingEndpoint: `/api/import/admin/companies/${companyId}/category-mappings`,
    dashboardHref: `/admin/companies/${companyId}/catalog-import`,
    mappingHref: `/admin/companies/${companyId}/catalog-import/mapping`,
    placementEndpoint: `/api/import/admin/companies/${companyId}/category-mappings/placement`,
    placementSummaryEndpoint: `/api/import/admin/companies/${companyId}/category-mappings/placement-summary`,
    placementHref: `/admin/companies/${companyId}/catalog-import/mapping/place`,
    guideHref: null,
    canSetFeedRules: true,
    productsHref: `/admin/companies/${companyId}/products`,
    exportEndpoint: `/api/import/admin/companies/${companyId}/export`,
    exportCategoriesEndpoint: `/api/import/admin/companies/${companyId}/export/categories`,
  };
}
