"use client";

import { useEffect, useRef } from "react";
import {
  CategoryScale,
  Chart,
  Filler,
  LineController,
  LineElement,
  LinearScale,
  PointElement,
  Tooltip,
  type ChartConfiguration,
} from "chart.js";

/**
 * Линейный график по дням — один на все экраны аналитики: сводку, товар и
 * ролик. Отдельным файлом, а не внутри `DetailHero`: три копии одной настройки Chart.js
 * разъезжаются на первой же правке сетки, и на соседних вкладках это читается
 * как разные графики про разное.
 */

// Регистрируем только то, что рисуем. Chart.auto подтянул бы все типы графиков
// разом — это лишние ~60 КБ в бандле ради одного линейного.
Chart.register(
  LineController,
  LineElement,
  PointElement,
  CategoryScale,
  LinearScale,
  Filler,
  Tooltip,
);

const FONT = "'PT Sans Caption', sans-serif";

type Props = {
  labels: string[];
  /**
   * `null` — разрыв линии, а не ноль.
   *
   * Экраны аналитики достраивают пропущенные дни нулями сами, и для них ноль
   * честный: день в периоде был, событий в нём не было. У отчётов, которые
   * приезжают файлами из магазинов, пропуск значит другое — файла за эти сутки
   * ещё нет, — и ноль нарисовал бы провал установок на ровном месте. Chart.js
   * рвёт линию на `null` сам, `spanGaps` мы не включаем.
   */
  values: (number | null)[];
  title: string;
  /** Форматирование значения в подсказке — время просмотра не читается в «мс». */
  formatValue?: (value: number) => string;
};

/**
 * Chart.js рисует в canvas, то есть мимо React. Инстанс держим в ref и на
 * каждое изменение данных обновляем существующий, а не пересоздаём:
 * пересоздание сбрасывало бы анимацию на каждом переключении метрики.
 */
export function TimelineChart({ labels, values, title, formatValue }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const chartRef = useRef<Chart | null>(null);

  // Форматтер держим в ref: он приходит новой функцией на каждый рендер, и
  // положив его в зависимости эффекта, мы пересобирали бы график вхолостую.
  const formatRef = useRef(formatValue);
  formatRef.current = formatValue;

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    if (chartRef.current) {
      const chart = chartRef.current;
      chart.data.labels = labels;
      chart.data.datasets[0].data = values;
      chart.data.datasets[0].label = title;
      chart.update();
      return;
    }

    const context = canvas.getContext("2d");
    if (!context) return;

    // Градиент строится от контекста, поэтому живёт здесь, а не в константах.
    const gradient = context.createLinearGradient(0, 0, 0, 240);
    gradient.addColorStop(0, "rgba(19,127,236,0.22)");
    gradient.addColorStop(1, "rgba(19,127,236,0)");

    const config: ChartConfiguration<"line"> = {
      type: "line",
      data: {
        labels,
        datasets: [
          {
            label: title,
            data: values,
            borderColor: "#137fec",
            backgroundColor: gradient,
            borderWidth: 2,
            fill: true,
            tension: 0.3,
            pointRadius: 0,
            pointHoverRadius: 5,
            pointHoverBackgroundColor: "#137fec",
            pointHoverBorderColor: "#fff",
            pointHoverBorderWidth: 2,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        /*
         * Движения у графика нет, и это решение, а не пропущенная настройка.
         *
         * По умолчанию Chart.js рисует линию за секунду и ещё секунду морфит
         * её на каждом `chart.update()` — то есть при каждом переключении
         * метрики в `SegmentedControl` над карточкой. Это данные, которые
         * читают: человек переключил метрику, чтобы увидеть число, и секунда
         * перерисовки стоит между ним и ответом.
         *
         * Вторая причина весомее первой. Правило «меньше движения» из
         * `globals.css` (одно на весь документ) глушит
         * переходы и ключевые кадры документа, но до холста не достаёт вовсе:
         * Chart.js считает кадры сам и пишет их в canvas. Пока эта строка не
         * стояла, график был единственным местом в сервисе, где просьба
         * «меньше движения» не исполнялась.
         *
         * `animation: false` выключает и первую отрисовку, и обновления:
         * `update()` берёт options того же графика.
         */
        animation: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: "#111418",
            padding: 10,
            cornerRadius: 8,
            displayColors: false,
            titleFont: { family: FONT, size: 12 },
            bodyFont: { family: FONT, size: 13, weight: "bold" },
            callbacks: {
              label: (item) => {
                // Разрыв линии подписывается словами. `Number(null)` дал бы
                // ноль, то есть ту самую подмену «не посчитано» нулём, ради
                // которой разрыв и рисуется.
                if (item.raw === null || item.raw === undefined) {
                  return `${item.dataset.label}: нет данных`;
                }
                const raw = Number(item.raw);
                const format = formatRef.current;
                return `${item.dataset.label}: ${
                  format ? format(raw) : raw.toLocaleString("ru-RU")
                }`;
              },
            },
          },
        },
        scales: {
          x: {
            grid: { display: false },
            border: { display: false },
            ticks: {
              color: "#9aa7b4",
              font: { family: FONT, size: 11 },
              maxTicksLimit: 8,
              autoSkip: true,
              maxRotation: 0,
            },
          },
          y: {
            beginAtZero: true,
            grid: { color: "#f0f2f4" },
            border: { display: false },
            ticks: {
              color: "#9aa7b4",
              font: { family: FONT, size: 11 },
              maxTicksLimit: 5,
              precision: 0,
            },
          },
        },
      },
    };

    chartRef.current = new Chart(canvas, config);
  }, [labels, values, title]);

  // Уничтожаем только при размонтировании: в эффекте выше это съедало бы
  // инстанс на каждом обновлении данных.
  useEffect(() => {
    return () => {
      chartRef.current?.destroy();
      chartRef.current = null;
    };
  }, []);

  return <canvas ref={canvasRef} />;
}
