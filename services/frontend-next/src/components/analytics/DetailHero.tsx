"use client";

import { useMemo, useState } from "react";
import { dayLabel, num, periodDays } from "@/lib/format";
import { comparisonNote, delta } from "./delta";
import { TimelineChart } from "./TimelineChart";

/**
 * Шапка страницы одного объекта: большое число активной метрики, дельта к
 * прошлому периоду, график во всю ширину и ряд чипов под ним.
 *
 * Чипы, а не сегменты-вкладки, потому что этот блок заменил собой ещё и плитку
 * из четырёх чисел: вкладка показала бы число только выбранной метрики, и три
 * из четырёх исчезли бы с экрана до клика. Чип несёт свою метрику вместе со
 * своим числом и своей дельтой — один блок вместо двух, ни одно число не
 * потеряно.
 *
 * От `Hero` на сводной отличается тем же, чем `MetricChart`: метрики у каждого
 * объекта свои, и зашивать их список сюда значило бы держать здесь знание про
 * товары и ролики сразу.
 */

export type DetailMetric<T extends string> = {
  value: T;
  /** Подпись на чипе — короткая, их четыре в ряд. */
  label: string;
  /** Подпись в подсказке графика. */
  title: string;
  /** Строка над большим числом: что именно случилось, человеческим языком. */
  hero: string;
  /**
   * Что метрика значит и чего не значит — под большим числом, пока она активна.
   *
   * Отдельно от общего `hint` блока: на странице одного объекта оговорка одна на
   * все чипы («показ это одно, открытие другое»), а на сводной у каждой метрики
   * своя, и общая строка там описывала бы не то число, которое видно на экране.
   */
  desc?: React.ReactNode;
  /** Итог за период — из сводки, а не сумма точек: график достраивает нули, сводка нет. */
  total: number | null | undefined;
  /** Тот же итог за предыдущий период. Пусто — сравнивать не с чем. */
  previous: number | null | undefined;
  /**
   * Оговорка, которая касается только этой метрики, — видна, пока она активна.
   * Здесь живут числа, которым не нужен свой чип: «из избранного убрали 12».
   */
  note?: React.ReactNode;
  /** Время просмотра в подсказке обязано быть временем, а не числом миллисекунд. */
  format?: (value: number) => string;
};

/**
 * Плашка «+12%» / «−12%». Одна на большое число и на чипы, размер — параметром.
 */
export function DeltaBadge({ value, size }: { value: number; size: "md" | "sm" }) {
  const up = value >= 0;
  const box =
    size === "md"
      ? "gap-1 rounded-full px-2.5 py-1 text-[13px]"
      : "gap-0.5 rounded-full px-1.5 py-0.5 text-[11px]";
  return (
    <span
      className={`inline-flex items-center font-bold ${box} ${
        up ? "bg-[#e8f5ec] text-[#1d7a4f]" : "bg-[#fdeeee] text-[#c2410c]"
      }`}
    >
      <span
        className={`material-symbols-outlined ${
          size === "md" ? "text-[16px]" : "text-[13px]"
        }`}
      >
        {up ? "trending_up" : "trending_down"}
      </span>
      {up ? "+" : "−"}
      {Math.abs(Math.round(value * 100))}%
    </span>
  );
}

export function DetailHero<T extends string>({
  days,
  points,
  metrics,
  hint,
}: {
  days: number;
  /** Точки как их отдаёт ручка: только дни с событиями, остальные достраиваем. */
  points: ({ day: string } & Record<T, number>)[];
  metrics: DetailMetric<T>[];
  /**
   * Оговорка под большим числом, общая на все метрики. Своя оговорка метрики
   * (`desc`) её вытесняет: две подряд описывали бы одно число дважды.
   */
  hint?: React.ReactNode;
}) {
  const [metric, setMetric] = useState<T>(metrics[0].value);
  const active = metrics.find((item) => item.value === metric) ?? metrics[0];

  // Ручка отдаёт ТОЛЬКО дни с событиями — пропуски достраиваем нулями сами.
  // Здесь ноль честный: день в периоде был, событий в нём не было.
  const series = useMemo(() => {
    const byDay = new Map(points.map((point) => [point.day, point]));
    const labels: string[] = [];
    const values: number[] = [];
    for (const day of periodDays(days)) {
      labels.push(dayLabel(day));
      values.push(byDay.get(day)?.[metric] ?? 0);
    }
    return { labels, values };
  }, [points, days, metric]);

  const activeDelta = delta(active.total, active.previous);
  const note = active.desc ?? hint;

  // Колонки от числа метрик, а не зашитые четыре: у сводной специалиста их три,
  // и в сетке на четыре последняя четверть оставалась пустой — экран из-за неё
  // читался как недорисованный.
  //
  // Три чипа стоят в ряд и на телефоне: в столбик они занимают полтора экрана
  // прокрутки под то, что читается одним взглядом, и график с большим числом
  // уезжают за сгиб. Четыре в 390 точек в ряд уже не читаются — им остаётся
  // два ряда по два.
  const columns =
    metrics.length === 3 ? "grid-cols-3" : "grid-cols-2 lg:grid-cols-4";

  return (
    <section className="rounded-xl border border-neutral-border bg-white p-5 sm:p-6">
      <p className="text-sm font-bold text-neutral-text-secondary">
        {active.hero}
      </p>
      <div className="mt-1.5 flex flex-wrap items-baseline gap-3.5">
        <span className="text-[44px] font-bold leading-none tracking-tight text-neutral-text sm:text-[52px]">
          {num(active.total)}
        </span>
        {activeDelta !== null ? (
          <DeltaBadge value={activeDelta} size="md" />
        ) : null}
      </div>
      <p className="mt-2.5 max-w-hint text-[13px] leading-relaxed text-neutral-text-secondary">
        {note ? <>{note} </> : null}
        {comparisonNote(active.previous, days, num)}
        {active.note ? <> {active.note}</> : null}
      </p>

      <div className="mt-5 h-[220px] sm:h-[260px]">
        <TimelineChart
          labels={series.labels}
          values={series.values}
          title={active.title}
          formatValue={active.format}
        />
      </div>

      <div
        role="group"
        aria-label="Что показывать на графике"
        className={`mt-5 grid gap-2 ${columns}`}
      >
        {metrics.map((item) => {
          const itemDelta = delta(item.total, item.previous);
          const isActive = item.value === metric;
          return (
            <button
              key={item.value}
              type="button"
              aria-pressed={isActive}
              onClick={() => setMetric(item.value)}
              className={`rounded-lg border-[1.5px] px-2.5 py-2 text-left transition-colors sm:px-3.5 sm:py-2.5 ${
                isActive
                  ? "border-primary bg-[#f4f8ff]"
                  : "border-neutral-border bg-white hover:border-primary/40"
              }`}
            >
              <span className="block text-[10.5px] font-bold uppercase tracking-[0.04em] text-neutral-text-secondary sm:text-xs sm:tracking-[0.05em]">
                {item.label}
              </span>
              <span className="mt-1 flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
                <span className="text-base font-bold tabular-nums text-neutral-text sm:text-xl">
                  {num(item.total)}
                </span>
                {itemDelta !== null ? (
                  <DeltaBadge value={itemDelta} size="sm" />
                ) : null}
              </span>
            </button>
          );
        })}
      </div>
      <p className="mt-3 text-xs text-[#9aa7b4]">
        Дни без событий показаны нулями
      </p>
    </section>
  );
}
