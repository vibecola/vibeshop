"use client";

import { num, pct } from "@/lib/format";
import type { DonutSlice } from "@/lib/admin-catalog-overview-logic";

/**
 * Кольцо «кто сколько занял» — инлайновым SVG, без библиотеки графиков.
 *
 * Секторов не больше шести: это держит `donutSlices`. Цвет идёт по номеру
 * сектора из токенов `--color-chart-*` в `globals.css`, у «Остальных» серый.
 * Между секторами просвет в 2px цвета фона, чтобы соседние цвета не сливались.
 *
 * Сектор, меньший 1,2%, рисуется шириной в 1,2%: иначе он выглядит отсутствующим,
 * а не маленьким. То же правило, что у полосок `BarList`. Если так подняли
 * несколько секторов, сумма их долей превысила бы единицу и кольцо перекрыло
 * бы само себя — поэтому итоговые доли масштабируются к сумме уже поднятых
 * значений, а не берутся как есть.
 *
 * Подсветка общая с легендой: наведение на сектор или на строку легенды
 * поднимает одно и то же `active`. Число и процент сектора пишет легенда и
 * всплывающая подсказка, на самом кольце подписей нет.
 */

const SIZE = 176;
const RADIUS = 70;
const THICKNESS = 22;
const GAP = 2;
const MIN_SHARE = 0.012;

const SLOT_COLORS = [
  "var(--color-chart-1)",
  "var(--color-chart-2)",
  "var(--color-chart-3)",
  "var(--color-chart-4)",
  "var(--color-chart-5)",
];

export function sliceColor(slot: number | null): string {
  return slot === null ? "var(--color-chart-rest)" : (SLOT_COLORS[slot] ?? "var(--color-chart-rest)");
}

type Props = {
  slices: DonutSlice[];
  total: number;
  active: string | null;
  onActive: (key: string | null) => void;
};

export function DonutChart({ slices, total, active, onActive }: Props) {
  const circumference = 2 * Math.PI * RADIUS;
  const single = slices.length === 1;
  // Доли после пола в 1,2%: их сумма может превысить единицу, и без
  // перемасштабирования дуги захлестнули бы друг друга. Делим каждую на их
  // сумму, чтобы вместе они снова давали ровно полный круг.
  const floored = slices.map((slice) => Math.max(slice.share, MIN_SHARE));
  const flooredTotal = floored.reduce((sum, share) => sum + share, 0) || 1;
  let offset = 0;

  return (
    <svg
      viewBox={`0 0 ${SIZE} ${SIZE}`}
      width={SIZE}
      height={SIZE}
      className="shrink-0"
      role="img"
      aria-label={`Товары по компаниям, всего ${num(total)}`}
      onPointerLeave={() => onActive(null)}
    >
      <g transform={`rotate(-90 ${SIZE / 2} ${SIZE / 2})`}>
        {slices.map((slice, index) => {
          const full = (floored[index] / flooredTotal) * circumference;
          const length = single ? circumference : Math.max(full - GAP, 1);
          const dashOffset = -offset;
          offset += single ? circumference : full;
          const isActive = active === slice.key;
          return (
            <circle
              key={slice.key}
              cx={SIZE / 2}
              cy={SIZE / 2}
              r={RADIUS}
              fill="none"
              stroke={sliceColor(slice.slot)}
              strokeWidth={isActive ? THICKNESS + 6 : THICKNESS}
              strokeDasharray={`${length} ${circumference - length}`}
              strokeDashoffset={dashOffset}
              opacity={active === null || isActive ? 1 : 0.45}
              className="cursor-pointer transition-[stroke-width,opacity] duration-fast ease-settle"
              onPointerEnter={() => onActive(slice.key)}
            >
              <title>{`${slice.label}: ${num(slice.value)} · ${pct(slice.share)}`}</title>
            </circle>
          );
        })}
      </g>
      <text
        x="50%"
        y="47%"
        textAnchor="middle"
        className="fill-neutral-text text-[26px] font-bold"
      >
        {num(total)}
      </text>
      <text
        x="50%"
        y="60%"
        textAnchor="middle"
        className="fill-neutral-text-secondary text-[12px]"
      >
        товаров
      </text>
    </svg>
  );
}
