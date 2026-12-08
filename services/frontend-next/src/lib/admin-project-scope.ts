/**
 * Проекты глазами администратора: интерьеры редакции и работы одного
 * специалиста.
 *
 * На FastAPI это уже был один экран на два раздела: `admin/interiors.html` и
 * `admin/edit_interior.html` разводились флагом `is_admin_authored` — заголовок,
 * подпись, адрес «назад», адрес «добавить» и база адресов правки. Здесь тот же
 * приём записан областью, как у кабинета специалиста
 * (`expert-project-scope.ts`), у пульта импорта (`catalog-import-scope.ts`) и у
 * роликов (`videos-scope.ts`).
 *
 * `AdminProjectScope` расширяет кабинетную `ProjectScope`, а не повторяет её:
 * плитка списка (`components/expert-projects/ProjectCard`) читает оттуда адрес
 * правки, значок и подписи, и второе описание тех же полей разъехалось бы с
 * первым на первой правке. Здесь дописано только то, чего у специалиста нет и
 * быть не может: админский фильтр выдачи, имя автора, действия прямо из списка
 * и крошки.
 *
 * Флага «я админка» в общих компонентах при этом не появляется. Область — это
 * данные: адреса ручек, адреса ссылок, подписи и набор разрешённых действий.
 *
 * ## Чего область не чинит
 *
 * Обе страницы правки ведут в `/api/admin/projects`, а он создаёт **только**
 * сборные интерьеры: `admin_create_project` в api-server пишет
 * `is_idea: True` и `created_by_admin: True` мимо того, что прислали
 * (`ProjectAdminCreate.is_idea` принимается и игнорируется). Поэтому у обеих
 * областей `isIdea: true`, а список работ специалиста не сужен по `is_idea`:
 * иначе созданное на этом экране на нём же и не появилось бы.
 */

import type { ProjectScope } from "./expert-project-scope";

export type AdminProjectScope = ProjectScope & {
  /**
   * Чем сузить выдачу поверх админского ключа поиска. Части складываются
   * через `&&`, как и в оригинале.
   *
   * Ключ `/api/search/key/admin` не ограничивает ничего, поэтому раздел
   * задаётся только этим фильтром: у интерьеров редакции это
   * `created_by_admin:true`, у работ специалиста — его номер.
   */
  searchFilter: string[];

  /** Специалист, в контексте которого открыт экран. `null` — раздел редакции. */
  specialistId: number | null;

  /** Подпись под заголовком админской страницы. */
  pageLead: string;

  /**
   * Показывать ли на плитке, портфолио это или интерьер, и фильтр вида над
   * списком.
   *
   * У специалиста в одном списке лежит и то, и другое: разделять их нечем и
   * незачем, зато человеку надо видеть, что он открывает.
   */
  showKind: boolean;

  /**
   * Показывать ли автора на плитке и фильтр «Все / Редакция / Специалисты».
   * Включено в общем списке сборных интерьеров.
   */
  showAuthor: boolean;

  /**
   * Вторая кнопка создания в шапке списка (например, «Добавить интерьер» рядом
   * с «Добавить проект» на экране специалиста).
   */
  secondaryNewButton?: { label: string; href: string };

  /**
   * Поле «Автор» в редакторе. Есть только у интерьеров редакции: у работы
   * специалиста автор — сам специалист, и вписывать туда что-то ещё значит
   * подписать чужую работу другим именем.
   */
  authorField: boolean;

  /**
   * Что подставить в `author_name` новой записи. `null` — взять имя
   * специалиста: `ProjectAdminCreate` требует это поле у любого проекта, а
   * оригинал слал его только у редакционных интерьеров и получал 422.
   */
  authorDefault: string | null;

  /** Крошки над заголовком. Последнее звено рисуется без ссылки. */
  crumbs: { href: string; label: string }[];
};

/** Значение `words` у обеих областей мужского рода: на это опираются пустые экраны. */
export const ADMIN_INTERIORS_SCOPE: AdminProjectScope = {
  kind: "interior",
  // Сервер всё равно поставит `true` сам, но здесь это ещё и правда про
  // раздел: интерьеры редакции лежат в той же коллекции, что и всё остальное.
  isIdea: true,
  listHref: "/admin/interiors",
  newHref: "/admin/interiors/new",
  navHref: "/admin/interiors",
  searchFilter: ["is_idea:true"],
  specialistId: null,
  showKind: false,
  showAuthor: true,
  authorField: true,
  authorDefault: "Благоустрой",
  crumbs: [],
  pageLead: "Сборные интерьеры редакции и специалистов.",
  // Планировок нет ни у одного админского экрана: ручек `/plans` в
  // `/api/admin/projects` не существует вовсе.
  sections: { plans: false, technologies: true, products: true, object: false },
  list: {
    title: "Сборные интерьеры",
    lead: "Сборные интерьеры редакции и специалистов.",
    newButton: "Добавить интерьер",
    icon: "scene",
    emptyTitle: "Интерьеров пока нет",
    emptyLead: "Добавьте первый сборный интерьер — от редакции или от имени специалиста.",
    emptyButton: "Добавить интерьер",
    notFoundTitle: "Ничего не найдено",
    errorTitle: "Не удалось загрузить интерьеры",
    searchLabel: "Поиск по интерьерам",
    searchPlaceholder: "Поиск по названию",
    words: { one: "интерьер", few: "интерьера", many: "интерьеров" },
  },
  editor: {
    backLabel: "Назад к интерьерам",
    createTitle: "Новый интерьер",
    editTitle: "Редактирование интерьера",
    nameLabel: "Название интерьера",
    namePlaceholder: "Например: Скандинавская гостиная с диваном и стеллажом",
    descriptionLabel: "Описание",
    descriptionPlaceholder: "Опишите интерьер: стиль, настроение, какие товары использованы",
    deleteTitle: "Удалить интерьер?",
    deleteMessage: "Интерьер и его связи с товарами будут удалены безвозвратно.",
    savedToast: "Интерьер сохранён",
    loadErrorFallback: "Ошибка загрузки интерьера",
    backFromError: "Вернуться к интерьерам",
    publishNeedsProduct: true,
  },
};

/**
 * Работы одного специалиста глазами админа.
 *
 * Область собирается функцией, потому что зависит от номера в адресе. Зовут её
 * серверные компоненты страниц, а в клиент уезжает уже готовый объект: через
 * эту границу проходят данные, но не функции.
 */
export function adminSpecialistProjectsScope(specialistId: number): AdminProjectScope {
  const listHref = `/admin/specialists/${specialistId}/projects`;
  return {
    kind: "portfolio",
    isIdea: false,
    listHref,
    newHref: `${listHref}/new`,
    navHref: "/admin/specialists",
    // Без `is_idea` намеренно: у специалиста в этом списке и портфолио, и
    // интерьеры; переключить вид можно вкладкой над списком.
    searchFilter: [`specialist_id:${specialistId}`],
    specialistId,
    showKind: true,
    showAuthor: false,
    secondaryNewButton: {
      label: "Добавить интерьер",
      href: `${listHref}/new?kind=interior`,
    },
    authorField: false,
    authorDefault: null,
    crumbs: [{ href: "/admin/specialists", label: "Специалисты" }],
    pageLead: "Работы специалиста: правка и публикация.",
    sections: { plans: false, technologies: true, products: false, object: true },
    list: {
      title: "Проекты специалиста",
      lead: "Работы специалиста: правка и публикация.",
      newButton: "Добавить проект",
      icon: "home_work",
      emptyTitle: "Проектов пока нет",
      emptyLead: "Добавьте первый проект для этого специалиста.",
      emptyButton: "Добавить проект",
      notFoundTitle: "Ничего не найдено",
      errorTitle: "Не удалось загрузить проекты",
      searchLabel: "Поиск по проектам",
      searchPlaceholder: "Поиск по названию",
      words: { one: "проект", few: "проекта", many: "проектов" },
    },
    editor: {
      backLabel: "Назад к проектам",
      createTitle: "Новый проект",
      editTitle: "Редактирование проекта",
      nameLabel: "Название проекта",
      namePlaceholder: "Например: Кухня в стиле неоклассика",
      descriptionLabel: "Описание проекта",
      descriptionPlaceholder: "Опишите задачу, процесс работы и результат",
      deleteTitle: "Удалить проект?",
      deleteMessage: "Это действие необратимо: проект пропадёт у специалиста.",
      savedToast: "Проект сохранён",
      loadErrorFallback: "Ошибка загрузки проекта",
      backFromError: "Вернуться к проектам",
      // Товар требует сервер только у того, что создано в админке. Проект,
      // заведённый самим специалистом, публикуется и без товаров, поэтому
      // здесь `false`, а настоящее правило редактор берёт из ответа сервера
      // (`created_by_admin`).
      publishNeedsProduct: false,
    },
  };
}
