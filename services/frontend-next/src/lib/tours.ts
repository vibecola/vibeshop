/**
 * Подсказки об обновлениях («обучалка»): реестр и правила отбора.
 *
 * Подсказка — это несколько шагов поверх живого экрана: затемнение, вырез
 * вокруг нужного элемента и карточка с двумя фразами рядом. Показывается один
 * раз на аккаунт после выката, а не при каждом входе: сайт обновляется каждый
 * день, и объяснять всё подряд значило бы приучить закрывать объяснения не
 * глядя. Сюда попадает только то, что переехало или появилось там, где
 * человек привык нажимать не глядя.
 *
 * Файл без рантайм-импортов намеренно: его читает `tests/tours.test.mjs`
 * прямо из Node, и он же сторожит, что каждая метка `data-tour`, на которую
 * ссылается шаг, существует в разметке. Переименованная метка ломает тест, а
 * не показывает подсказку в пустоту.
 *
 * Кому показывать, решает `audience`; где, `routes`; на какой раскладке, шаг
 * (`layout` и `requires`). Одна подсказка описывает и стол, и телефон: дерево
 * на них разное (шапка сайдбара против ящика «Ещё»), и шаги у них свои.
 *
 * Что аккаунт уже видел, помнит api-server (`/api/users/me/tours`,
 * `lib/tour-progress.ts`): та же компания открывает кабинет с рабочего
 * компьютера и с телефона, и второй раз объяснять ей переезд кнопки незачем.
 *
 * Как устроен показ, что можно и чего нельзя в шагах, как добавить новую
 * подсказку: `notes/tours.md`.
 */

/**
 * Кому адресована подсказка. Мастер и эксперт разведены сознательно: разделы у
 * них разные, и подсказка про статьи мастеру показала бы пункт, которого у
 * него нет.
 */
export type TourAudience = "company" | "expert" | "master" | "admin";

export const TOUR_AUDIENCES: readonly TourAudience[] = ["company", "expert", "master", "admin"];

/**
 * Раздел, доступный не всем в своей роли. Подсказка о нём адресована только тем, кому
 * он открыт: комплектация на проде идёт пилотом, и рассказывать о ней остальным
 * компаниям значило бы показать пункт меню, которого у них нет. Флаг кабинет берёт из
 * своего же меню (`CabinetChrome`), то есть из того же `user.procurement`, что прячет пункт.
 */
export type TourFeature = "procurement";
export type TourFeatures = Partial<Record<TourFeature, boolean>>;

/** Подсказка без `feature` адресована всем в роли; с ним — только тем, у кого он открыт. */
export function featureAllows(feature: TourFeature | undefined, features: TourFeatures | undefined): boolean {
  return !feature || Boolean(features?.[feature]);
}

/** Раскладка: телефон уже 768px, там нижняя панель или бургер вместо сайдбара. */
export type TourLayout = "desktop" | "phone";

/**
 * Действие перед шагом или после него: открыть панель, из которой цель, и
 * закрыть её потом.
 *
 * Только два вида, и это ограничение по замыслу. Подсказка ходит по
 * интерфейсу теми же нажатиями, что и человек, а не дёргает состояние
 * компонентов напрямую: иначе у панели появился бы второй способ открыться,
 * и он разошёлся бы с первым.
 */
export type TourAction =
  /**
   * Нажать элемент с меткой `data-tour`. `unless`: не нажимать, если та
   * метка уже видна. Так действие идемпотентно, и шаг можно открыть повторно,
   * вернувшись к нему кнопкой «Назад».
   */
  | { click: string; unless?: string }
  /** Нажать Escape: закрывает выпадающую панель, шторку и ящик «Ещё». */
  | { escape: true };

export type TourStep = {
  /** Метка `data-tour` элемента, вокруг которого вырез. */
  target: string;
  /** Заголовок карточки: одна короткая фраза. */
  title: string;
  /** Две-три фразы под ним. Без тире: правила текста в CLAUDE.md. */
  body: string;
  /** Только на этой раскладке. Не задано: на любой. */
  layout?: TourLayout;
  /**
   * Шаг есть, только если эта метка есть в документе в момент запуска.
   * Различает телефон с нижней панелью (`nav-more`) и телефон с бургером
   * (`menu-open`): это одна ширина экрана и разные деревья.
   */
  requires?: string;
  /** Что сделать до показа шага. Выполняется на каждом заходе на шаг. */
  before?: TourAction[];
  /**
   * Что сделать, уходя с шага на шаг другой группы или заканчивая подсказку.
   * Между шагами одной группы не выполняется: панель, в которой лежат обе
   * цели, остаётся открытой.
   */
  after?: TourAction[];
  /** Шаги, которые делят одну открытую поверхность. */
  group?: string;
  /**
   * Цель можно нажать сквозь затемнение, и нажатие само переводит на
   * следующий шаг. Для шагов вида «нажмите сюда»: сделать самому запоминается
   * лучше, чем прочитать. Кнопка «Далее» при этом остаётся.
   */
  interactive?: boolean;
  /** Куда ставить карточку относительно цели. Не задано: по свободному месту. */
  placement?: "top" | "bottom" | "left" | "right";
  /**
   * «Далее» с этого шага открывает другую страницу, и подсказка продолжается там со
   * следующего шага (`tourContinueHref`). Назад и Escape страницу не меняют. Так подсказка
   * ведёт из меню на страницу с примером, не обрываясь на «1 из 1».
   */
  goTo?: string;
  /**
   * Как подводить цель в кадр. По умолчанию `nearest`: пункт сайдбара не двигает страницу.
   * `start` для крупных блоков страницы: иначе блок прижимается к низу и уходит за край.
   */
  scroll?: "nearest" | "start";
};

/** Параметр адреса: с какого шага продолжить подсказку (по метке цели, а не номеру). */
export const TOUR_AT_PARAM = "tourAt";

/**
 * Адрес продолжения подсказки на другой странице. Шаг задан меткой цели, а не номером:
 * на столе и на телефоне шагов разное число, а метка одна.
 */
export function tourContinueHref(path: string, tourId: string, target: string): string {
  return `${path}?tour=${encodeURIComponent(tourId)}&${TOUR_AT_PARAM}=${encodeURIComponent(target)}`;
}

export type Tour = {
  /**
   * Идентификатор: строчные латинские буквы, цифры, дефисы, от 2 до 64
   * знаков. Уезжает в базу как есть (`mydb.user_tours.tour_id`), поэтому
   * шаблон повторяет CHECK миграции 203. Год и месяц в конце: та же тема
   * может вернуться через год другой подсказкой.
   */
  id: string;
  /** Дата выхода, ISO `YYYY-MM-DD`. Отсчёт срока показа идёт от неё. */
  publishedAt: string;
  /**
   * Сколько дней после выхода подсказку показывают сами. Тому, кто зашёл
   * через два месяца, «кнопка переехала» уже ничего не объясняет: он не
   * помнит, откуда. По умолчанию `DEFAULT_SHOW_FOR_DAYS`.
   */
  showForDays?: number;
  audience: TourAudience[];
  /**
   * Пути (префиксы), на которых подсказка может начаться сама. Не задано:
   * любой экран кабинета. Первый путь ещё и адрес для повторного показа со
   * страницы «Что нового».
   */
  routes?: string[];
  /**
   * Только аккаунтам, созданным до выхода. Новому аккаунту нечего объяснять
   * про переезд: он видит новое расположение как норму.
   */
  existingAccountsOnly?: boolean;
  /** Только тем, кому открыт раздел (`TourFeature`). */
  feature?: TourFeature;
  /** Название для страницы «Что нового» и для событий Umami. */
  title: string;
  steps: TourStep[];
};

export const DEFAULT_SHOW_FOR_DAYS = 45;

/** Тот же шаблон, что `TOUR_ID_PATTERN` в api-server и CHECK миграции 203. */
export const TOUR_ID_PATTERN = /^[a-z0-9][a-z0-9-]{1,63}$/;

/** Одинаковый текст на трёх раскладках: один источник, а не три копии. */
const MULTI_ACCOUNT = {
  title: "Несколько аккаунтов без выхода",
  body: "Добавьте второй аккаунт и переключайтесь одним нажатием. Устройство помнит до шести входов.",
};

/**
 * Реестр. Порядок внутри не важен: показывается самая давняя из ещё не
 * виденных, по `publishedAt`.
 *
 * Добавляя подсказку, добавьте и запись в `lib/changelog.ts`: оттуда её можно
 * посмотреть повторно.
 */
export const TOURS: Tour[] = [
  {
    id: "account-switcher-2026-09",
    publishedAt: "2026-09-25",
    audience: ["company", "expert", "master", "admin"],
    existingAccountsOnly: true,
    title: "Переключение аккаунтов и новое место кнопки «Выйти»",
    steps: [
      // --- Стол: шапка сайдбара и панель под ней ---------------------------
      {
        layout: "desktop",
        target: "account-button",
        title: "Аккаунт теперь в шапке меню",
        body: "Здесь написано, кто вы. Нажмите на название или логотип: откроется панель аккаунта.",
        interactive: true,
        placement: "right",
      },
      {
        layout: "desktop",
        group: "panel",
        before: [{ click: "account-button", unless: "account-panel" }],
        after: [{ escape: true }],
        target: "logout",
        title: "Кнопка «Выйти» переехала сюда",
        body: "Раньше она стояла внизу меню. Теперь выход рядом с аккаунтом, из которого выходите.",
        placement: "right",
      },
      {
        layout: "desktop",
        group: "panel",
        before: [{ click: "account-button", unless: "account-panel" }],
        after: [{ escape: true }],
        target: "add-account",
        placement: "right",
        ...MULTI_ACCOUNT,
      },

      // --- Телефон с нижней панелью: ящик «Ещё» и шторка аккаунта ----------
      {
        layout: "phone",
        requires: "nav-more",
        // Возврат с открытого ящика: закрыть его, «Ещё» снова бургер.
        before: [{ escape: true }],
        target: "nav-more",
        title: "Аккаунт живёт в «Ещё»",
        body: "Откройте «Ещё»: там остальные разделы и карточка вашего аккаунта.",
        interactive: true,
      },
      // Ящик и шторка одной группой: нажатие на карточку само закрывает ящик
      // и открывает шторку, а «Ещё» закрывает шторку и возвращает ящик. Escape
      // закрывает то, что открыто, на любом из трёх шагов.
      {
        layout: "phone",
        requires: "nav-more",
        group: "account",
        before: [{ click: "nav-more", unless: "account-card" }],
        after: [{ escape: true }],
        target: "account-card",
        title: "Карточка аккаунта",
        body: "Нажмите на неё: откроется панель с выходом и другими аккаунтами.",
        interactive: true,
      },
      {
        layout: "phone",
        requires: "nav-more",
        group: "account",
        before: [{ click: "account-card", unless: "logout" }],
        after: [{ escape: true }],
        target: "logout",
        title: "Кнопка «Выйти» теперь здесь",
        body: "Раньше она была плиткой в ящике «Ещё». Теперь выход рядом с аккаунтом, из которого выходите.",
      },
      {
        layout: "phone",
        requires: "nav-more",
        group: "account",
        before: [{ click: "account-card", unless: "logout" }],
        after: [{ escape: true }],
        target: "add-account",
        ...MULTI_ACCOUNT,
      },

      // --- Телефон с бургером (сейчас он ни у кого не показан): выезжающее меню -------------
      {
        layout: "phone",
        requires: "menu-open",
        target: "menu-open",
        title: "Аккаунт в меню",
        body: "Откройте меню: ваш аккаунт стоит в его шапке.",
        interactive: true,
      },
      // Меню и панель одной группой: панель открывается из шапки меню, и
      // закрывать меню между ними незачем. Крестик «Закрыть меню» в закрытом
      // меню невидим, и `click` по нему сам ничего не делает: условие не нужно.
      {
        layout: "phone",
        requires: "menu-open",
        group: "menu",
        // Escape: возврат с шага с открытой панелью закрывает её.
        before: [{ click: "menu-open", unless: "account-button" }, { escape: true }],
        after: [{ escape: true }, { click: "menu-close" }],
        target: "account-button",
        title: "Это вы",
        body: "Нажмите на название или логотип: откроется панель аккаунта.",
        interactive: true,
      },
      {
        layout: "phone",
        requires: "menu-open",
        group: "menu",
        before: [
          { click: "menu-open", unless: "account-button" },
          { click: "account-button", unless: "account-panel" },
        ],
        after: [{ escape: true }, { click: "menu-close" }],
        target: "logout",
        title: "Кнопка «Выйти» переехала сюда",
        body: "Раньше она стояла внизу меню. Теперь выход рядом с аккаунтом, из которого выходите.",
      },
      {
        layout: "phone",
        requires: "menu-open",
        group: "menu",
        before: [
          { click: "menu-open", unless: "account-button" },
          { click: "account-button", unless: "account-panel" },
        ],
        after: [{ escape: true }, { click: "menu-close" }],
        target: "add-account",
        ...MULTI_ACCOUNT,
      },
    ],
  },
];

/** Одинаковый текст подсказки о комплектации на столе и на телефоне. */
const PROCUREMENT_COMPANY = {
  title: "Заявки дизайнеров",
  body: "Дизайнеры ищут здесь товары для своих проектов. Ответьте товаром из каталога или любым другим, с фото и PDF. Число рядом: заявки, которые вы ещё не открыли.",
};
const PROCUREMENT_EXPERT = {
  title: "Новый раздел: Комплектация",
  body: "Опишите, что нужно подобрать, и проверьте заявки после разбора. Компании увидят заявки по своим категориям и предложат товары с ценами.",
};

/** Подсказка о новом пункте меню: на столе он в сайдбаре, на телефоне в ящике «Ещё». */
function navItemSteps(text: { title: string; body: string }): TourStep[] {
  return [
    {
      layout: "desktop",
      target: "nav-procurement",
      placement: "right",
      interactive: true,
      ...text,
    },
    {
      layout: "phone",
      requires: "nav-more",
      before: [{ escape: true }],
      target: "nav-more",
      title: "Новый раздел в «Ещё»",
      body: "Откройте «Ещё»: там появилась «Комплектация».",
      interactive: true,
    },
    {
      layout: "phone",
      requires: "nav-more",
      group: "drawer",
      before: [{ click: "nav-more", unless: "nav-procurement" }],
      after: [{ escape: true }],
      target: "nav-procurement",
      interactive: true,
      ...text,
    },
  ];
}

TOURS.push(
  {
    id: "procurement-company-2026-11",
    publishedAt: "2026-11-07",
    audience: ["company"],
    feature: "procurement",
    title: "Комплектация: заявки дизайнеров",
    steps: navItemSteps(PROCUREMENT_COMPANY),
  },
  {
    id: "procurement-expert-2026-11",
    publishedAt: "2026-11-07",
    audience: ["expert"],
    feature: "procurement",
    title: "Комплектация: товары для проекта от компаний",
    steps: navItemSteps(PROCUREMENT_EXPERT),
  },
);

/** Первый экран кабинета: куда вести на повторный показ, если у подсказки нет `routes`. */
export const HOME_BY_AUDIENCE: Record<TourAudience, string> = {
  company: "/products",
  expert: "/expert/portfolio",
  master: "/expert/portfolio",
  admin: "/admin/dashboard",
};

const DAY_MS = 24 * 60 * 60 * 1000;

/** Срок показа не вышел: от `publishedAt` прошло меньше `showForDays`. */
export function isTourCurrent(tour: Tour, now: Date): boolean {
  const published = Date.parse(tour.publishedAt);
  if (!Number.isFinite(published)) return false;
  const days = tour.showForDays ?? DEFAULT_SHOW_FOR_DAYS;
  return now.getTime() >= published && now.getTime() < published + days * DAY_MS;
}

/** Подсказка адресована этому кабинету и этому экрану. */
export function tourApplies(tour: Tour, audience: TourAudience, path: string): boolean {
  if (!tour.audience.includes(audience)) return false;
  if (!tour.routes || tour.routes.length === 0) return true;
  return tour.routes.some((route) => path === route || path.startsWith(`${route}/`));
}

/**
 * Что ещё можно показать сейчас, в порядке выхода. Самая давняя первой: если
 * человек не заходил две недели, а подсказок вышло две, начать надо с той, о
 * которой вторая может уже говорить как о данности.
 */
export function pendingTours(
  tours: Tour[],
  {
    audience,
    path,
    now,
    settled,
    accountCreatedAt,
    features,
  }: {
    audience: TourAudience;
    path: string;
    now: Date;
    /** Что уже видели или решили не показывать этому аккаунту. */
    settled: ReadonlySet<string>;
    /** Когда создан аккаунт; `null`, пока неизвестно. */
    accountCreatedAt?: Date | null;
    /** Какие разделы открыты аккаунту. */
    features?: TourFeatures;
  },
): Tour[] {
  return tours
    .filter((tour) => !settled.has(tour.id))
    .filter((tour) => isTourCurrent(tour, now))
    .filter((tour) => tourApplies(tour, audience, path))
    .filter((tour) => featureAllows(tour.feature, features))
    .filter((tour) => {
      if (!tour.existingAccountsOnly || !accountCreatedAt) return true;
      return accountCreatedAt.getTime() < Date.parse(tour.publishedAt);
    })
    .sort((a, b) => a.publishedAt.localeCompare(b.publishedAt));
}

/**
 * Шаги для этой раскладки и этого дерева. Пустой список: на этом экране
 * показать нечего (например, подсказка только про стол, а открыли с телефона).
 */
export function stepsFor(
  tour: Tour,
  { layout, present }: { layout: TourLayout; present: (target: string) => boolean },
): TourStep[] {
  return tour.steps.filter((step) => {
    if (step.layout && step.layout !== layout) return false;
    if (step.requires && !present(step.requires)) return false;
    return true;
  });
}

/** Адрес, с которого подсказку показывают повторно. */
export function tourStartPath(tour: Tour, audience: TourAudience): string {
  return tour.routes?.[0] ?? HOME_BY_AUDIENCE[audience];
}

/** Все метки, на которые ссылается подсказка: цели, нажатия и условия. */
export function tourTargets(tour: Tour): string[] {
  const names = new Set<string>();
  for (const step of tour.steps) {
    names.add(step.target);
    if (step.requires) names.add(step.requires);
    for (const action of [...(step.before ?? []), ...(step.after ?? [])]) {
      if ("click" in action) {
        names.add(action.click);
        if (action.unless) names.add(action.unless);
      }
    }
  }
  return [...names];
}
