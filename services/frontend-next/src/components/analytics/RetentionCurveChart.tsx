"use client";

import { useMemo } from "react";

import { usePhone } from "@/components/cabinet/usePhone";
import type { RetentionCurve } from "@/lib/analytics";
import { num, pct } from "@/lib/format";

/**
 * Кривая удержания: сколько людей осталось к каждой доле объекта.
 *
 * График, а не столбики, потому что вопрос у неё другой. Столбики отвечают
 * «сколько дошло до половины», и на них видно четыре независимых числа. Кривая
 * отвечает «где именно бросают», и ответ виден по наклону: пологий участок это
 * «смотрят дальше», обрыв это «уходят здесь». Ради этого же слева стоит начало
 * с сотней процентов — без него у падения нет точки отсчёта.
 *
 * **Ломаная, а не сглаженная.** Между точками сервер ничего не считал, и
 * сглаживание нарисовало бы промежуточные значения, которых нет: на кривой
 * удержания это читалось бы как измеренная форма провала.
 *
 * **Сетку выбирает сервер.** В `points` приезжают либо десятые доли, либо
 * четверти (старые дни, которые досчётом уже не закрыть) — экран рисует то, что
 * пришло, и числа порогов в нём не зашиты.
 */

type Props = {
  curve: RetentionCurve;
  /** Подпись знаменателя: «засчитанных просмотров», «засчитанных чтений». */
  baseLabel: string;
  /** Кого теряют на самом крутом участке: «зрителей», «читателей». */
  audience: string;
};

/** Геометрия в координатах viewBox. Ширина тянется, пропорции сохраняются. */
const VIEW_W = 480;
const VIEW_H = 196;
const PAD_LEFT = 34;
const PAD_RIGHT = 10;
const TOP = 12;
const BOTTOM = 156;

/**
 * Телефон: viewBox в 480 единиц ужимается до ~250px, и подпись в 9 единиц
 * становится пятью пикселями. Проценты оси на телефоне рисуются крупнее (и
 * поле под них шире), а подписи отметок уходят из SVG в HTML под графиком —
 * там они обычного размера и умеют переноситься («Три четверти»).
 */
const PAD_LEFT_PHONE = 64;
const AXIS_FONT_PHONE = 21;

/** Подпись точки. Четверти называются словами, десятые доли — процентами. */
function pointLabel(share: number): string {
  if (share >= 0.995) return "Конец";
  if (share === 0) return "Начало";
  if (share === 0.25) return "Четверть";
  if (share === 0.5) return "Половина";
  if (share === 0.75) return "Три четверти";
  return `${Math.round(share * 100)}%`;
}

export function RetentionCurveChart({ curve, baseLabel, audience }: Props) {
  const phone = usePhone();
  const padLeft = phone ? PAD_LEFT_PHONE : PAD_LEFT;
  // Без подписей отметок внизу SVG короче: их место занимает HTML-строка.
  const viewH = phone ? BOTTOM + 6 : VIEW_H;

  const chart = useMemo(() => {
    // Пустой знаменатель — считать нечего. Проверка внутри мемо, а не вместо
    // него: хук обязан вызываться на каждом рендере, что бы ни приехало.
    if (!curve.base || !curve.points.length) return null;

    // Начало ряда — сам знаменатель: до нулевой доли дошли все, кого посчитали.
    // Сервер его не шлёт, потому что это и есть base, а не отдельная корзина.
    const series = [{ share: 0, sessions: curve.base }, ...curve.points];

    const x = (share: number) =>
      padLeft + share * (VIEW_W - padLeft - PAD_RIGHT);
    const y = (sessions: number) =>
      BOTTOM - (sessions / curve.base) * (BOTTOM - TOP);

    const dots = series.map((point) => ({
      ...point,
      x: x(point.share),
      y: y(point.sessions),
      label: pointLabel(point.share),
    }));

    const line = dots.map((d, i) => `${i ? "L" : "M"}${d.x},${d.y}`).join("");

    // Самый крутой участок — тот, где теряют больше всего людей, а не тот, где
    // круче наклон: на неравномерной сетке (четверти против десятых долей)
    // наклон зависит от ширины шага, а потеря — нет.
    let steepest = 1;
    for (let i = 2; i < dots.length; i += 1) {
      const lost = dots[i - 1].sessions - dots[i].sessions;
      const worst = dots[steepest - 1].sessions - dots[steepest].sessions;
      if (lost > worst) steepest = i;
    }
    const from = dots[steepest - 1];
    const to = dots[steepest];
    const lost = from.sessions - to.sessions;

    // Подписи оси: все точки, когда их четыре, и через одну, когда десять —
    // десять подписей в колонке карточки налезают друг на друга.
    const ticks = dots.filter(
      (_, i) => dots.length <= 5 || i === 0 || i === dots.length - 1 || i % 2 === 0,
    );

    return { dots, line, from, to, lost, ticks };
  }, [curve, padLeft]);

  if (!chart) return null;

  const { dots, line, from, to, lost, ticks } = chart;
  const last = dots[dots.length - 1];

  return (
    <div className="mt-5">
      <p className="mb-3 text-xs font-bold uppercase tracking-[0.05em] text-neutral-text-secondary">
        {num(curve.base)} {baseLabel}
      </p>

      <svg
        viewBox={`0 0 ${VIEW_W} ${viewH}`}
        className="block h-auto w-full"
        role="img"
        aria-label={`Кривая удержания: до конца дошли ${num(last.sessions)} из ${num(curve.base)}`}
      >
        <defs>
          <linearGradient id="retention-fade" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#137fec" stopOpacity="0.18" />
            <stop offset="1" stopColor="#137fec" stopOpacity="0" />
          </linearGradient>
        </defs>

        {[0, 0.25, 0.5, 0.75, 1].map((level) => {
          const lineY = BOTTOM - level * (BOTTOM - TOP);
          return (
            <g key={level}>
              <line
                x1={padLeft}
                y1={lineY}
                x2={VIEW_W - PAD_RIGHT}
                y2={lineY}
                stroke={level === 0 ? "#dbe0e6" : "#f0f2f4"}
                strokeWidth="1"
              />
              <text
                x={padLeft - 8}
                y={lineY + (phone ? 7 : 3.5)}
                textAnchor="end"
                fontSize={phone ? AXIS_FONT_PHONE : 9}
                fill="#9aa7b4"
              >
                {Math.round(level * 100)}%
              </text>
            </g>
          );
        })}

        <path d={`${line}L${last.x},${BOTTOM}L${padLeft},${BOTTOM}Z`} fill="url(#retention-fade)" />
        <path
          d={line}
          fill="none"
          stroke="#137fec"
          strokeWidth="2.5"
          strokeLinejoin="round"
          strokeLinecap="round"
        />

        {/* Самый крутой участок — той же оранжевой краской, что узкое место
            воронки. Что она значит, сказано словами под графиком, и только
            когда участок вообще есть: легенда к цвету, которого не видно, шум. */}
        {lost > 0 ? (
          <path
            d={`M${from.x},${from.y}L${to.x},${to.y}`}
            fill="none"
            stroke="#e5a13b"
            strokeWidth="3.5"
            strokeLinecap="round"
          />
        ) : null}

        {dots.map((dot) => (
          <circle
            key={dot.share}
            cx={dot.x}
            cy={dot.y}
            r="3.5"
            fill="#ffffff"
            stroke="#137fec"
            strokeWidth="2"
          />
        ))}

        {phone
          ? null
          : ticks.map((tick) => (
              <text
                key={tick.share}
                x={tick.x}
                y={VIEW_H - 22}
                textAnchor="middle"
                fontSize="10"
                fill="#617589"
              >
                {tick.label}
              </text>
            ))}
        {phone
          ? null
          : ticks.map((tick) => (
              <text
                key={`v-${tick.share}`}
                x={tick.x}
                y={VIEW_H - 8}
                textAnchor="middle"
                fontSize="10"
                fontWeight="700"
                fill="#111418"
              >
                {num(tick.sessions)}
              </text>
            ))}
      </svg>

      {phone ? (
        // Та же ось, что в SVG: поля повторяют его отступы в процентах, и
        // подпись встаёт ровно под своей точкой. Крайние прижаты к краям, а не
        // центрированы, чтобы не вылезать за карточку.
        <div
          className="relative mt-1 h-12"
          style={{
            marginLeft: `${(padLeft / VIEW_W) * 100}%`,
            marginRight: `${(PAD_RIGHT / VIEW_W) * 100}%`,
          }}
        >
          {ticks.map((tick, i) => {
            const edge =
              i === 0
                ? "text-left"
                : i === ticks.length - 1
                  ? "-translate-x-full text-right"
                  : "-translate-x-1/2 text-center";
            return (
              <div
                key={tick.share}
                className={`absolute top-0 w-[24%] leading-tight ${edge}`}
                style={{ left: `${tick.share * 100}%` }}
              >
                <p className="text-[11px] text-neutral-text-secondary">{tick.label}</p>
                <p className="text-xs font-bold tabular-nums text-neutral-text">
                  {num(tick.sessions)}
                </p>
              </div>
            );
          })}
        </div>
      ) : null}

      {lost > 0 ? (
        <p className="mt-4 rounded-lg bg-[#fdf3ea] px-3.5 py-3 text-[13px] leading-relaxed text-[#7c3d0b]">
          Больше всего уходит между отметками «{from.label.toLowerCase()}» и «
          {to.label.toLowerCase()}»: {num(lost)} {audience} из {num(from.sessions)}.
        </p>
      ) : null}

      <p className="mt-3 text-[12.5px] leading-relaxed text-neutral-text-secondary">
        Числа накопительные: точка «половина» считает всех, кто дошёл до середины
        и дальше. Промежуточных значений между точками нет, поэтому линия ломаная.
        До конца дошли {num(last.sessions)} из {num(curve.base)}, это{" "}
        {pct(last.sessions / curve.base)}.
      </p>
    </div>
  );
}
