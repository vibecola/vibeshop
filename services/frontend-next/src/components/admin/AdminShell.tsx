import { cookies } from "next/headers";

import { AdminSearch, AdminSearchButton } from "@/components/admin/AdminSearch";
import { TeamTrackingOff } from "@/components/admin/TeamTrackingOff";
import { FontIcons } from "@/components/icons/FontIcons";
import { TrackerScripts } from "@/components/site/TrackerScripts";
import { UiProviders } from "@/components/ui/UiProviders";
import { CabinetChrome, type CabinetNavItem } from "@/components/cabinet/CabinetChrome";
import { screensOf } from "@/lib/admin-search";
import { NAV_GROUPS_COOKIE, parseOpenGroups } from "@/lib/nav-groups";
import { SIDEBAR_COOKIE, parseSidebarCollapsed } from "@/lib/sidebar-pref";
import type { User } from "@/lib/session";

/**
 * Каркас админ-панели.
 *
 * Собственной вёрстки здесь нет: сайдбар, мобильное меню и шапка те же, что у
 * кабинетов, и второй их экземпляр разошёлся бы с первым. От кабинета админка
 * отличается тремя вещами, и все три — пропсы `CabinetChrome`: сворачиваемые
 * группы меню, отсутствие «Аккаунта» в подвале и фиксированные имя с иконкой
 * вместо логотипа компании.
 *
 * Группы разложены по задачам, а не по типу данных. Раньше были «Сущности» из
 * двенадцати пунктов и «Операции», где рядом лежали платежи, аналитика и версии
 * приложения: чтобы найти экран, надо было помнить, куда его положили. Теперь
 * группа отвечает на вопрос «чем я сейчас занят».
 */

const NAV: CabinetNavItem[] = [
  // Без группы: видны всегда, сворачивать их некуда. Дашборд открывается после
  // входа, журнал нужен при разборе любого вопроса из любой группы.
  { href: "/admin/dashboard", icon: "dashboard", label: "Дашборд" },
  // Кто что изменил: товары, профили, настройки, входы. Это не входящие: там
  // то, что пишут нам, а здесь то, что делаем мы и компании.
  { href: "/admin/activity", icon: "history", label: "Журнал действий", short: "Журнал" },

  // Заказы площадки. Тоже без группы: это не содержимое одного раздела, а
  // ежедневный вопрос «идёт ли торговля» — сколько заказов, чьи они и где
  // встали. Правит заказы только компания в своём кабинете; здесь их смотрят.
  { href: "/admin/orders", icon: "shopping_bag", label: "Заказы" },
  // У кого из компаний какой промокод. Рядом с заказами: это вопрос того же
  // ряда «как идёт торговля», и список «кто сколько даёт» иначе вёлся бы в
  // переписке. Правят промокод на экране компании, здесь его смотрят.
  { href: "/admin/discounts", icon: "sell", label: "Промокод", short: "Промокоды" },
  // Кто из дизайнеров создаёт заявки и какие компании на них отвечают. Ведут
  // заявку дизайнер и компания в своих кабинетах; здесь их смотрят.
  { href: "/admin/procurement", icon: "request_quote", label: "Комплектация" },
  // Что стало с письмами: рассылки заявок за период и чья почта отвечает отказом.
  { href: "/admin/mail", icon: "mail", label: "Почта" },

  // Всё, где кто-то ждёт ответа. Раньше эти три пункта лежали в трёх разных
  // группах, и узнать, есть ли работа, можно было только обойдя их все.
  {
    group: "Входящие",
    href: "/admin/support",
    icon: "support_agent",
    label: "Тех. поддержка",
    short: "Поддержка",
    support: true,
  },
  // Мобильный близнец тех. поддержки и намеренно не она: там тред с ответами
  // и непрочитанным, здесь одностороннее сообщение из приложения, которое
  // читают и закрывают. Соседство в меню — единственное, что у них общего.
  { group: "Входящие", href: "/admin/app-feedback", icon: "mobile", label: "Обращения из приложения", short: "Обращения" },
  { group: "Входящие", href: "/admin/videos/moderation", icon: "reviews", label: "Модерация видео" },

  { group: "Компании и специалисты", href: "/admin/companies", icon: "storefront", label: "Компании" },
  { group: "Компании и специалисты", href: "/admin/specialists", icon: "engineering", label: "Специалисты" },
  { group: "Компании и специалисты", href: "/admin/companies/priority", icon: "hotel_class", label: "Приоритет компаний" },
  { group: "Компании и специалисты", href: "/admin/specialists/priority", icon: "hotel_class", label: "Приоритет специалистов" },
  // Регистрация компаний и специалистов закрыта кодом, и выдают его им.
  { group: "Компании и специалисты", href: "/admin/invite-codes", icon: "key", label: "Инвайт-коды" },
  // Спорные ситуации с деньгами компаний: пополнения и списания.
  { group: "Компании и специалисты", href: "/admin/payments", icon: "payments", label: "Платежи" },

  { group: "Контент", href: "/admin/products", icon: "inventory_2", label: "Товары" },
  { group: "Контент", href: "/admin/projects", icon: "photo_library", label: "Проекты" },
  { group: "Контент", href: "/admin/interiors", icon: "chair", label: "Интерьеры" },
  { group: "Контент", href: "/admin/articles", icon: "article", label: "Статьи" },
  { group: "Контент", href: "/admin/videos", icon: "movie", label: "Видео" },

  { group: "Каталог", href: "/admin/categories", icon: "category", label: "Категории" },
  { group: "Каталог", href: "/admin/attributes", icon: "tune", label: "Атрибуты" },
  // Не дубль соседа сверху. Там плоский справочник из 375 характеристик, здесь
  // дерево: какой полке что обязательно и в каких значениях. Пока связка
  // «категория ↔ характеристика» пуста, справочник отвечает на вопрос «что у нас
  // вообще есть», а этот экран — «что нужно вот здесь».
  {
    group: "Каталог",
    href: "/admin/catalog-attributes",
    icon: "checklist",
    label: "Характеристики категорий",
    short: "Характеристики",
  },
  { group: "Каталог", href: "/admin/specializations", icon: "workspace_premium", label: "Специализации" },
  { group: "Каталог", href: "/admin/master-works", icon: "handyman", label: "Работы мастеров", short: "Работы" },
  { group: "Каталог", href: "/admin/segments", icon: "segment", label: "Сегменты" },
  { group: "Каталог", href: "/admin/rooms", icon: "meeting_room", label: "Комнаты" },
  { group: "Каталог", href: "/admin/room-categories", icon: "room_preferences", label: "Категории комнат" },
  { group: "Каталог", href: "/admin/cities", icon: "location_city", label: "Города" },
  { group: "Каталог", href: "/admin/residential-complexes", icon: "location_on", label: "Жилые комплексы", short: "ЖК" },

  { group: "Импорт", href: "/admin/catalog-import", icon: "upload_file", label: "Импорт каталога" },
  { group: "Импорт", href: "/admin/importers", icon: "tune", label: "Парсеры компаний" },

  // Аккаунты приложения: баланс, генерации, начисление генераций сотрудникам.
  // Первым в группе: к нему приходят чаще, чем к лентам и версиям.
  { group: "Приложение", href: "/admin/app-users", icon: "group", label: "Пользователи" },
  // Не список проектов или товаров, а их лента глазами приложения: порядок,
  // страницы, повторы. Правкой проектов и товаров занимается «Контент».
  { group: "Приложение", href: "/admin/feed-preview", icon: "grid_view", label: "Ленты в приложении", short: "Ленты" },
  // Экран поиска приложения, все вкладки: те же ручки api-server, что у него
  // (чередование компаний в товарах, компании по ассортименту). Песочница
  // Typesense ниже этой раскладки не видит.
  { group: "Приложение", href: "/admin/app-search", icon: "search", label: "Поиск в приложении", short: "Поиск" },
  { group: "Приложение", href: "/admin/app-notifications", icon: "notifications", label: "Уведомления" },
  { group: "Приложение", href: "/admin/app-versions", icon: "system_update_alt", label: "Версии приложения" },

  { group: "Аналитика", href: "/admin/analytics-live", icon: "monitoring", label: "Живой поток событий" },
  { group: "Аналитика", href: "/admin/content-analytics", icon: "analytics", label: "Аналитика контента" },
  { group: "Аналитика", href: "/admin/app-audience", icon: "groups", label: "Аудитория приложения" },
  { group: "Аналитика", href: "/admin/app-installs", icon: "apk_install", label: "Установки приложения" },

  { group: "ИИ", href: "/admin/ai-generation", icon: "star_shine", label: "Генерация" },
  { group: "ИИ", href: "/admin/visual-search", icon: "image_search", label: "Поиск по фото" },

  { group: "Typesense", href: "/admin/typesense/presets", icon: "tune", label: "Пресеты" },
  { group: "Typesense", href: "/admin/typesense/search", icon: "search", label: "Поиск" },
  { group: "Typesense", href: "/admin/typesense/synonyms", icon: "dictionary", label: "Синонимы" },
  { group: "Typesense", href: "/admin/typesense/stopwords", icon: "block", label: "Стоп-слова" },
  // Единственный пункт группы, который не настраивает поиск, а пересобирает
  // его содержимое, поэтому стоит последним. Раньше это делали curl'ом из
  // консоли, и список коллекций надо было помнить наизусть.
  { group: "Typesense", href: "/admin/typesense/reindex", icon: "sync", label: "Реиндекс" },
];

/**
 * Нижняя панель на телефоне, слева направо. Четыре раздела, куда заходят
 * каждый день: сводка, торговля, обращения и компании. Остальные тридцать с
 * лишним — в ящике «Ещё» по тем же группам, что в сайдбаре, с поиском сверху:
 * до любого экрана два нажатия или несколько букв.
 *
 * Каждый адрес здесь обязан существовать и рисовать `AdminShell`: иначе панель
 * исчезает ровно там, куда только что нажали.
 */
const BOTTOM_NAV = ["/admin/dashboard", "/admin/orders", "/admin/support", "/admin/companies"];

/**
 * Что раскрыто, пока человек меню не трогал. Входящие — потому что с них
 * начинается день. Группа текущей страницы раскрывается сверх этого сама, см.
 * `CabinetChrome`.
 */
const DEFAULT_OPEN_GROUPS = ["Входящие"];

/** Разделы для поиска по админке: то же меню, см. `screensOf`. */
const SCREENS = screensOf(NAV);

type Props = {
  user: User;
  /** Текущий путь — для подсветки активного пункта. */
  current: string;
  children: React.ReactNode;
};

export async function AdminShell({ user, current, children }: Props) {
  const jar = await cookies();
  const openGroups = parseOpenGroups(jar.get(NAV_GROUPS_COOKIE)?.value) ?? DEFAULT_OPEN_GROUPS;
  const collapsed = parseSidebarCollapsed(jar.get(SIDEBAR_COOKIE)?.value);
  return (
    <>
      {/* Тег остаётся: без него переход из админки в кабинет клиентской
          навигацией остался бы без трекера. Молчать его заставляет пометка. */}
      <TrackerScripts />
      <TeamTrackingOff />
      <FontIcons />
      {/* Провайдеры у каркаса, а не только у страницы: переключатель аккаунтов
          в шапке спрашивает подтверждение и показывает тост, а пять экранов
          админки своих `UiProviders` не ставят. Без них вопрос молча отвечал
          бы «нет», и крестик не делал бы ничего. Страницы, которые ставят
          свои, получают их поверх, для своего содержимого. */}
      <UiProviders>
      <CabinetChrome
        title={user.username || user.email || "Администратор"}
        subtitle="Администратор"
        avatar={{ src: null, shape: "circle", placeholderIcon: "admin_panel_settings" }}
        nav={NAV}
        openGroups={openGroups}
        collapsible
        initialCollapsed={collapsed}
        sidebarTop={<AdminSearch screens={SCREENS} />}
        drawerTop={<AdminSearchButton />}
        bottomNav={BOTTOM_NAV}
        current={current}
        // Бейджа «Привяжите email» у админа нет: страницы аккаунта в его меню
        // тоже нет, и звать привязывать почту туда, куда он не может пройти,
        // значило бы показать тупик.
        emailStatus="unknown"
        accountLink={false}
        supportCountPath="/api/admin/support/unread-count"
        userId={user.id || null}
        audience="admin"
      >
        {children}
      </CabinetChrome>
      </UiProviders>
    </>
  );
}
