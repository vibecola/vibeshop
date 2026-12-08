/**
 * Установки приложения по партнёрским ссылкам — типы и запрос отчёта.
 *
 * Источник один: `GET /api/admin/analytics/installs` в api-server
 * (services/api-server/app/routers/app_installs.py), который сам является
 * тонкой обёрткой над внутренним API сервиса аналитики. Данные лежат в таблице
 * `app_installs`, куда их кладёт воркер аналитики из постбэка AppMetrica —
 * см. services/api-server/docs/appmetrica-postback.md.
 *
 * Что здесь НЕЛЬЗЯ придумать, сколько бы ни просил макет:
 *
 *  * графика по дням нет. Дневного агрегата над установками не заводили
 *    сознательно (см. заголовок services/analytics/internal/reports/installs.go),
 *    и разложить период по суткам можно было бы только вручную по `rows` —
 *    то есть по СТРАНИЦЕ строк, а не по всему периоду. Линия, построенная по
 *    первой сотне из тысячи установок, — не «примерно тот же график», а другой;
 *  * конверсии «переход → установка» нет НИ ОДНОЙ цифрой, хотя переходы теперь
 *    считаются (`clicks`, редирект `/r/{ref}` → `app_clicks`). Делить их друг
 *    на друга нельзя сразу по трём причинам, и ни одна не лечится округлением:
 *    переходы не отфильтрованы от ботов (мессенджеры разворачивают ссылки
 *    сами), установка приходит позже клика — за один и тот же период это не
 *    одни и те же люди, — а несматчившаяся iOS-установка в строку своей
 *    компании не попадает вовсе. Числа стоят рядом, отношение между ними
 *    человек делает сам, зная про эти три оговорки.
 *
 * Название и логотип компании в отчёте есть, но приходят они НЕ из аналитики:
 * та о `mydb` не знает вовсе. Их подставляет api-server, join'ом по `company_id`
 * (`_attach_companies` в app/routers/app_installs.py), и приезжают они
 * отдельным объектом `company`. Рядом остаётся `company_name` — slug из самой
 * трекинговой ссылки; это разные вещи, и путать их нельзя (см. `companyLabel`).
 *
 * Клиентский модуль: `next/headers` сюда не импортируется, всё ходит через
 * `apiFetch` браузера.
 */

import { apiFetch } from "./auth-client";

/** Потолок страницы строк на стороне аналитики (MaxInstallRows). */
export const MAX_ROWS_LIMIT = 1000;

/** Размер страницы списка устройств. */
export const ROWS_PAGE_SIZE = 50;

/**
 * Компания из `mydb`, подставленная api-server'ом по `company_id`.
 *
 * `null` в строке отчёта означает ровно «компанию по этому id не нашли» —
 * удалили после установки или id в ссылке был чужой. Это не повод прятать
 * строку: установка была, и `company_name` со slug'ом из ссылки остаётся
 * единственной подписью.
 */
export type CompanyBrief = {
  id: number;
  name: string;
  logo: string | null;
  logo_thumbnail: string | null;
};

/**
 * Установки одной компании за период.
 *
 * `company_id: null` — не «прочие», а отдельная корзина: постбэк доехал с
 * неразрешившимся макросом в ссылке, и компанию у такой установки не знает
 * никто. Приписать её кому-нибудь значило бы придумать источник.
 *
 * `installs` и `devices` — разные числа, и оба обязаны быть на экране: их
 * расхождение первым показывает накрутку партнёром.
 */
export type InstallCompany = {
  company_id: number | null;
  /**
   * Slug из трекинговой ссылки, НЕ название компании. См. `companyLabel`.
   *
   * Пустой у строки, где были переходы, но не было установок: slug приезжает в
   * постбэке, а постбэка не случилось. Подпись такой строке даёт `company` —
   * join api-server по `company_id`.
   */
  company_name: string;
  company?: CompanyBrief | null;
  installs: number;
  devices: number;
  /**
   * Установки с Android — атрибуция через Google Play Install Referrer:
   * параметры ссылки приезжают внутри самой установки, ошибиться там нечем.
   */
  installs_android: number;
  /**
   * Установки с iOS — только те, что AppMetrica сумела сматчить вероятностно
   * (`match_type: "fingerprint"`): install referrer на iOS не существует.
   * Ноль здесь при живых переходах с iPhone означает «не сматчилось», а не
   * «никто не поставил», и экран обязан говорить это словами.
   */
  installs_ios: number;
  /** Всё, что не android и не ios, включая постбэк с пустым `{os_name}`. */
  installs_other_os: number;
  /**
   * Переходы по партнёрской ссылке компании за период (`/r/{ref}` →
   * `app_clicks`). Считаются по моменту перехода, а не установки.
   *
   * Верхняя граница, а не число людей: отсева ботов пока нет — превьюшники
   * мессенджеров ходят по ссылке сами.
   */
  clicks: number;
};

/** Одна установка. Всё, что доехало от AppMetrica, плюс время приёма постбэка. */
export type InstallRow = {
  company_id: number | null;
  company_name: string;
  company?: CompanyBrief | null;
  device_id: string;
  click_id: string;
  os: string;
  device_model: string;
  /**
   * Макрос AppMetrica `{match_type}`: чем атрибуция была сделана —
   * `referrer` | `fingerprint` | `identifier`. Пустой `click_id` при
   * `match_type: "referrer"` — штатное состояние (Android Install Referrer
   * не создаёт объекта клика), не повод искать баг в ссылке.
   */
  match_type: string;
  /**
   * Время клика (`{click_timestamp}`). Пустая строка — «клика не было»: на
   * Android атрибуция идёт через Install Referrer, у которого объекта клика
   * нет вовсе. Разница с `installed_at` — окно, за которое атрибуция была
   * засчитана; см. `attributionWindow`.
   */
  clicked_at: string;
  installed_at: string;
  received_at: string;
};

export type InstallsReport = {
  total: number;
  devices: number;
  /** Переходы по всем партнёрским ссылкам за период. */
  clicks: number;
  by_company: InstallCompany[];
  /** Приходят только при `with_rows=true`. */
  rows: InstallRow[];
};

/**
 * Ошибка запроса с сохранённым HTTP-статусом.
 *
 * Статус нужен числом: 503 от api-server означает «сервис аналитики лежит» —
 * на это экран показывает заглушку и кнопку «Обновить», а не строку ошибки над
 * пустой таблицей. Сеть, не дошедшая до сервера, статуса не имеет вовсе.
 */
export class InstallsRequestError extends Error {
  status: number | undefined;

  constructor(message: string, status?: number) {
    super(message);
    this.name = "InstallsRequestError";
    this.status = status;
  }
}

/** Лежит ли сервис целиком — 5xx или связи не было. */
export function isServiceDown(error: unknown): boolean {
  const status = (error as InstallsRequestError)?.status;
  return status === undefined || status >= 500;
}

export type InstallsParams = {
  /** `YYYY-MM-DD`, включительно, границы суток по Москве. */
  dateFrom: string;
  dateTo: string;
  /** Пусто — все компании. */
  companyIds?: number[];
  withRows?: boolean;
  limit?: number;
  offset?: number;
};

export async function fetchInstalls({
  dateFrom,
  dateTo,
  companyIds = [],
  withRows = false,
  limit = ROWS_PAGE_SIZE,
  offset = 0,
}: InstallsParams): Promise<InstallsReport> {
  const params = new URLSearchParams({
    date_from: dateFrom,
    date_to: dateTo,
    with_rows: String(withRows),
    limit: String(Math.min(limit, MAX_ROWS_LIMIT)),
    offset: String(offset),
  });
  // Повторяющийся параметр, а не список через запятую: ручка объявлена как
  // `list[int] | None = Query(...)`, и «1,2» она разобрала бы как одно число.
  for (const id of companyIds) params.append("company_id", String(id));

  const response = await apiFetch(`/api/admin/analytics/installs?${params}`);
  if (!response) {
    throw new InstallsRequestError("Не удалось связаться с сервером.");
  }
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    const detail = typeof body?.detail === "string" ? body.detail : "";
    throw new InstallsRequestError(
      detail || "Не удалось загрузить отчёт об установках.",
      response.status,
    );
  }
  const data = (await response.json().catch(() => null)) as Partial<InstallsReport> | null;
  return {
    total: Number(data?.total ?? 0),
    devices: Number(data?.devices ?? 0),
    clicks: Number(data?.clicks ?? 0),
    by_company: Array.isArray(data?.by_company) ? data.by_company : [],
    rows: Array.isArray(data?.rows) ? data.rows : [],
  };
}

/**
 * Подпись компании в таблице — три источника по убыванию правдивости.
 *
 * 1. `company.name` — настоящее название из `mydb`, то, что человек ожидает
 *    увидеть;
 * 2. `company_name` — транслитерированный slug из самой ссылки («Бобус» →
 *    `bobus`), его подставляет `slugifyCompanyName` при копировании. Это то,
 *    что реально приехало в постбэке, и подпись на случай, когда компании в
 *    базе уже нет;
 * 3. голый id — у ссылок, выданных до появления параметра `company_name`.
 *
 * Порядок именно такой, а не наоборот: slug неизменен с момента выдачи ссылки,
 * и компания, сменившая название, показывалась бы под старым.
 */
export function companyLabel(row: {
  company_id: number | null;
  company_name: string;
  company?: CompanyBrief | null;
}): string {
  if (row.company_id === null) return "Без компании";
  return row.company?.name || row.company_name || `Компания #${row.company_id}`;
}

/**
 * Дата и время по Москве — общий `formatMoscow` (`lib/format.ts`).
 *
 * Пояс зрителя здесь не годится: период отчёта режется по московским суткам
 * (`installDayExpr` в сервисе аналитики), и установка, показанная зрителю из
 * Берлина как «21:30 вчера», лежала бы при этом в сегодняшней корзине — без
 * единого намёка почему.
 */
export { formatMoscow } from "./format";

/**
 * Задержка доставки постбэка — разница `received_at` и `installed_at`.
 *
 * Число само по себе неинтересно, но постбэк, пролежавший сутки в ретраях,
 * иначе выглядит как вчерашняя установка, посчитанная сегодня, и объяснить
 * расхождение с кабинетом AppMetrica будет нечем.
 */
export function deliveryLag(installedAt: string, receivedAt: string): string | null {
  return elapsed(installedAt, receivedAt);
}

/**
 * Окно атрибуции — сколько прошло от клика до установки.
 *
 * Пусто, когда клика не было: на Android атрибуция идёт через Google Play
 * Install Referrer, объекта клика там нет, и `clicked_at` приходит пустым. Это
 * штатное состояние, а не пропуск — рисовать вместо него ноль значило бы
 * сказать «кликнули и тут же поставили» там, где клика не измеряли вовсе.
 *
 * Смотреть на него стоит на iOS. Install Referrer там не существует, атрибуция
 * возможна только вероятностным матчингом (`match_type: "fingerprint"`), и
 * длинное окно — единственный видимый признак, что матчинг подобрал чужой клик:
 * сутки между кликом и установкой это не «пользователь подумал», это совпадение
 * по IP и модели устройства, выданное за переход.
 */
export function attributionWindow(clickedAt: string, installedAt: string): string | null {
  if (!clickedAt) return null;
  return elapsed(clickedAt, installedAt);
}

/** Человеческая разница двух моментов. Общая для задержки доставки и окна атрибуции. */
function elapsed(fromISO: string, toISO: string): string | null {
  const from = new Date(fromISO).getTime();
  const to = new Date(toISO).getTime();
  if (Number.isNaN(from) || Number.isNaN(to)) return null;
  const seconds = Math.round((to - from) / 1000);
  // Отрицательная разница — не «мгновенно», а рассогласование часов на чужой
  // стороне; выдавать её за ноль значило бы прятать ровно тот случай, ради
  // которого колонка и заведена.
  if (seconds < 0) return "часы разошлись";
  if (seconds < 60) return `${seconds} с`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} мин`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)} ч`;
  return `${Math.round(seconds / 86400)} сут`;
}
