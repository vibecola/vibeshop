"use client";

import { useEffect, useId, useRef, useState } from "react";

import { TONE_COLOR } from "@/components/admin/QualityBadge";
import { Icon } from "@/components/icons";
import { DASH, formatMoscow, num, plural } from "@/lib/format";
import { fetchProductQuality, type ProductQuality } from "@/lib/admin-catalog-overview";
import {
  QUALITY_PART_LABELS,
  QUALITY_TONE_LABELS,
  qualityReason,
  qualityTone,
} from "@/lib/admin-catalog-overview-logic";

/**
 * Заполненность карточки глазами модератора: балл, средний по категории, из
 * чего балл сложился и почему у каждой составляющей столько очков.
 *
 * Показывается только там, где область товара знает ручку балла, то есть в
 * админке. Максимумы и очки приезжают с сервера: второй копии весов здесь нет.
 *
 * Балла два. Сохранённый берёт лента, он пишется после правки и раз в сутки.
 * Текущий сервер считает той же формулой по карточке, как она лежит сейчас.
 * Разошлись они — карточка говорит об этом прямо: иначе, отлаживая формулу на
 * живом товаре, легко принять отставший балл за ошибку весов.
 *
 * Шапка стоит на месте с первого кадра: пока балл едет, кольцо крутится, а
 * строки под заголовком держат место скелетом. Раньше на месте всей карточки
 * пульсировал пустой прямоугольник, и готовая карточка выпрыгивала другой
 * высоты. Разбор по составляющим по умолчанию свёрнут: модератору обычно
 * хватает балла, а список толкал форму вниз на полэкрана. Предупреждение об
 * отставшем балле в свёрток не прячется: оно про число в шапке.
 *
 * После сохранения карточка перечитывается с задержкой в полторы секунды:
 * сервер пересчитывает балл фоном после ответа, и немедленный запрос вернул бы
 * старое число, которое выглядело бы как «правка ничего не дала».
 */

const REFRESH_DELAY_MS = 1500;
const RING = 44;
const RING_RADIUS = 18;
const CIRCUMFERENCE = 2 * Math.PI * RING_RADIUS;

type State = "loading" | "ready" | "error";

/** Очки с дробью до десятых: текст считается по кривой, и 14,7 не то же, что 15. */
const points = (value: number) => num(Math.round(value * 10) / 10);
const same = (a: number, b: number) => Math.abs(a - b) < 0.05;

export function ProductQualityCard({ endpoint, refreshKey }: { endpoint: string; refreshKey: number }) {
  const [data, setData] = useState<ProductQuality | null>(null);
  const [state, setState] = useState<State>("loading");
  const [expanded, setExpanded] = useState(false);
  const requestId = useRef(0);
  const detailsId = useId();

  useEffect(() => {
    const id = ++requestId.current;
    const timer = setTimeout(
      () => {
        fetchProductQuality(endpoint)
          .then((result) => {
            if (id !== requestId.current) return;
            setData(result);
            setState("ready");
          })
          .catch(() => {
            if (id === requestId.current) setState("error");
          });
      },
      refreshKey > 0 ? REFRESH_DELAY_MS : 0,
    );
    return () => clearTimeout(timer);
  }, [endpoint, refreshKey]);

  // Ошибка не заслоняет форму: карточка — справка модератору, не часть правки.
  if (state === "error") return null;

  return (
    <section className="rounded-xl border border-gray-100 bg-white shadow-sm">
      {data ? (
        <Loaded data={data} expanded={expanded} detailsId={detailsId} onToggle={() => setExpanded((v) => !v)} />
      ) : (
        <div className="flex items-center gap-4 p-4" aria-busy>
          <Ring loading />
          <div className="min-w-0 flex-1">
            <p className="text-sm font-bold text-neutral-text">Заполненность карточки</p>
            {/* Высоты строк те же, что у готовых: `text-lg` балла и `text-xs`
                средней по категории. Иначе шапка дёрнется на приезде. */}
            <div className="flex h-7 items-center">
              <div className="h-5 w-32 animate-pulse rounded bg-gray-100" />
            </div>
            <div className="flex h-4 items-center">
              <div className="h-3 w-56 max-w-full animate-pulse rounded bg-gray-100" />
            </div>
          </div>
        </div>
      )}
    </section>
  );
}

/**
 * Одно кольцо на оба состояния: пока балл едет, крутится серая четверть, потом
 * та же дуга дотягивается до балла и берёт его цвет.
 */
function Ring({ loading = false, score = null }: { loading?: boolean; score?: number | null }) {
  const tone = qualityTone(score);
  const filled = score === null ? 0 : (score / 100) * CIRCUMFERENCE;
  return (
    <svg
      viewBox={`0 0 ${RING} ${RING}`}
      width={56}
      height={56}
      className={`shrink-0 ${loading ? "animate-spin" : ""}`}
      aria-hidden
    >
      <circle cx={RING / 2} cy={RING / 2} r={RING_RADIUS} fill="none" stroke="#f0f2f4" strokeWidth={5} />
      {loading || tone ? (
        <circle
          cx={RING / 2}
          cy={RING / 2}
          r={RING_RADIUS}
          fill="none"
          stroke={tone && !loading ? TONE_COLOR[tone] : "#c3cbd3"}
          strokeWidth={5}
          strokeLinecap="round"
          strokeDasharray={
            loading ? `${CIRCUMFERENCE / 4} ${CIRCUMFERENCE}` : `${filled} ${CIRCUMFERENCE - filled}`
          }
          transform={`rotate(-90 ${RING / 2} ${RING / 2})`}
        />
      ) : null}
    </svg>
  );
}

function Loaded({
  data,
  expanded,
  detailsId,
  onToggle,
}: {
  data: ProductQuality;
  expanded: boolean;
  detailsId: string;
  onToggle: () => void;
}) {
  // Сервер старее фронта текущего балла не шлёт: тогда причин нет, а балл есть.
  const current = data.current ?? null;
  const rated = data.score !== null;
  const tone = qualityTone(data.score);

  // У неоценённого товара разбирать нечего, кроме текущей карточки.
  const parts = rated ? data.breakdown : (current?.breakdown ?? []);
  const currentPoints = new Map((current?.breakdown ?? []).map((part) => [part.key, part.points]));
  const formulaChanged = rated && current !== null && data.version !== current.version;
  const staleScore =
    rated && current !== null && (formulaChanged || !same(data.score as number, current.score))
      ? current.score
      : null;

  return (
    <>
      {/* Внутри кнопки только фразовые теги: `<p>` в `<button>` не по
          правилам HTML, поэтому строки — блочные `<span>`. */}
      <button
        type="button"
        aria-expanded={expanded}
        aria-controls={detailsId}
        onClick={onToggle}
        className="flex w-full cursor-pointer items-center gap-4 rounded-xl p-4 text-left"
      >
        <Ring score={data.score} />
        <span className="block min-w-0 flex-1">
          <span className="block text-sm font-bold text-neutral-text">Заполненность карточки</span>
          {data.score === null ? (
            <span className="block text-sm text-neutral-text-secondary">
              Товар ещё не оценён.{" "}
              {current
                ? `По карточке сейчас выходит ${points(current.score)} из 100.`
                : "Балл считается раз в сутки и после сохранения."}
            </span>
          ) : (
            <span className="block text-sm text-neutral-text">
              <span className="text-lg font-bold">{points(data.score)}</span> из 100
              {tone ? <span className="text-neutral-text-secondary">. {QUALITY_TONE_LABELS[tone]}</span> : null}
            </span>
          )}
          {data.category ? (
            <span className="block text-xs text-neutral-text-secondary">
              {data.category.average === null
                ? `В «${data.category.name}» оценённых товаров нет.`
                : `В среднем по «${data.category.name}»: ${num(Math.round(data.category.average))}, это ${plural(
                    data.category.rated_products,
                    "товар",
                    "товара",
                    "товаров",
                  )}.`}
            </span>
          ) : null}
        </span>
        {/* Кривая та же, что у короба ниже: шеврон указывает на раскрытие и
            не должен его обгонять (разбор в analytics/MobileObjectList). */}
        <Icon
          name="keyboard_arrow_down"
          className={`shrink-0 text-[22px] text-[#9aa7b4] transition-transform duration-base ease-in-out ${
            expanded ? "rotate-180" : ""
          }`}
        />
      </button>

      {staleScore !== null ? (
        <div className="mx-4 mb-4 rounded-lg bg-amber-50 px-3 py-2 text-xs leading-snug text-amber-800">
          <p>
            Сохранённый балл отстал от карточки. Сейчас выходит {points(staleScore)}. Лента пока
            берёт сохранённый.
          </p>
          {formulaChanged ? (
            <p className="mt-1">
              Он посчитан формулой версии {data.version}, текущая версия {current?.version}.
            </p>
          ) : null}
        </div>
      ) : null}

      {/* Раскрытие строкой сетки `0fr` → `1fr` и с `inert` на закрытом, как в
          analytics/MobileObjectList: там же разобрано, почему не `max-height`. */}
      <div
        id={detailsId}
        className={`grid transition-[grid-template-rows] duration-base ease-in-out ${
          expanded ? "grid-rows-[1fr]" : "grid-rows-[0fr]"
        }`}
      >
        <div className="min-h-0 overflow-hidden">
          <div
            inert={!expanded}
            className={`px-4 pb-4 transition-opacity duration-fast ease-out ${
              expanded ? "opacity-100" : "opacity-0"
            }`}
          >
            {parts.length > 0 ? (
              <ul className="flex flex-col gap-3">
                {parts.map((part) => {
                  const words = QUALITY_PART_LABELS[part.key] ?? { label: part.key, hint: "" };
                  const live = currentPoints.get(part.key);
                  const moved = rated && live !== undefined && !same(live, part.points);
                  const reason = current ? qualityReason(part.key, current.facts) : "";
                  return (
                    <li key={part.key}>
                      <div className="flex items-baseline justify-between gap-3 text-sm">
                        <span className="text-neutral-text">{words.label}</span>
                        <span className="shrink-0 tabular-nums text-neutral-text-secondary">
                          {moved ? (
                            <span className="mr-2 text-xs text-amber-700">сейчас {points(live)}</span>
                          ) : null}
                          {points(part.points)} из {num(part.max)}
                        </span>
                      </div>
                      <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-[#f0f2f4]">
                        <div
                          className="h-full rounded-full bg-primary"
                          style={{ width: `${part.max > 0 ? (part.points / part.max) * 100 : 0}%` }}
                        />
                      </div>
                      {reason ? <p className="mt-1 text-xs text-neutral-text">{reason}</p> : null}
                      {part.points < part.max && words.hint ? (
                        <p className="mt-0.5 text-xs text-neutral-text-secondary">{words.hint}</p>
                      ) : null}
                    </li>
                  );
                })}
              </ul>
            ) : null}

            <p className="mt-3 text-xs text-gray-400">
              Посчитан: {data.updated_at ? formatMoscow(data.updated_at) : DASH}. Формула версии{" "}
              {data.version ?? current?.version ?? DASH}.
            </p>
          </div>
        </div>
      </div>
    </>
  );
}
