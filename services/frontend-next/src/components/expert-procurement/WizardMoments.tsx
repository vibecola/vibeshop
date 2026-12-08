"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import { Icon } from "@/components/icons";
import { plural } from "@/lib/format";
import { motionMs, prefersReducedMotion } from "@/lib/motion";
import type { DraftRequest } from "@/lib/procurement-logic";

import { requestBadgeTone } from "./ui";

/**
 * Два движения мастера нового проекта из макета (CreateFlow, шаги 1.5 и 3), которые
 * при переносе в код потерялись: «нейросеть читает описание» и «заявки отправлены».
 *
 * Разбор на сервере — один запрос, а не поток по товару, поэтому показ честный: пока ждём,
 * по тексту проходит полоса и сменяются этапы; когда ответ пришёл, карточки и слова описания
 * загораются по одной, примерно за две секунды на весь список. Просьба «меньше движения»
 * этот проход пропускает: экран сразу уходит на проверку.
 */

/** Сколько длится показ ответа целиком, как бы ни был длинен список. */
const REVEAL_TOTAL_MS = 2_200;
/** Пауза на последнем кадре: глаз успевает увидеть разобранное целиком. */
const REVEAL_HOLD_MS = 450;
/** Смена подписи, пока ждём ответа. */
const STATUS_EVERY_MS = 1_600;

const WAITING_STATUS = [
  "Ищем отдельные товары и их детали",
  "Подбираем категории каталога",
  "Считаем компании, которые это продают",
];

/** Ключ сравнения слов: регистр, ё/е и окончания не различаются. */
function stem(word: string): string {
  return word.toLowerCase().replace(/ё/g, "е").slice(0, 5);
}

type Piece = { text: string; owner: number };

/**
 * Описание, разрезанное на слова с «хозяином» — заявкой, в которую слово ушло. Нейросеть
 * переписывает текст, поэтому сопоставление по корню (первые пять букв), а не по
 * подстроке: «серый угловой диван в гостиную» и «Угловой диван, серый» найдут друг друга.
 * Короткие слова (предлоги, «до», «и») не красятся вовсе.
 */
export function highlightPieces(source: string, drafts: DraftRequest[]): Piece[] {
  const owners = drafts.map((draft) => new Set(draft.text.split(/[^\p{L}\d]+/u).filter((w) => w.length >= 4).map(stem)));
  return source.split(/([\p{L}\d]+)/u).map((part) => {
    if (part.length < 4 || !/[\p{L}\d]/u.test(part)) return { text: part, owner: -1 };
    const key = stem(part);
    return { text: part, owner: owners.findIndex((set) => set.has(key)) };
  });
}

export function ParseProgress({
  source,
  result,
  onDone,
}: {
  source: string;
  /** `null` — ответа ещё нет; пришёл — начинается показ. */
  result: DraftRequest[] | null;
  onDone: () => void;
}) {
  const [tick, setTick] = useState(0);
  const [status, setStatus] = useState(0);
  const doneRef = useRef(onDone);
  doneRef.current = onDone;

  // Пока ждём: подпись меняется по кругу, последняя держится.
  useEffect(() => {
    if (result) return;
    const timer = window.setInterval(
      () => setStatus((value) => Math.min(value + 1, WAITING_STATUS.length - 1)),
      STATUS_EVERY_MS,
    );
    return () => window.clearInterval(timer);
  }, [result]);

  // Ответ пришёл: заявки загораются по одной, потом короткая пауза и переход к проверке.
  useEffect(() => {
    if (!result) return;
    if (prefersReducedMotion() || result.length === 0) {
      doneRef.current();
      return;
    }
    const step = Math.max(motionMs("fast"), Math.min(REVEAL_TOTAL_MS / result.length, motionMs("drift")));
    let shown = 0;
    let hold = 0;
    const timer = window.setInterval(() => {
      shown += 1;
      setTick(shown);
      if (shown >= result.length) {
        window.clearInterval(timer);
        hold = window.setTimeout(() => doneRef.current(), REVEAL_HOLD_MS);
      }
    }, step);
    return () => {
      window.clearInterval(timer);
      window.clearTimeout(hold);
    };
  }, [result]);

  const pieces = useMemo(() => (result ? highlightPieces(source, result) : null), [source, result]);
  const slots = result ?? [null, null];
  const statusText = !result
    ? WAITING_STATUS[status]
    : tick < result.length
      ? `Нашли ${plural(result.length, "товар", "товара", "товаров")}: раскладываем по заявкам`
      : "Готово, проверьте заявки";

  return (
    <div
      role="status"
      aria-live="polite"
      className="min-w-0 rounded-[24px] border border-[#E4E7EC] bg-white p-6 shadow-[0_12px_32px_rgba(16,24,40,0.06)] sm:p-9"
    >
      <div className="flex items-center gap-4">
        <span className="ai-tile flex size-12 shrink-0 items-center justify-center rounded-[16px] bg-[#0B63E5] text-white shadow-[0_8px_20px_rgba(11,99,229,0.28)]">
          <Icon name="star_shine" className="text-2xl" />
        </span>
        <div className="min-w-0">
          <p className="text-lg font-extrabold text-[#14171F] sm:text-xl">Читаем ваше описание…</p>
          {/* key: новая подпись въезжает, а не подменяется на месте. */}
          <p
            key={statusText}
            className="mt-0.5 text-xs text-[#4B5563] transition-[opacity,translate] duration-base ease-settle starting:translate-y-1 starting:opacity-0 sm:text-sm"
          >
            {statusText}
          </p>
        </div>
      </div>

      <div className="relative mt-5 overflow-hidden rounded-[16px] border border-[#DCE7F7] bg-[#F7FAFE] p-3.5 text-sm sm:p-4">
        {tick < slots.length || !result ? (
          <span
            aria-hidden
            className="ai-scan pointer-events-none absolute inset-y-0 left-0 w-[30%] bg-[linear-gradient(90deg,rgb(11_99_229/0),rgb(11_99_229/0.09),rgb(11_99_229/0))]"
          />
        ) : null}
        <p className="mb-1 text-xs font-bold text-[#0B4FB8]">Ваше описание</p>
        <p className="relative whitespace-pre-line leading-relaxed text-[#374151] sm:text-[15px]">
          {pieces
            ? pieces.map((piece, index) =>
                piece.owner >= 0 ? (
                  <span
                    key={index}
                    className={`-mx-0.5 rounded-[5px] px-0.5 transition-[background-color,color] duration-base ease-out ${
                      piece.owner < tick ? requestBadgeTone(piece.owner) : "bg-transparent"
                    }`}
                  >
                    {piece.text}
                  </span>
                ) : (
                  <span key={index}>{piece.text}</span>
                ),
              )
            : source}
        </p>
      </div>

      <ul className="m-0 mt-5 grid list-none gap-3 p-0 sm:grid-cols-2">
        {slots.map((draft, index) =>
          draft && index < tick ? (
            <li
              key={draft.key}
              className="flex min-w-0 flex-col gap-2 rounded-[16px] border border-[#E4E7EC] bg-white p-4 transition-[opacity,translate] duration-base ease-settle starting:translate-y-2 starting:opacity-0"
            >
              <span
                className={`w-fit max-w-full truncate rounded-lg px-2.5 py-1 text-xs font-extrabold ${requestBadgeTone(index)}`}
              >
                {draft.categoryName ?? "Категорию выберете дальше"}
              </span>
              <span className="text-[15px] font-bold leading-snug text-[#14171F] [overflow-wrap:anywhere]">
                {draft.text}
              </span>
              <span className="text-xs font-semibold text-[#17733A]">
                {draft.companiesCount
                  ? `Увидят ${plural(draft.companiesCount, "компания", "компании", "компаний")}`
                  : "Компании подберём после выбора категории"}
              </span>
            </li>
          ) : (
            <li
              key={draft?.key ?? `wait-${index}`}
              aria-hidden
              className="space-y-3 rounded-[16px] border border-[#E4E7EC] bg-[#FBFCFE] p-4 motion-safe:animate-pulse"
            >
              <div className="h-6 w-28 rounded-lg bg-[#E9EDF3]" />
              <div className="h-10 w-full rounded-xl bg-[#EEF2F7]" />
              <div className="h-4 w-36 rounded-full bg-[#E9EDF3]" />
            </li>
          ),
        )}
      </ul>
    </div>
  );
}

/**
 * «Заявки отправлены»: круг и галочка рисуются, ниже по одной въезжают отправленные заявки
 * с числом компаний, которые их увидят. Раньше мастер показывал тост и сразу уводил в проект,
 * и момент отправки проходил незамеченным.
 */
/** Строк в списке отправленного: длинный список уводил кнопки за край экрана. */
const SENT_SHOWN = 5;

export function SentScreen({
  drafts,
  reach,
  onOpen,
  onAgain,
}: {
  drafts: DraftRequest[];
  /**
   * Разных компаний, которые видят проект (`companies_count` из ответа сервера). Не сумма по
   * заявкам: продавец торшеров попадал бы в неё по разу на каждый торшер.
   */
  reach: number | null;
  onOpen: () => void;
  onAgain: () => void;
}) {
  const shown = drafts.slice(0, SENT_SHOWN);
  const rest = drafts.length - shown.length;

  return (
    <section
      aria-labelledby="sent-heading"
      className="mx-auto mt-2 flex w-full max-w-[640px] flex-col items-center gap-5 rounded-[28px] border border-[#E4E7EC] bg-white p-6 text-center shadow-[0_1px_2px_rgba(16,24,40,0.04),0_20px_48px_rgba(16,24,40,0.08)] transition-[opacity,translate] duration-slow ease-settle starting:translate-y-3 starting:opacity-0 sm:p-10"
    >
      <svg width="88" height="88" viewBox="0 0 56 56" role="img" aria-label="Отправлено">
        <circle cx="28" cy="28" r="25" fill="#E1F5E6" />
        <circle
          className="draw-ring"
          pathLength={1}
          cx="28"
          cy="28"
          r="25"
          fill="none"
          stroke="#22A04B"
          strokeWidth="2.5"
          transform="rotate(-90 28 28)"
        />
        <path
          className="draw-tick"
          pathLength={1}
          d="M17 28.5l7 7 15-15"
          fill="none"
          stroke="#17733A"
          strokeWidth="3.5"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>

      <div className="flex flex-col gap-2">
        <h1 id="sent-heading" className="text-[26px] font-extrabold tracking-[-0.02em] text-[#14171F] sm:text-[30px]">
          Заявки отправлены
        </h1>
        <p className="text-[15px] leading-relaxed text-[#4B5563]">
          {reach
            ? `Их уже видят ${plural(reach, "компания", "компании", "компаний")}.`
            : "Компании увидят их, как только появятся в категориях."}{" "}
          Сообщим, когда придут первые предложения и вопросы.
        </p>
      </div>

      <ul className="m-0 flex w-full list-none flex-col gap-2 p-0 text-left">
        {shown.map((draft, index) => (
          <li
            key={draft.key}
            // Лесенка из шкалы: каждая следующая строка на `fast` позже, после рисунка галочки.
            style={{ transitionDelay: `calc(var(--duration-slow) + var(--duration-fast) * ${index})` }}
            className="flex items-center gap-3 rounded-[14px] bg-[#F7F9FC] px-3.5 py-3 transition-[opacity,translate] duration-base ease-settle starting:translate-y-2 starting:opacity-0"
          >
            <span
              className={`flex size-7 shrink-0 items-center justify-center rounded-full text-xs font-extrabold ${requestBadgeTone(index)}`}
            >
              <Icon name="check" className="text-sm" />
            </span>
            <span className="min-w-0 flex-1 truncate text-sm font-semibold text-[#14171F]">{draft.text}</span>
            {draft.companiesCount ? (
              <span className="shrink-0 text-xs font-semibold text-[#17733A]">
                {plural(draft.companiesCount, "компания", "компании", "компаний")}
              </span>
            ) : null}
          </li>
        ))}
        {rest > 0 ? (
          <li
            style={{ transitionDelay: `calc(var(--duration-slow) + var(--duration-fast) * ${shown.length})` }}
            className="px-3.5 pt-1 text-sm text-[#4B5563] transition-[opacity,translate] duration-base ease-settle starting:translate-y-2 starting:opacity-0"
          >
            и ещё {plural(rest, "заявка", "заявки", "заявок")}, все они в проекте
          </li>
        ) : null}
      </ul>

      <div className="flex w-full flex-col gap-2 sm:w-auto sm:flex-row">
        <button
          type="button"
          onClick={onOpen}
          data-autofocus
          className="inline-flex min-h-12 items-center justify-center gap-2 rounded-[14px] bg-[#0B63E5] px-5 text-[15px] font-bold text-white shadow-[0_8px_20px_rgba(11,99,229,0.25)] transition-[scale,background-color] duration-fast ease-out hover:bg-[#0956C9] active:scale-[0.97]"
        >
          Открыть проект
        </button>
        <button
          type="button"
          onClick={onAgain}
          className="inline-flex min-h-12 items-center justify-center rounded-[14px] border border-[#DCE3EE] bg-white px-5 text-[15px] font-bold text-[#14171F] transition-[scale,background-color] duration-fast ease-out hover:bg-[#EEF1F5] active:scale-[0.97]"
        >
          Создать ещё один
        </button>
      </div>
    </section>
  );
}
