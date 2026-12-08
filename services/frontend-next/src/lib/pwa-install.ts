/**
 * Установка кабинета на устройство: какой перед нами браузер и какие шаги ему
 * показать.
 *
 * Файл без импортов и без обращений к `window` при загрузке: его функции
 * гоняет `npm run test:install` под голым Node. Браузерные объекты читает
 * только `readInstallEnvironment`.
 *
 * Инструкция собрана из данных, а не из картинок. Скриншоты устарели бы с
 * каждой версией iOS и каждого браузера, и держать их пришлось бы по набору на
 * браузер. Здесь шаг — это фраза и «реплика» того, на что нажать: значок,
 * плитка с подписью, строка меню или кнопка. Новый браузер — новая запись в
 * `GUIDES`, а не новый макет.
 */

export type InstallOs = "ios" | "android" | "desktop";

export type GuideId =
  | "ios-safari"
  | "ios-safari-legacy"
  | "ios-chrome"
  | "ios-firefox"
  | "ios-opera"
  | "ios-yandex"
  | "ios-other"
  | "android-chromium"
  | "android-firefox"
  | "desktop-chromium"
  | "desktop-safari"
  | "in-app"
  | "unsupported";

/** Значок реплики. `share` рисуется своим контуром, остальные — из карты `Icon`. */
export type InstallGlyph =
  | "share"
  | "dots-horizontal"
  | "dots-vertical"
  | "chevron-down"
  | "add-box"
  | "install"
  | "open";

/**
 * То, на что человек нажимает, нарисованное так, как оно выглядит у него на
 * экране: он ищет глазами форму и подпись, а не читает описание.
 */
export type StepKey =
  /** Кнопка без подписи: значок в круге или скруглённом квадрате. */
  | { kind: "icon"; glyph: InstallGlyph; shape: "circle" | "square" }
  /** Значок с подписью: сбоку (плитка меню) или под ним (круглые кнопки iOS). */
  | { kind: "tile"; glyph: InstallGlyph; shape: "circle" | "square"; label: string; below?: boolean }
  /** Строка меню: подпись и значок у края. */
  | { kind: "row"; label: string; glyph?: InstallGlyph }
  /** Текстовая кнопка подтверждения. */
  | { kind: "button"; label: string };

export type InstallStep = { text: string; key: StepKey };

/**
 * Где у браузера кнопка первого шага. Метка «Начните здесь» встаёт у этого
 * края экрана и показывает на настоящую кнопку: сама страница дорисовать
 * ничего на панели браузера не может.
 */
export type InstallAnchor = "bottom-left" | "bottom-center" | "bottom-right" | "top-right" | null;

export type InstallGuide = {
  id: GuideId;
  /** Строка в списке «Другой браузер». */
  name: string;
  /** Продолжение фразы «Инструкция для …»: родительный падеж. */
  forName: string;
  /**
   * `steps` — шаги руками; `open-in-browser` — отсюда установить нельзя, нужно
   * выйти во внешний браузер; `unsupported` — браузер не умеет вовсе;
   * `prompt-only` — браузер ставит своим окном, и шагов через меню мы для него
   * не держим.
   */
  mode: "steps" | "open-in-browser" | "unsupported" | "prompt-only";
  steps: InstallStep[];
  anchor: InstallAnchor;
  /**
   * От края экрана до середины кнопки первого шага, в CSS-пикселях: туда
   * встаёт остриё метки. Панели браузеров прижаты к краям, поэтому отступ от
   * края держится на телефонах разной ширины. Снято со скриншотов iPhone
   * (393px, iOS 26); у `bottom-center` не нужен.
   */
  anchorInset?: number;
  /** Строка под шагами: запасной путь или уточнение. */
  note?: string;
};

/**
 * Хвост у всех браузеров на iPhone один: после «Поделиться» открывается
 * системное меню iOS, и оно не зависит от того, кто его позвал. Различаются
 * только первые один-два шага.
 */
const IOS_TAIL: InstallStep[] = [
  {
    text: "В ряду круглых кнопок нажмите последнюю",
    key: { kind: "tile", glyph: "chevron-down", shape: "circle", label: "Показать\nбольше", below: true },
  },
  {
    text: "Найдите в списке пункт",
    key: { kind: "row", label: "Добавить на экран «Домой»", glyph: "add-box" },
  },
  { text: "Подтвердите вверху справа", key: { kind: "button", label: "Добавить" } },
];

export const GUIDES: Record<GuideId, InstallGuide> = {
  "ios-safari": {
    id: "ios-safari",
    name: "Safari на iPhone",
    forName: "Safari на iPhone",
    mode: "steps",
    anchor: "bottom-right",
    anchorInset: 58,
    steps: [
      {
        text: "Нажмите три точки справа от адресной строки",
        key: { kind: "icon", glyph: "dots-horizontal", shape: "circle" },
      },
      {
        text: "В появившемся меню выберите",
        key: { kind: "row", label: "Поделиться", glyph: "share" },
      },
      ...IOS_TAIL,
    ],
  },
  // До iOS 26 «Поделиться» стояло прямо в нижней панели, а пункт про экран
  // «Домой» был виден в списке без «Показать больше».
  "ios-safari-legacy": {
    id: "ios-safari-legacy",
    name: "Safari на iPhone, iOS 18 и старше",
    forName: "Safari на iPhone, iOS 18 и старше",
    mode: "steps",
    anchor: "bottom-center",
    steps: [
      {
        text: "Нажмите «Поделиться» в нижней панели Safari",
        key: { kind: "icon", glyph: "share", shape: "square" },
      },
      {
        text: "Пролистайте список вниз и выберите пункт",
        key: { kind: "row", label: "На экран «Домой»", glyph: "add-box" },
      },
      { text: "Подтвердите вверху справа", key: { kind: "button", label: "Добавить" } },
    ],
  },
  "ios-chrome": {
    id: "ios-chrome",
    name: "Chrome на iPhone",
    forName: "Chrome на iPhone",
    mode: "steps",
    anchor: "top-right",
    // Крайняя справа кнопка в Chrome — три точки, «Поделиться» левее неё.
    anchorInset: 80,
    steps: [
      {
        text: "Нажмите «Поделиться» в адресной строке, справа",
        key: { kind: "icon", glyph: "share", shape: "circle" },
      },
      ...IOS_TAIL,
    ],
  },
  "ios-firefox": {
    id: "ios-firefox",
    name: "Firefox на iPhone",
    forName: "Firefox на iPhone",
    mode: "steps",
    anchor: "bottom-left",
    anchorInset: 38,
    steps: [
      {
        text: "Нажмите «Поделиться» слева в адресной строке",
        key: { kind: "icon", glyph: "share", shape: "square" },
      },
      ...IOS_TAIL,
    ],
  },
  "ios-opera": {
    id: "ios-opera",
    name: "Opera на iPhone",
    forName: "Opera на iPhone",
    mode: "steps",
    anchor: "bottom-right",
    anchorInset: 54,
    steps: [
      {
        text: "Нажмите три точки справа в нижней панели",
        key: { kind: "icon", glyph: "dots-vertical", shape: "circle" },
      },
      {
        text: "В верхнем ряду меню нажмите плитку",
        key: { kind: "tile", glyph: "share", shape: "square", label: "Поделиться" },
      },
      ...IOS_TAIL,
    ],
  },
  "ios-yandex": {
    id: "ios-yandex",
    name: "Яндекс Браузер на iPhone",
    forName: "Яндекс Браузера на iPhone",
    mode: "steps",
    anchor: "bottom-right",
    anchorInset: 54,
    steps: [
      {
        text: "Нажмите три точки справа в адресной строке",
        key: { kind: "icon", glyph: "dots-vertical", shape: "circle" },
      },
      {
        text: "Нажмите значок «Поделиться» в правом верхнем углу меню",
        key: { kind: "icon", glyph: "share", shape: "square" },
      },
      ...IOS_TAIL,
    ],
  },
  // Браузер на iPhone, расположения кнопок которого мы не знаем (Edge, DuckDuckGo
  // и остальные), и iPad: слов «справа внизу» здесь нет, метки тоже.
  "ios-other": {
    id: "ios-other",
    name: "Другой браузер на iPhone или iPad",
    forName: "другого браузера на iPhone или iPad",
    mode: "steps",
    anchor: null,
    steps: [
      {
        text: "Найдите «Поделиться»: рядом с адресной строкой или в меню с тремя точками",
        key: { kind: "icon", glyph: "share", shape: "square" },
      },
      ...IOS_TAIL,
    ],
  },
  // Chrome, Samsung Internet, Яндекс Браузер, Opera, Edge: все они ставят сайт
  // своим окном, и человеку хватает одной кнопки. Шагов через меню здесь нет
  // намеренно. Раньше были, и показывались ровно тогда, когда окна нет, то
  // есть чаще всего тому, у кого кабинет уже установлен: человек нажимал
  // «Установить» и получал инструкцию, а для Samsung она ещё и не совпадала с
  // его меню. Названия пунктов у этих браузеров свои и меняются от версии к
  // версии, сверять их на устройствах некому.
  "android-chromium": {
    id: "android-chromium",
    name: "Chrome, Samsung, Яндекс Браузер",
    forName: "Chrome, Samsung и Яндекс Браузера",
    mode: "prompt-only",
    anchor: null,
    steps: [],
  },
  "android-firefox": {
    id: "android-firefox",
    name: "Firefox на Android",
    forName: "Firefox на Android",
    mode: "steps",
    anchor: null,
    steps: [
      {
        text: "Нажмите три точки рядом с адресной строкой",
        key: { kind: "icon", glyph: "dots-vertical", shape: "square" },
      },
      {
        text: "В открывшемся меню нажмите три точки с подписью",
        key: { kind: "tile", glyph: "dots-horizontal", shape: "circle", label: "Больше" },
      },
      {
        text: "В списке выберите пункт",
        key: { kind: "row", label: "Добавить приложение на главный экран", glyph: "install" },
      },
      { text: "Подтвердите в окне", key: { kind: "button", label: "Добавить" } },
    ],
  },
  "desktop-chromium": {
    id: "desktop-chromium",
    name: "Chrome, Edge, Яндекс Браузер",
    forName: "Chrome, Edge и Яндекс Браузера",
    mode: "steps",
    anchor: null,
    steps: [
      {
        text: "Нажмите значок установки в адресной строке, справа",
        key: { kind: "icon", glyph: "install", shape: "square" },
      },
      { text: "Подтвердите в окне", key: { kind: "button", label: "Установить" } },
    ],
    note: "Значка нет? Откройте меню с тремя точками и найдите пункт про установку приложения.",
  },
  "desktop-safari": {
    id: "desktop-safari",
    name: "Safari на Mac",
    forName: "Safari на Mac",
    mode: "steps",
    anchor: null,
    steps: [
      {
        text: "Нажмите «Поделиться» на панели Safari",
        key: { kind: "icon", glyph: "share", shape: "square" },
      },
      { text: "В меню выберите пункт", key: { kind: "row", label: "Добавить в Dock", glyph: "install" } },
      { text: "Подтвердите в окне", key: { kind: "button", label: "Добавить" } },
    ],
    note: "Нет кнопки «Поделиться» на панели? То же самое есть в меню «Файл», пункт «Добавить в Dock».",
  },
  // Ссылку открыли внутри мессенджера или чужого приложения. Такое окно не
  // умеет ставить сайт на экран, и никакие шаги внутри него не помогут.
  "in-app": {
    id: "in-app",
    name: "Открыто внутри мессенджера",
    forName: "встроенного браузера",
    mode: "open-in-browser",
    anchor: "top-right",
    steps: [
      {
        text: "Нажмите три точки вверху справа",
        key: { kind: "icon", glyph: "dots-vertical", shape: "square" },
      },
      { text: "Выберите пункт", key: { kind: "row", label: "Открыть в браузере", glyph: "open" } },
    ],
  },
  unsupported: {
    id: "unsupported",
    name: "Firefox и другие",
    forName: "этого браузера",
    mode: "unsupported",
    anchor: null,
    steps: [],
  },
};

export type InstallEnvironment = {
  userAgent: string;
  maxTouchPoints: number;
  /** Сайт открыт с экрана «Домой» — класс `pwa-standalone` от `StandaloneFlag`. */
  standalone: boolean;
  /** Браузер отдал системное окно установки (`beforeinstallprompt`). */
  canPrompt: boolean;
  /**
   * Сайт открыт во вкладке, но на этом устройстве уже установлен: так ответил
   * `navigator.getInstalledRelatedApps()`. Умеет это не каждый браузер, и
   * `false` значит «не знаем», а не «не установлен».
   */
  installedOnDevice: boolean;
};

export type InstallTarget = {
  os: InstallOs;
  guide: GuideId;
  /**
   * Что показать: `installed` — уже стоит; `prompt` — одна кнопка, браузер
   * спросит сам; `guide` — шаги из `GUIDES[guide]`.
   */
  kind: "installed" | "prompt" | "guide";
};

/**
 * То же правило, что `isIosDevice` в `push-notifications.ts`: iPad в Safari
 * представляется Mac, и отличает его только сенсорный экран. Импортировать
 * оттуда нельзя (файлы гоняет голый Node, без резолвера псевдонимов), поэтому
 * совпадение двух копий сторожит `tests/pwa-install.test.mjs`.
 */
export function isIos(userAgent: string, maxTouchPoints: number): boolean {
  return /iPhone|iPad|iPod/.test(userAgent) || (/Macintosh/.test(userAgent) && maxTouchPoints > 1);
}

/** Мессенджеры и приложения, которые открывают ссылки в своём окне. */
const IN_APP = /Telegram|Instagram|FBAN|FBAV|FB_IAB|VKAndroidApp|VKClient|vkclient|OKApp|Line\/|WhatsApp|Viber|YaApp_|YaSearchBrowser|GSA\//;

function majorVersion(userAgent: string, pattern: RegExp): number | null {
  const match = pattern.exec(userAgent);
  return match ? Number.parseInt(match[1], 10) : null;
}

function iosGuide(userAgent: string): GuideId {
  // Встроенное окно на iOS узнаётся по отсутствию «Safari/»: настоящий Safari и
  // браузеры из App Store его пишут, голый WKWebView внутри приложения — нет.
  if (IN_APP.test(userAgent) || !/Safari\//.test(userAgent)) return "in-app";
  if (/CriOS\//.test(userAgent)) return "ios-chrome";
  if (/FxiOS\//.test(userAgent)) return "ios-firefox";
  if (/OPiOS\/|OPT\//.test(userAgent)) return "ios-opera";
  if (/YaBrowser\//.test(userAgent)) return "ios-yandex";
  if (/EdgiOS\/|DuckDuckGo\/|Brave\//.test(userAgent)) return "ios-other";
  // iPad: панель Safari там сверху и устроена иначе, чем на телефоне.
  if (!/iPhone|iPod/.test(userAgent)) return "ios-other";
  // Версию iOS в User-Agent Safari заморозил на 18, а «Version/» продолжает
  // расти вместе с системой, поэтому новый Safari узнаётся по ней.
  const version = majorVersion(userAgent, /Version\/(\d+)/);
  if (version === null) return "ios-other";
  return version >= 26 ? "ios-safari" : "ios-safari-legacy";
}

function androidGuide(userAgent: string): GuideId {
  if (IN_APP.test(userAgent) || /; wv\)/.test(userAgent)) return "in-app";
  // Firefox системного окна не даёт вовсе, поэтому шаги через меню остались
  // только у него.
  if (/Firefox\//.test(userAgent)) return "android-firefox";
  return "android-chromium";
}

function desktopGuide(userAgent: string): GuideId {
  // Chrome, Edge, Яндекс Браузер и Opera на компьютере — один движок и один
  // значок установки в адресной строке.
  if (/Chrome\/|Chromium\//.test(userAgent)) return "desktop-chromium";
  if (/Macintosh/.test(userAgent) && /Safari\//.test(userAgent)) {
    // «Добавить в Dock» появилось в Safari 17 (macOS Sonoma).
    const version = majorVersion(userAgent, /Version\/(\d+)/);
    return version !== null && version >= 17 ? "desktop-safari" : "unsupported";
  }
  return "unsupported";
}

export function detectInstallTarget(env: InstallEnvironment): InstallTarget {
  const ios = isIos(env.userAgent, env.maxTouchPoints);
  const os: InstallOs = ios ? "ios" : /Android/.test(env.userAgent) ? "android" : "desktop";
  const guide =
    os === "ios"
      ? iosGuide(env.userAgent)
      : os === "android"
        ? androidGuide(env.userAgent)
        : desktopGuide(env.userAgent);

  if (env.standalone || env.installedOnDevice) return { os, guide, kind: "installed" };
  // Окно установки от браузера важнее любых шагов: какой бы это ни был
  // браузер, раз он отдал событие, хватит одной кнопки.
  if (env.canPrompt) return { os, guide, kind: "prompt" };
  return { os, guide, kind: "guide" };
}

/**
 * Что предложить по «Другой браузер»: определение по User-Agent ошибается
 * (браузеры представляются друг другом), и у человека должен быть способ
 * поправить его руками. Список — только своей системы: предлагать владельцу
 * iPhone шаги для Android незачем.
 */
export function guideChoices(os: InstallOs): GuideId[] {
  switch (os) {
    case "ios":
      return [
        "ios-safari",
        "ios-safari-legacy",
        "ios-chrome",
        "ios-yandex",
        "ios-firefox",
        "ios-opera",
        "ios-other",
        "in-app",
      ];
    case "android":
      return ["android-chromium", "android-firefox", "in-app"];
    case "desktop":
      return ["desktop-chromium", "desktop-safari", "unsupported"];
  }
}

/** Куда ставится значок: от этого зависят слова про «экран „Домой“» и «рабочий стол». */
export function installSubtitle(os: InstallOs): string {
  switch (os) {
    case "ios":
      return "Кабинет откроется с экрана «Домой», как обычное приложение";
    case "android":
      return "Кабинет откроется с главного экрана, как обычное приложение";
    case "desktop":
      return "Кабинет в отдельном окне, с ярлыком на рабочем столе";
  }
}

/** Событие `beforeinstallprompt`: в типах DOM его нет. */
export type InstallPromptEvent = Event & {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
};

/** Где ранний скрипт из `InstallPromptCapture` оставляет событие. */
export const PROMPT_SLOT = "__bsInstallPrompt";
/** Чем он сообщает, что событие пришло или установка состоялась. */
export const PROMPT_EVENT = "bs:install-prompt";

/**
 * Стоит ли кабинет на этом устройстве, если спросить браузер. Отвечает только
 * тот, кто умеет (Chrome на Android), и только про манифест, который назвал
 * себя в `related_applications`. Любая неудача — «не знаем».
 */
export async function readInstalledOnDevice(): Promise<boolean> {
  const related = (navigator as Navigator & { getInstalledRelatedApps?: () => Promise<unknown[]> })
    .getInstalledRelatedApps;
  if (typeof related !== "function") return false;
  try {
    return (await related.call(navigator)).length > 0;
  } catch {
    return false;
  }
}

export function readInstallEnvironment(installedOnDevice = false): InstallEnvironment {
  const slot = (window as unknown as Record<string, unknown>)[PROMPT_SLOT];
  return {
    installedOnDevice,
    userAgent: navigator.userAgent,
    maxTouchPoints: navigator.maxTouchPoints ?? 0,
    // Тот же ответ, что читают заставка, нижняя панель и уведомления: второй
    // проверки «установлено ли» заводить нельзя, они разойдутся.
    standalone: document.documentElement.classList.contains("pwa-standalone"),
    canPrompt: Boolean(slot),
  };
}
