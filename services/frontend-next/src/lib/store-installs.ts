/**
 * Установки по данным самих магазинов — типы и запрос отчёта.
 *
 * Источник один: `GET /api/admin/analytics/store-installs` в api-server
 * (services/api-server/app/routers/store_installs.py). Данные лежат в `mydb`,
 * куда их складывает тянучка: оба магазина отдают файлы раз в сутки, и качать
 * их в момент открытия экрана значило бы мегабайты на каждое нажатие фильтра.
 *
 * **Это второй счётчик тех же установок, а не вторая половина нашего.** Рядом,
 * на соседней вкладке, живёт `app-installs.ts` — постбэк AppMetrica, где
 * установка связана с НАШЕЙ компанией через `ref` в партнёрской ссылке. Здесь
 * считает магазин: он видит все установки, включая органику, но про компанию не
 * знает ничего и знать не может — в ссылке до него доезжает рекламная кампания,
 * а не наш `company_id`. Складывать эти числа нельзя ни при каких
 * обстоятельствах, и разбивки по компаниям на этой вкладке нет по устройству
 * данных, а не по недоделке.
 *
 * Отсюда же расхождение, которое экран обязан объяснять словами: установок у
 * магазина всегда БОЛЬШЕ, чем у нас. Наш счётчик видит только то, что AppMetrica
 * сумела приписать, а на iOS атрибуция вероятностная — install referrer там не
 * существует вовсе.
 *
 * Что здесь считается установкой: **установка на устройство**, не загрузка. У
 * Apple есть оба отчёта, у Google в файле лежат Daily Device Installs; взята
 * пара «установки и удаления», чтобы колонка значила на обеих платформах одно и
 * то же. Разбор — в api-server, см. `services/store_installs.py`.
 */

import { apiFetch } from "./auth-client";

/** Счётчики одной платформы за сутки. */
export type StoreDayCounts = {
  /**
   * Установок на устройства: первые загрузки плюс повторные. Обновления сюда не
   * входят — у Apple событие `Install` пишется и на них, сервер их отбрасывает.
   * `null` — не посчитано, см. правило про null.
   */
  installs: number | null;
  /**
   * Первые загрузки — то же число, что App Store Connect показывает как «Первые
   * загрузки». Только iOS: у Google такого разреза нет, там всегда `null`.
   */
  first_downloads: number | null;
  /** Удалений. У Google приезжают отрицательными, знак снят на сервере. */
  deletions: number | null;
  /** Активных устройств. Только Android: у Apple такой колонки нет вовсе. */
  devices: number | null;
};

/**
 * Сутки периода. `null` у платформы — «за этот день данных нет».
 *
 * Пропущенный день обязан остаться дырой: ноль на его месте нарисовал бы провал
 * установок там, где на самом деле не доехал файл. Дни возвращаются на весь
 * период подряд, включая те, которых в базе нет, — иначе график сжался бы и
 * показал соседние сутки соседними точками.
 */
export type StoreDay = {
  day: string;
  ios: StoreDayCounts | null;
  android: StoreDayCounts | null;
};

export type StoreTotals = {
  /** `null` — за период нет ни одних суток этой платформы. */
  installs: number | null;
  /** Только iOS; `null` у Android и у периода без суток. */
  first_downloads: number | null;
  deletions: number | null;
  /** Сколько суток периода вообще есть в базе. */
  days: number;
};

/** За какие сутки у источника вообще есть числа. */
export type StoreCoverage = {
  first_day: string;
  last_day: string;
  days: number;
};

/**
 * Состояние источника словами.
 *
 * Четыре состояния, и все четыре выглядят на графике одинаково — пустотой,
 * поэтому различает их только эта строка:
 *  * `not_configured` — ключа или бакета нет, тянуть нечем;
 *  * `waiting` — настроено, но первых данных ещё не было (Apple готовит их
 *    сутки-двое после подписки на отчёты);
 *  * `error` — последний заход сломался; текст ошибки едет как есть, экран
 *    админский и прятать от админа его собственную поломку незачем;
 *  * `ok` — данные приезжают.
 */
export type StoreSourceState = "not_configured" | "waiting" | "error" | "ok";

export type StoreSource = {
  state: StoreSourceState;
  error: string | null;
  last_synced_at: string | null;
  coverage: StoreCoverage | null;
};

export type StoreInstallsReport = {
  /** Фактические границы: при «всё время» начало выбирает сервер. */
  date_from: string;
  date_to: string;
  days: StoreDay[];
  totals: { ios: StoreTotals; android: StoreTotals };
  sources: {
    /**
     * `history` — снапшот истории Apple: отдельная подписка, которую Apple
     * готовит дольше ежедневной. Свежие сутки могут уже приезжать, пока он ждёт.
     */
    app_store: StoreSource & {
      history: Omit<StoreSource, "coverage">;
      /** Удаления едут из другого отчёта Apple и ломаются сами по себе. */
      deletions?: Omit<StoreSource, "coverage">;
    };
    google_play: StoreSource;
  };
};

export class StoreInstallsRequestError extends Error {
  status: number | undefined;

  constructor(message: string, status?: number) {
    super(message);
    this.name = "StoreInstallsRequestError";
    this.status = status;
  }
}

/** Лежит ли сервер целиком — 5xx или связи не было. */
export function isServiceDown(error: unknown): boolean {
  const status = (error as StoreInstallsRequestError)?.status;
  return status === undefined || status >= 500;
}

export type StoreInstallsParams = {
  /** `YYYY-MM-DD`, включительно. Не передано — «за всё время»: с первых собранных суток. */
  dateFrom?: string;
  dateTo: string;
};

export async function fetchStoreInstalls({
  dateFrom,
  dateTo,
}: StoreInstallsParams): Promise<StoreInstallsReport> {
  const params = new URLSearchParams({ date_to: dateTo });
  if (dateFrom) params.set("date_from", dateFrom);

  const response = await apiFetch(`/api/admin/analytics/store-installs?${params}`);
  if (!response) {
    throw new StoreInstallsRequestError("Не удалось связаться с сервером.");
  }
  if (!response.ok) {
    let detail = "";
    try {
      detail = ((await response.json()) as { detail?: string }).detail ?? "";
    } catch {
      detail = "";
    }
    throw new StoreInstallsRequestError(
      detail || "Не удалось загрузить отчёт магазинов.",
      response.status,
    );
  }
  return (await response.json()) as StoreInstallsReport;
}

/** Подпись платформы. Одна на карточки, график и таблицу. */
export const PLATFORM_LABEL: Record<"ios" | "android", string> = {
  ios: "iOS",
  android: "Android",
};

/**
 * Сумма по платформам за сутки: `null`, пока нет ни одной.
 *
 * Отдельной функцией, потому что складывать платформы приходится и графику, и
 * карточке итога, а правило «нет данных ни у кого — не ноль, а прочерк»
 * повторять дважды нельзя.
 */
export function totalForDay(day: StoreDay): number | null {
  const parts = [day.ios?.installs, day.android?.installs].filter(
    (value): value is number => typeof value === "number",
  );
  return parts.length ? parts.reduce((sum, value) => sum + value, 0) : null;
}

/**
 * Сутки периода, свёрнутые в месяцы.
 *
 * Месяц берёт только те сутки, что есть: складывать пропуски с нулями значило
 * бы показать неполный месяц полным. Месяц без единых суток не появляется в
 * ряду вовсе.
 */
export function byMonth(days: StoreDay[]): { label: string; value: number | null }[] {
  const months = new Map<string, number | null>();
  for (const day of days) {
    const key = day.day.slice(0, 7);
    const value = totalForDay(day);
    if (value === null) {
      if (!months.has(key)) months.set(key, null);
      continue;
    }
    months.set(key, (months.get(key) ?? 0) + value);
  }
  return [...months.entries()].map(([label, value]) => ({ label, value }));
}
