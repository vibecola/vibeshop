"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { AdminPage } from "@/components/admin/AdminPage";
import { SegmentedControl } from "@/components/analytics/SegmentedControl";
import { TimelineChart } from "@/components/analytics/TimelineChart";
import { Icon } from "@/components/icons";
import {
  ACTIVITY_WINDOW_DAYS,
  averageDailyActiveShare,
  avgConcurrent,
  avgLabel,
  change,
  changeLabel,
  DEFAULT_WINDOW_SECONDS,
  durationLabel,
  fetchAccounts,
  fetchOnlineHistory,
  fetchOnlineNow,
  isServiceDown,
  MINUTES_PER_DAY,
  minutesLabel,
  PERIOD_CHOICES,
  periodSummary,
  WINDOW_CHOICES,
  type AccountsReport,
  type OnlineDay,
  type OnlineHistory,
  type OnlineNow,
  type PeriodRow,
} from "@/lib/app-audience";
import { DASH, dayLabel, num, periodDays, periodRange } from "@/lib/format";

import {
  AccountsBreakdowns,
  DimensionTable,
  GrowthTable,
  HeatMap,
  HowToRead,
  MinuteSpark,
  PeriodBreakdown,
  SessionBuckets,
  Tile,
  UpdatedAt,
  type HeatMetric,
} from "./ui";

/**
 * Аудитория приложения — /admin/app-audience.
 *
 * Экран отвечает на вопрос **сколько людей пользуется приложением** и растёт
 * ли это число: сейчас, по дням, в какие часы, сколько времени проводят и
 * сколько их зарегистрировалось.
 *
 * Четыре блока живут по разным правилам, и это видно в коде:
 *
 *  * «сейчас» опрашивается цепочкой setTimeout (не интервалом: интервал шлёт
 *    следующий запрос, не дождавшись предыдущего, и ответы приходят вперемешку).
 *    Скрытая вкладка тик пропускает, возврат на вкладку опрашивает сразу;
 *  * история грузится по смене периода и лежит в состоянии — она меняется раз
 *    в десять минут, чаще спрашивать нечего. Вместе с ней — тот же период до
 *    неё, для «было — стало»;
 *  * аккаунты — отдельная ручка api-server (customer.*), своя ошибка и своя
 *    загрузка: сбой аналитики не должен прятать регистрации, и наоборот;
 *  * тепловая карта просит часы только за неделю: за квартал это 2160 строк,
 *    из которых на экране всё равно ничего не разобрать.
 */

const POLL_MS = 10_000;
const HEATMAP_DAYS = 7;

type Props = {
  /** Первый кадр истории с сервера: за месяц он к TTFB не устареет. */
  initialHistory: OnlineHistory | null;
  initialDays: number;
};

export function AudienceClient({ initialHistory, initialDays }: Props) {
  const [windowSeconds, setWindowSeconds] = useState<number>(DEFAULT_WINDOW_SECONDS);
  const [now, setNow] = useState<OnlineNow | null>(null);
  const [nowError, setNowError] = useState<string | null>(null);

  const [days, setDays] = useState<number>(initialDays);
  const [history, setHistory] = useState<OnlineHistory | null>(initialHistory);
  const [previous, setPrevious] = useState<OnlineHistory | null>(null);
  const [activityHistory, setActivityHistory] = useState<OnlineDay[]>(initialHistory?.days ?? []);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [historyLoading, setHistoryLoading] = useState(false);

  const [accounts, setAccounts] = useState<AccountsReport | null>(null);
  const [accountsError, setAccountsError] = useState<string | null>(null);

  const [heatMetric, setHeatMetric] = useState<HeatMetric>("devices");
  const [dayChart, setDayChart] = useState<DayChart>("avg_concurrent");

  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const windowRef = useRef(windowSeconds);
  windowRef.current = windowSeconds;

  const loadNow = useCallback(async () => {
    try {
      const data = await fetchOnlineNow(windowRef.current);
      setNow(data);
      setNowError(null);
    } catch (error) {
      setNowError(
        isServiceDown(error)
          ? "Аналитика временно недоступна."
          : (error as Error).message || "Не удалось прочитать, кто сейчас в приложении.",
      );
    }
  }, []);

  // Цепочка, а не интервал: следующий опрос ставится только после ответа.
  useEffect(() => {
    let stopped = false;

    const tick = async () => {
      if (stopped) return;
      if (document.visibilityState === "visible") {
        await loadNow();
      }
      if (!stopped) timer.current = setTimeout(tick, POLL_MS);
    };

    void tick();

    // Возврат на вкладку опрашивает сразу: ждать полный тик после сворачивания
    // значит показывать заведомо устаревшее число.
    const onVisible = () => {
      if (document.visibilityState === "visible") void loadNow();
    };
    document.addEventListener("visibilitychange", onVisible);

    return () => {
      stopped = true;
      if (timer.current) clearTimeout(timer.current);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [loadNow]);

  // Смена окна не ждёт следующего тика.
  useEffect(() => {
    void loadNow();
  }, [windowSeconds, loadNow]);

  const { from: historyFrom, to: historyTo } = periodRange(days);
  const activityWindow = periodDays(ACTIVITY_WINDOW_DAYS + 1);
  const activityFrom = activityWindow[0];
  const activityTo = activityWindow[ACTIVITY_WINDOW_DAYS - 1];
  const coversActivityWindow = historyFrom <= activityFrom;

  // История за период и за такой же период до него — одной загрузкой: таблица
  // «было — стало» без второй половины смысла не имеет.
  useEffect(() => {
    let cancelled = false;
    const prev = periodRange(days, 1);
    setHistoryLoading(true);
    Promise.all([
      fetchOnlineHistory(historyFrom, historyTo, true),
      fetchOnlineHistory(prev.from, prev.to, false),
    ])
      .then(([current, before]) => {
        if (cancelled) return;
        setHistory(current);
        setPrevious(before);
        if (coversActivityWindow) setActivityHistory(current.days);
        setHistoryError(null);
      })
      .catch((error) => {
        if (cancelled) return;
        setHistoryError(
          isServiceDown(error)
            ? "Аналитика временно недоступна."
            : (error as Error).message || "Не удалось прочитать историю аудитории.",
        );
      })
      .finally(() => {
        if (!cancelled) setHistoryLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [coversActivityWindow, days, historyFrom, historyTo]);

  useEffect(() => {
    if (coversActivityWindow) return;

    let cancelled = false;
    fetchOnlineHistory(activityFrom, activityTo, false)
      .then((report) => {
        if (!cancelled) setActivityHistory(report.days);
      })
      .catch(() => {
        // Данные предыдущей загрузки ещё подходят, если окно не сместилось.
      });

    return () => {
      cancelled = true;
    };
  }, [activityFrom, activityTo, coversActivityWindow]);

  useEffect(() => {
    let cancelled = false;
    const { from, to } = periodRange(days);
    fetchAccounts(from, to)
      .then((data) => {
        if (cancelled) return;
        setAccounts(data);
        setAccountsError(null);
      })
      .catch((error) => {
        if (cancelled) return;
        setAccountsError((error as Error).message || "Не удалось прочитать сводку по аккаунтам.");
      });
    return () => {
      cancelled = true;
    };
  }, [days]);

  const dayList = periodDays(days);
  const daysByKey = new Map((history?.days ?? []).map((d) => [d.day.slice(0, 10), d]));
  const lastDay = lastKnownDay(history?.days ?? []);
  const dailyActiveShare = averageDailyActiveShare(activityHistory, activityFrom, activityTo);
  const record = peakRecord(history?.days ?? []);
  const summary = periodSummary(history?.days ?? []);
  const summaryBefore = periodSummary(previous?.days ?? []);

  const labels = dayList.map((day) => dayLabel(day));
  const reachSeries = dayList.map((day) => daysByKey.get(day)?.devices ?? 0);
  const peakSeries = dayList.map((day) => daysByKey.get(day)?.peak_concurrent ?? 0);
  const dayChartSeries = dayList.map((day) => dayChartValue(daysByKey.get(day), dayChart));

  const heatDays = dayList.slice(-HEATMAP_DAYS);

  const nowAvg = now ? avgConcurrent(now.active_minutes, Math.max(1, now.window_seconds / 60)) : null;
  const lastDayAvg = lastDay ? avgConcurrent(lastDay.active_minutes, MINUTES_PER_DAY) : null;
  const lastDayAvgSession =
    lastDay && lastDay.sessions && lastDay.session_seconds !== null
      ? lastDay.session_seconds / lastDay.sessions
      : null;

  const accountsByDay = new Map((accounts?.new_per_day ?? []).map((d) => [d.day.slice(0, 10), d.accounts]));
  const newAccountsSeries = dayList.map((day) => accountsByDay.get(day) ?? 0);
  const newChange = accounts ? change(accounts.totals.new_period, accounts.totals.new_previous_period) : null;
  const activeChange = accounts
    ? change(accounts.totals.active_period, accounts.totals.active_previous_period)
    : null;

  return (
    <AdminPage
      title="Аудитория приложения"
      description="Сколько людей в приложении сейчас, по дням и часам, сколько времени проводят и сколько зарегистрировалось"
    >
      <div className="flex flex-col gap-6">
        {/* Сейчас в приложении */}
        <section className="flex flex-col gap-4 rounded-xl border border-neutral-border bg-white p-5 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <Icon name="monitoring" className="text-xl text-primary" />
              <h2 className="text-lg font-semibold text-neutral-text">Сейчас в приложении</h2>
            </div>
            <SegmentedControl
              size="sm"
              ariaLabel="Окно активности"
              value={windowSeconds}
              onChange={setWindowSeconds}
              options={WINDOW_CHOICES.map((w) => ({ value: w.seconds, label: w.label }))}
              stretch
            />
          </div>

          {nowError ? (
            <div className="flex flex-wrap items-center gap-3 rounded-lg bg-[#fdf2f2] px-4 py-3 text-sm text-[#b42318]">
              <span>{nowError}</span>
              <button
                type="button"
                onClick={() => void loadNow()}
                className="inline-flex h-10 items-center rounded-md border border-[#f3c6c2] px-3 text-sm font-medium"
              >
                Повторить
              </button>
            </div>
          ) : null}

          {/* На телефоне четыре цифры стоят сеткой 2×2 под большим числом:
              перенос `flex-wrap` давал рваные ряды «две — одна — одна». */}
          <div className="flex flex-col gap-4 sm:flex-row sm:flex-wrap sm:items-end sm:gap-8">
            <div>
              <div className="text-4xl font-bold tabular-nums text-neutral-text sm:text-5xl">
                {now ? num(now.devices) : DASH}
              </div>
              <div className="mt-1 text-sm text-neutral-text-secondary">
                устройств за последние {Math.round(windowSeconds / 60)} минут
              </div>
            </div>
            <div className="grid grid-cols-2 gap-x-4 gap-y-3 text-sm sm:flex sm:flex-wrap sm:gap-6">
              <Figure label="Вошли в аккаунт" value={now ? num(now.accounts) : DASH} />
              <Figure label="Без входа" value={now ? num(now.anonymous) : DASH} />
              <Figure
                label="Средний онлайн за окно"
                value={avgLabel(nowAvg)}
                hint="активных минут на минуты окна"
              />
              <Figure label="Событий" value={now ? num(now.events) : DASH} />
              <Figure
                label="Сопоставимы с установками"
                value={now ? num(now.matched_appmetrica) : DASH}
              />
            </div>
          </div>

          <div>
            <div className="mb-2 text-xs uppercase tracking-wide text-neutral-text-secondary">
              Последний час, по минутам
            </div>
            <MinuteSpark minutes={now?.minutes ?? []} />
          </div>

          <div className="grid gap-4 md:grid-cols-3">
            <DimensionTable
              title="Платформы"
              kind="platform"
              rows={now?.by_platform ?? []}
              empty="За окно активности не было"
            />
            <DimensionTable
              title="Города"
              kind="city"
              rows={now?.by_city ?? []}
              empty="За окно активности не было"
            />
            <DimensionTable
              title="Версии сборки"
              kind="app_version"
              rows={now?.by_version ?? []}
              empty="За окно активности не было"
            />
          </div>
        </section>

        {/* Период */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <SegmentedControl
            ariaLabel="Период"
            value={days}
            onChange={setDays}
            options={PERIOD_CHOICES.map((d) => ({ value: d, label: `${d} дней` }))}
            stretch
          />
          <UpdatedAt value={history?.updated_at ?? null} />
        </div>

        {historyError ? (
          <div className="rounded-lg bg-[#fdf2f2] px-4 py-3 text-sm text-[#b42318]">
            {historyError}
          </div>
        ) : null}

        <div className="grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-4">
          <Tile
            label="Активных за сутки"
            value={lastDay ? num(lastDay.devices) : DASH}
            hint={lastDay ? `Последние посчитанные сутки: ${dayLabel(lastDay.day.slice(0, 10))}` : undefined}
            icon="groups"
          />
          <Tile
            label="За неделю"
            value={lastDay?.devices_7d != null ? num(lastDay.devices_7d) : DASH}
            hint="Разные устройства за 7 суток подряд"
          />
          <Tile
            label="За месяц"
            value={lastDay?.devices_28d != null ? num(lastDay.devices_28d) : DASH}
            hint="Разные устройства за 28 суток подряд"
          />
          <Tile
            label="Средняя доля активных за день"
            value={dailyActiveShare === null ? DASH : `${Math.round(dailyActiveShare * 100)}%`}
            hint="Доля аудитории за 28 завершённых суток"
          />
        </div>

        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <Tile
            label="Средний онлайн за сутки"
            value={avgLabel(lastDayAvg)}
            hint={
              lastDay?.active_minutes != null
                ? `${minutesLabel(lastDay.active_minutes)} в приложении суммарно`
                : "Человеко-минуты на минуты суток"
            }
            icon="schedule"
          />
          <Tile
            label="Сессий за сутки"
            value={lastDay?.sessions != null ? num(lastDay.sessions) : DASH}
            hint={
              lastDay?.sessions != null && lastDay.devices > 0
                ? `${avgLabel(lastDay.sessions / lastDay.devices)} на устройство`
                : "Заходы с паузами дольше получаса между ними"
            }
          />
          <Tile
            label="Средняя сессия"
            value={durationLabel(lastDayAvgSession)}
            hint="От первой активной минуты до последней"
          />
          <Tile
            label="Медианная сессия"
            value={durationLabel(lastDay?.session_median_seconds ?? null)}
            hint="Половина сессий короче, половина длиннее"
          />
        </div>

        {/* Динамика */}
        <GrowthTable current={summary} previous={summaryBefore} days={days} />

        {/* `min-w-0` у карточек обязателен: холст графика меряет себя по
            содержимому, и без него элемент сетки раздвигал страницу на 320px. */}
        <div className="grid gap-4 xl:grid-cols-2">
          <div className="min-w-0 rounded-xl border border-neutral-border bg-white p-5 shadow-sm">
            <h2 className="mb-3 text-sm font-semibold text-neutral-text">
              Устройств за сутки
            </h2>
            <div className="h-64">
              <TimelineChart labels={labels} values={reachSeries} title="Устройств" />
            </div>
          </div>
          <div className="min-w-0 rounded-xl border border-neutral-border bg-white p-5 shadow-sm">
            <h2 className="mb-3 text-sm font-semibold text-neutral-text">
              Пик одновременных
            </h2>
            <div className="h-64">
              <TimelineChart labels={labels} values={peakSeries} title="Одновременно" />
            </div>
            <p className="mt-2 text-xs text-neutral-text-secondary">
              {record
                ? `Рекорд периода: ${num(record.value)} — ${dayLabel(record.day.slice(0, 10))}`
                : "Пик за период не считали"}
            </p>
          </div>
        </div>

        <div className="grid gap-4 xl:grid-cols-2">
          <div className="min-w-0 rounded-xl border border-neutral-border bg-white p-5 shadow-sm">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-sm font-semibold text-neutral-text">Время в приложении, по дням</h2>
              <SegmentedControl
                size="sm"
                ariaLabel="Что показывать на графике"
                value={dayChart}
                onChange={setDayChart}
                options={DAY_CHARTS.map((c) => ({ value: c.value, label: c.label }))}
              />
            </div>
            <div className="h-64">
              <TimelineChart
                labels={labels}
                values={dayChartSeries}
                title={DAY_CHARTS.find((c) => c.value === dayChart)?.title ?? ""}
                formatValue={dayChart === "avg_session" ? (v) => durationLabel(v * 60) : undefined}
              />
            </div>
            <p className="mt-2 text-xs text-neutral-text-secondary">
              Разрыв линии — сутки, за которые это число не считали.
            </p>
          </div>
          <SessionBuckets
            buckets={history?.session_buckets ?? []}
            empty={historyLoading ? "Загружаем…" : "За период сессии не считали"}
          />
        </div>

        {/* Тепловая карта */}
        <section className="flex flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-lg font-semibold text-neutral-text">
              По часам, последние {heatDays.length} суток
            </h2>
            <SegmentedControl
              size="sm"
              ariaLabel="Что показывать в клетке"
              value={heatMetric}
              onChange={setHeatMetric}
              options={[
                { value: "devices" as HeatMetric, label: "Устройств за час" },
                { value: "peak" as HeatMetric, label: "Пик одновременных" },
                { value: "avg" as HeatMetric, label: "Средний онлайн" },
              ]}
              stretch
            />
          </div>
          <HeatMap hours={history?.hours ?? []} metric={heatMetric} days={heatDays} />
        </section>

        {/* Разрезы за период */}
        <div className="grid gap-4 xl:grid-cols-3">
          <PeriodBreakdown
            title="Платформы за период"
            kind="platform"
            rows={pick(history?.by, "platform")}
            empty={historyLoading ? "Загружаем…" : "За период данных нет"}
          />
          <PeriodBreakdown
            title="Города за период"
            kind="city"
            rows={pick(history?.by, "city")}
            empty={historyLoading ? "Загружаем…" : "За период данных нет"}
          />
          <PeriodBreakdown
            title="Версии сборки за период"
            kind="app_version"
            rows={pick(history?.by, "app_version")}
            empty={historyLoading ? "Загружаем…" : "За период данных нет"}
          />
        </div>

        {/* Аккаунты */}
        <section className="flex flex-col gap-4">
          <div className="flex items-center gap-2">
            <Icon name="person" className="text-xl text-primary" />
            <h2 className="text-lg font-semibold text-neutral-text">Аккаунты приложения</h2>
          </div>
          <p className="-mt-2 text-sm text-neutral-text-secondary">
            Регистрации и входы по базе api-server. Это люди, а не устройства: с числами выше
            сходиться не обязаны.
          </p>

          {accountsError ? (
            <div className="rounded-lg bg-[#fdf2f2] px-4 py-3 text-sm text-[#b42318]">{accountsError}</div>
          ) : null}

          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <Tile
              label="Всего аккаунтов"
              value={accounts ? num(accounts.totals.accounts) : DASH}
              hint={accounts ? `Удалено или обезличено: ${num(accounts.totals.deleted)}` : undefined}
              icon="person"
            />
            <Tile
              label={`Новых за ${days} дней`}
              value={accounts ? num(accounts.totals.new_period) : DASH}
              hint={
                accounts
                  ? `${changeLabel(newChange)} к предыдущим ${days} дням (было ${num(accounts.totals.new_previous_period)})`
                  : undefined
              }
            />
            <Tile
              label={`Заходили за ${days} дней`}
              value={accounts ? num(accounts.totals.active_period) : DASH}
              hint={
                accounts
                  ? `${changeLabel(activeChange)} к предыдущим (было ${num(accounts.totals.active_previous_period)}). Вход или обновление токена`
                  : undefined
              }
            />
            <Tile
              label="Доля вошедших сейчас"
              value={now && now.devices > 0 ? `${Math.round((now.accounts / now.devices) * 100)}%` : DASH}
              hint="Устройств с аккаунтом среди тех, кто сейчас в приложении"
            />
          </div>

          <div className="rounded-xl border border-neutral-border bg-white p-5 shadow-sm">
            <h2 className="mb-3 text-sm font-semibold text-neutral-text">Новых аккаунтов в сутки</h2>
            <div className="h-56">
              <TimelineChart labels={labels} values={newAccountsSeries} title="Регистраций" />
            </div>
          </div>

          {accounts ? <AccountsBreakdowns report={accounts} /> : null}
        </section>

        <HowToRead />
      </div>
    </AdminPage>
  );
}

function Figure({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div>
      <div className="text-xl font-semibold tabular-nums text-neutral-text">{value}</div>
      <div className="text-xs text-neutral-text-secondary">{label}</div>
      {hint ? <div className="text-[11px] text-neutral-text-secondary">{hint}</div> : null}
    </div>
  );
}

function pick(rows: PeriodRow[] | undefined, dimension: string): PeriodRow[] {
  return (rows ?? []).filter((row) => row.dimension === dimension);
}

/**
 * Последние сутки, за которые вообще есть строка.
 *
 * Не «сегодня»: сегодняшняя строка появляется после первого прохода агрегата,
 * и до него плитки показывали бы прочерки при живых вчерашних числах.
 */
function lastKnownDay(days: OnlineDay[]): OnlineDay | null {
  return days.length ? days[days.length - 1] : null;
}

function peakRecord(days: OnlineDay[]): { day: string; value: number } | null {
  let best: { day: string; value: number } | null = null;
  for (const day of days) {
    if (day.peak_concurrent === null) continue;
    if (!best || day.peak_concurrent > best.value) {
      best = { day: day.day, value: day.peak_concurrent };
    }
  }
  return best;
}

/* ─── График по дням: три метрики на одном месте ───────────────────────── */

type DayChart = "avg_concurrent" | "sessions" | "avg_session";

const DAY_CHARTS: { value: DayChart; label: string; title: string }[] = [
  { value: "avg_concurrent", label: "Средний онлайн", title: "В среднем в приложении" },
  { value: "sessions", label: "Сессий", title: "Сессий" },
  { value: "avg_session", label: "Средняя сессия", title: "Минут за сессию" },
];

/**
 * Точка графика за сутки или `null` — разрыв линии. Ноль здесь не честный:
 * сутки без строки или без посчитанных минут — это «не считали», а не «никого
 * не было», и нулём они нарисовали бы провал аудитории.
 */
function dayChartValue(day: OnlineDay | undefined, chart: DayChart): number | null {
  if (!day) return null;
  switch (chart) {
    case "avg_concurrent": {
      const value = avgConcurrent(day.active_minutes, MINUTES_PER_DAY);
      return value === null ? null : Math.round(value * 100) / 100;
    }
    case "sessions":
      return day.sessions;
    case "avg_session":
      if (day.sessions === null || day.session_seconds === null) return null;
      return day.sessions > 0 ? Math.round((day.session_seconds / day.sessions / 60) * 10) / 10 : 0;
    default:
      return null;
  }
}
