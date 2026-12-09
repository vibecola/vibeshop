/**
 * Состояние одного прогона.
 *
 * Раньше оно жило модульными переменными прямо в `api-server.mjs`, и на трёх
 * спеках это работало. На двух десятках — нет: каждая новая проверка добавляла
 * бы туда свой флаг, и сброс между тестами пришлось бы помнить руками, по
 * одному полю. Здесь сброс — это новый объект, и забыть в нём нечего.
 *
 * Поля названы по вопросу, на который отвечают, а не по номеру теста:
 * `userStatus` это «чем отвечает /api/users/me», а не «сценарий про гостя».
 * Сценарий с именем задаёт набор полей (`applyScenario`), но тест вправе
 * дослать любое поле напрямую — иначе каждый новый случай требовал бы нового
 * имени сценария, и их стало бы больше, чем тестов.
 */

import {
  company,
  companyWithoutName,
  masterSpecialist,
  specialist,
  specialistWithoutName,
} from "./data/identity.mjs";

export function createState() {
  return {
    /** Имя сценария. Читают его только маршруты импорта каталога. */
    name: "idle",

    /** Кем представляться на `/api/users/me`: company | specialist | admin. */
    role: "company",
    procurement: false,

    /**
     * Чем отвечает `/api/users/me`.
     *
     * 200 — обычный ответ. 401 — гость. 404 — сессия ссылается на удалённого
     * пользователя. 503 — api-server молчит, и это НЕ повод разлогинивать:
     * гейт обязан отдать каркас.
     */
    userStatus: 200,

    /** Стоит ли `deleted_at` у пользователя: тогда путь один, на /account-disabled. */
    deleted: false,

    /** Карточка компании: "full" | "hidden" | "no-name" | "missing" | "unavailable". */
    companyProfile: "full",

    /** Карточка специалиста: "full" | "master" | "no-name" | "missing" | "unavailable". */
    specialistProfile: "full",

    /**
     * Чем отвечает `/api/auth/refresh`: "ok" | "expired" | "unavailable" |
     * "expired-once".
     *
     * "expired" — 401. Настоящий сервер снимает вместе с ним обе куки, и это
     * его правило, а не наше: проверять его отсюда нечем, потому что кука
     * HttpOnly и снимается заголовком, который выставляет api-server. Здесь
     * сторожится наша половина договора — что 401 поднимает плашку, а не
     * уводит человека со страницы.
     *
     * "expired-once" — 401 на первый запрос и 200 на все следующие. Так
     * выглядит проигранная гонка: куку обновила ротация с гейта, мимо нашего
     * лока, и на руках у вкладки она устарела ровно на один шаг. Приговором
     * это быть не должно.
     */
    refresh: "ok",

    /**
     * Чем отвечает аналитика: "full" | "unknown" | "down".
     *
     * "unknown" — все обнуляемые поля приходят `null` при непустых событиях:
     * показов слишком мало, чтобы доля что-то значила. "down" — 503 от самого
     * сервиса аналитики; он не критичный путь и падает именно так.
     */
    analytics: "full",

    /**
     * Журнал действий: "full" | "empty" | "down".
     *
     * "empty" — событий нет вовсе: экран обязан объяснить пустоту, а не
     * показать скелет навсегда.
     */
    activity: "full",

    /**
     * Заказы площадки: "full" | "empty" | "unknown" | "down".
     *
     * "unknown" — средний чек и доля отмен приезжают `null`: завершённых
     * заказов ещё нет. "down" — 503 от сводки; лента при этом обязана
     * остаться на месте, сводка не критичный путь.
     */
    adminOrders: "full",


    /** Отвечает ли партнёрский счётчик: "up" | "down". Редирект обязан уходить и без него. */
    referral: "up",

    /**
     * Подсказки об обновлениях, которые аккаунт уже видел: id через запятую.
     * Пусто — не видел ни одной, и первая же актуальная покажется сама.
     */
    toursSeen: "",

    /** Когда создан аккаунт, ISO: подсказка «переехало» адресована старым. */
    accountCreatedAt: "2025-01-10T00:00:00Z",

    /** Что сайт записал за прогон: `{tour_id, outcome, step}`. Отдаётся через `/__tours`. */
    toursMarked: [],

    /** Сколько раз спросили активные задачи: по этому счётчику идут фазы импорта. */
    activePolls: 0,

    /** Ответы очереди категорий: путь поставщика → наша полка. */
    savedMappings: new Map(),

    /**
     * Сколько раз спросили каждый адрес: `"POST /api/auth/refresh" → 3`.
     *
     * Нужен ровно там, где проверяется НЕ содержимое экрана, а число походов:
     * пять вкладок обязаны обновить куку один раз, и увидеть это можно только
     * счётчиком. Отдаётся тесту через `GET /__calls`.
     */
    calls: new Map(),
  };
}

/**
 * Именованные наборы полей.
 *
 * Имя сценария — это сокращение для теста, а не второй способ хранить
 * состояние: всё, что оно делает, — присваивает те же поля.
 */
const SCENARIOS = {
  idle: {},

  /** Куки нет или она мертва: гейт обязан увести на web-session. */
  guest: { userStatus: 401 },

  /** Кука жива, пользователя за ней больше нет. Путь тот же, что у гостя. */
  "user-gone": { userStatus: 404 },

  /** Аккаунт удалён: своя страница, а не вход. */
  deleted: { deleted: true },

  /** api-server молчит: каркас обязан отдаться, редиректа быть не должно. */
  "api-down": { userStatus: 503 },

  /** Онбординг компании не пройден. */
  "company-setup": { companyProfile: "no-name" },

  /** Онбординг специалиста не начинался. */
  "expert-setup": { role: "specialist", specialistProfile: "missing" },

  /** Специалист с заполненной карточкой. */
  specialist: { role: "specialist" },
  "procurement-empty": { role: "specialist", procurement: true },

  /** Мастер: часть разделов кабинета ему закрыта. */
  master: { role: "specialist", specialistProfile: "master" },

  admin: { role: "admin" },

  /** Аналитика ничего не смогла посчитать: везде обязан быть прочерк. */
  "analytics-unknown": { analytics: "unknown" },

  /** Сервис аналитики лежит: каркас на месте, числа заменяет объяснение. */
  "analytics-down": { analytics: "down" },

  /** Обновление токена отвечает 401: сессии больше нет. */
  "session-expired": { refresh: "expired" },

  /** Обновление токена не доехало: сервер лежит, разлогинивать нельзя. */
  "session-unavailable": { refresh: "unavailable" },

  /** Первый отказ — проигранная гонка: со второго раза кука обновляется. */
  "session-race": { refresh: "expired-once" },

  /** Журнал действий пуст: проверка про объяснение пустоты. */
  "activity-empty": { role: "admin", activity: "empty" },
};

export function applyScenario(state, name, role) {
  const preset = SCENARIOS[name];
  Object.assign(state, { name }, preset ?? {});
  // Роль из запроса сильнее пресета: старые спеки задают её отдельным
  // параметром, и ломать их ради нового способа незачем.
  if (role) state.role = role;
  return state;
}

export function knownScenario(name) {
  return Object.hasOwn(SCENARIOS, name);
}

/** Карточка компании по состоянию, либо `null`, если её вовсе нет. */
export function companyFor(state) {
  if (state.companyProfile === "no-name") return companyWithoutName;
  if (state.companyProfile === "missing") return null;
  // Скрытый профиль: строка «Опубликовать профиль» над товарами.
  if (state.companyProfile === "hidden") return { ...company, is_published: false, is_nationwide: true };
  return company;
}

/** Карточка специалиста по состоянию, либо `null`. */
export function specialistFor(state) {
  if (state.specialistProfile === "master") return masterSpecialist;
  if (state.specialistProfile === "no-name") return specialistWithoutName;
  if (state.specialistProfile === "missing") return null;
  return specialist;
}
