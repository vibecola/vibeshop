/**
 * Портфолио и сборные интерьеры: чем один раздел кабинета отличается от
 * другого.
 *
 * На сервере это одна сущность. Обе страницы читают коллекцию `projects` в
 * Typesense и ходят в те же ручки `/api/projects/me/*`; различает их одно поле
 * — `is_idea`. Работа в портфолио рассказывает, что специалист умеет, интерьер
 * — из каких товаров каталога он собран, и товары есть только у второго.
 *
 * Отсюда решение: экран один, а различия приезжают этим объектом. Копия списка
 * и копия редактора разъехались бы на первой же правке: в оригинале они уже
 * разъехались — `projects-list.js` и `ideas-list.js` отличаются не только
 * словами, но и тем, когда показывают «у вас пока ничего нет».
 *
 * Флага «я интерьеры» здесь намеренно нет: общий компонент не должен знать,
 * кто его открыл. Он знает только то, что ему сказали — какие разделы рисовать,
 * куда вести ссылки и какими словами называть предмет разговора.
 */

import type { IconName } from "@/components/icons";

export type ProjectKind = "portfolio" | "interior";

export type ProjectScope = {
  kind: ProjectKind;
  /**
   * Значение `is_idea` у этого раздела: фильтр выдачи и поле нового документа.
   *
   * Стоит в каждом запросе списка. Без него портфолио показывало бы вперемешку
   * то, что редактируется на двух разных экранах: ключ поиска специалиста
   * сужен до своего автора, но не до своего раздела.
   */
  isIdea: boolean;

  /**
   * Адреса раздела. Только строки, и это ограничение, а не стиль: область
   * собирает серверный компонент страницы и передаёт готовым объектом в
   * клиентский. Через эту границу проходят данные, но не функции, и `editHref`
   * здесь когда-то был методом — Next отвечал на это «Functions cannot be
   * passed directly to Client Components» на первом же заходе. Адрес правки
   * склеивается из `listHref` там, где нужен.
   */
  listHref: string;
  newHref: string;
  /** Адрес раздела в меню кабинета — то, что уезжает в `current` оболочки. */
  navHref: string;

  /** Разделы редактора, которых у соседа нет. */
  sections: {
    plans: boolean;
    technologies: boolean;
    products: boolean;
    /** «Об объекте»: город, ЖК, площадь, комнаты. Для подборок сайта. */
    object: boolean;
  };

  list: {
    title: string;
    lead: string;
    newButton: string;
    /** Значок в карточке без обложки и на пустом экране. */
    icon: IconName;
    emptyTitle: string;
    emptyLead: string;
    emptyButton: string;
    notFoundTitle: string;
    errorTitle: string;
    searchLabel: string;
    /** Подсказка в поле поиска: искать умеем по названию, и только по нему. */
    searchPlaceholder: string;
    /**
     * Слово при числе: «3 проекта», «Показаны все 12 интерьеров». Три формы, а
     * не одна с окончанием: правило склонения одно на весь сервис
     * (`lib/format.ts`), а слово у разделов разное.
     *
     * Оба слова мужского рода, и на это опирается пустой экран поиска: «не
     * подошёл ни один проект / интерьер». Появится раздел со словом другого
     * рода — согласование придётся вынести сюда же, а не чинить по месту.
     */
    words: { one: string; few: string; many: string };
    /** Строка над фильтрами, объясняющая разницу разделов. Убирается крестиком. */
    note?: { title: string; text: string; linkHref: string; linkLabel: string };
  };

  editor: {
    backLabel: string;
    createTitle: string;
    editTitle: string;
    nameLabel: string;
    namePlaceholder: string;
    descriptionLabel: string;
    descriptionPlaceholder: string;
    deleteTitle: string;
    deleteMessage: string;
    savedToast: string;
    loadErrorFallback: string;
    /** Куда зовёт ссылка со страницы, которая не открылась. */
    backFromError: string;
    /**
     * Что обязано быть заполнено до публикации.
     *
     * Фото требует api-server у обоих разделов. Товар — правило интерьера, и
     * оно тоже серверное: пустой интерьер в выдаче ведёт в никуда.
     */
    publishNeedsProduct: boolean;
  };
};

export const PORTFOLIO_SCOPE: ProjectScope = {
  kind: "portfolio",
  isIdea: false,
  listHref: "/expert/portfolio",
  newHref: "/expert/portfolio/new",
  navHref: "/expert/portfolio",
  sections: { plans: true, technologies: true, products: false, object: true },
  list: {
    title: "Портфолио",
    lead: "Здесь хранятся проекты, которые вы добавили в портфолио. Заказчики видят их в вашей карточке при поиске специалиста.",
    newButton: "Новый проект",
    icon: "home_work",
    emptyTitle: "У вас пока нет работ в портфолио",
    emptyLead:
      "Добавьте выполненные проекты — покупатели выбирают специалиста по реальным работам, а не по описанию.",
    emptyButton: "Добавить первый проект",
    notFoundTitle: "Ничего не найдено",
    errorTitle: "Не удалось загрузить проекты",
    searchLabel: "Поиск по проектам",
    searchPlaceholder: "Поиск по названию проекта",
    words: { one: "проект", few: "проекта", many: "проектов" },
  },
  editor: {
    backLabel: "Назад к портфолио",
    createTitle: "Новый проект",
    editTitle: "Редактирование проекта",
    nameLabel: "Название проекта",
    namePlaceholder: "Например: Кухня в стиле неоклассика",
    descriptionLabel: "Описание проекта",
    descriptionPlaceholder: "Опишите задачу, процесс работы и результат...",
    deleteTitle: "Удалить проект?",
    deleteMessage: "Это действие необратимо: проект пропадёт из портфолио.",
    savedToast: "Проект сохранён",
    loadErrorFallback: "Ошибка загрузки проекта",
    backFromError: "Вернуться к портфолио",
    publishNeedsProduct: false,
  },
};

export const INTERIOR_SCOPE: ProjectScope = {
  kind: "interior",
  isIdea: true,
  listHref: "/expert/interiors",
  newHref: "/expert/interiors/new",
  navHref: "/expert/interiors",
  // Планировок и технологий у интерьера нет: он не про то, как шла работа, а
  // про то, из чего собрана комната.
  sections: { plans: false, technologies: false, products: true, object: false },
  list: {
    title: "Сборные интерьеры",
    lead: "Покажите, как товары из каталога смотрятся в реальном интерьере. Покупатели видят ваш интерьер и переходят к товарам прямо из него.",
    newButton: "Новый интерьер",
    // Тот же значок, которым раздел назван в меню кабинета. В оригинале на
    // пустом экране стоял `auto_awesome`, а в меню — другой: человек видел два
    // разных знака для одного места.
    icon: "scene",
    emptyTitle: "У вас пока нет интерьеров",
    emptyLead:
      "Создайте интерьер и добавьте к нему товары из каталога. Покупатели увидят, как товары выглядят в готовом пространстве, и смогут сразу их заказать.",
    emptyButton: "Создать первый интерьер",
    notFoundTitle: "Интерьеры не найдены",
    errorTitle: "Не удалось загрузить интерьеры",
    searchLabel: "Поиск по интерьерам",
    searchPlaceholder: "Поиск по названию интерьера",
    words: { one: "интерьер", few: "интерьера", many: "интерьеров" },
    note: {
      title: "Чем отличается от портфолио?",
      text: "Здесь вы создаёте интерьеры с привязкой к товарам из каталога ЭРА. В портфолио лежат только ваши выполненные работы, без привязки к каталогу.",
      linkHref: "/expert/portfolio",
      linkLabel: "Открыть портфолио",
    },
  },
  editor: {
    backLabel: "Назад к интерьерам",
    createTitle: "Новый интерьер",
    editTitle: "Редактирование интерьера",
    nameLabel: "Название интерьера",
    namePlaceholder: "Например: Скандинавская гостиная с диваном и стеллажом",
    descriptionLabel: "Описание",
    descriptionPlaceholder:
      "Опишите интерьер: стиль, настроение, какие товары использованы и почему",
    deleteTitle: "Удалить интерьер?",
    deleteMessage: "Интерьер и его связи с товарами будут удалены безвозвратно.",
    savedToast: "Интерьер сохранён",
    loadErrorFallback: "Ошибка загрузки интерьера",
    backFromError: "Вернуться к интерьерам",
    publishNeedsProduct: true,
  },
};
