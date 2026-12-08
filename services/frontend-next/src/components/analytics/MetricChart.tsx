"use client";

import { useMemo, useState } from "react";
import { dayLabel, periodDays } from "@/lib/format";
import { Card } from "./Card";
import { SegmentedControl } from "./SegmentedControl";
import { TimelineChart } from "./TimelineChart";

/**
 * График по дням для страницы одного объекта — товара или ролика.
 *
 * Метрику держит внутри себя и переключает без запроса: ручка отдаёт все
 * метрики в одной точке дня, и второй поход за уже приехавшим числом стоил бы
 * только задержки.
 *
 * От `DetailHero` отличается тем, что не показывает крупного числа с дельтой:
 * это график-спутник, а не заголовок экрана. Метрики ему всё равно передаются
 * снаружи — у ролика запуски и время просмотра, у товара корзина и избранное, —
 * и зашивать их список внутрь значило бы держать здесь знание про оба.
 */

export type ChartMetric<T extends string> = {
  value: T;
  label: string;
  /** Подпись в подсказке графика. */
  title: string;
  /** Время просмотра в подсказке обязано быть временем, а не числом миллисекунд. */
  format?: (value: number) => string;
};

export function MetricChart<T extends string>({
  title,
  hint,
  days,
  points,
  metrics,
  filter,
}: {
  title: string;
  hint?: React.ReactNode;
  days: number;
  /** Точки как их отдаёт ручка: только дни с событиями, остальные достраиваем. */
  points: ({ day: string } & Record<T, number>)[];
  metrics: ChartMetric<T>[];
  /**
   * Переключатель НАБОРА объектов — над графиком, отдельно от метрики.
   *
   * Метрика живёт в углу карточки и меняется без запроса: все её значения
   * приезжают в одной точке дня. Набор так не умеет — это другой список id, то
   * есть новый поход на сервер, — поэтому и стоит отдельно: два переключателя
   * рядом читались бы как один составной, хотя стоят они разного.
   */
  filter?: React.ReactNode;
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

  return (
    <Card
      title={title}
      hint={hint}
      aside={
        <SegmentedControl
          ariaLabel="Что показывать на графике"
          options={metrics}
          value={metric}
          onChange={setMetric}
          size="sm"
        />
      }
    >
      {filter ? <div className="mt-4">{filter}</div> : null}

      <div className="mt-5 h-[220px] sm:h-[260px]">
        <TimelineChart
          labels={series.labels}
          values={series.values}
          title={active.title}
          formatValue={active.format}
        />
      </div>
      <p className="mt-3 text-xs text-[#9aa7b4]">
        Дни без событий показаны нулями
      </p>
    </Card>
  );
}
