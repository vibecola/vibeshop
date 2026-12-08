"use client";

import { useEffect, useRef, useState } from "react";

import { motionMs } from "@/lib/motion";

import { DRAG_SLOP, HOLD_MS } from "./useHoldDrag";

/**
 * Жест нижней панели: удержание приподнимает её, ведение пальцем переключает
 * вкладки, как у панели вкладок в iOS.
 *
 * Три состояния, и у каждого своё событие:
 *
 * - **нажатие** — палец лёг и ушёл раньше `HOLD_MS`, не сдвинувшись дальше
 *   `DRAG_SLOP`. Это обычный тап по ссылке, хук в него не вмешивается: клик
 *   доходит до `NavLink`, и переход делает он;
 * - **подъём** — палец задержался на `HOLD_MS` ИЛИ сдвинулся дальше порога.
 *   Второе обязательно: тот, кто сразу повёл пальцем, уже сказал, чего хочет,
 *   и ждать от него ещё четверть секунды значит не заметить намерение. Панель
 *   растёт (`data-lift` на ряду), пузырёк отрывается от вкладки и идёт за
 *   пальцем;
 * - **отпускание** — вкладка под пальцем становится текущей. Не раньше:
 *   переключать страницу на ходу здесь нельзя, панель живёт внутри страницы
 *   и переход снял бы её вместе с жестом (см. `lastIndex` в `BottomNav`).
 *
 * Числа порога и удержания берутся у `useHoldDrag`, а не заводятся свои:
 * это тот же «взять и повести», что у переноса фотографий, и палец обязан
 * чувствовать их одинаково на всех экранах кабинета.
 *
 * Вибрации на жесте нет, хотя у переноса фотографий она есть. Здесь стояли
 * `grab` на подъёме и `tick` на каждой пересечённой вкладке, и на телефоне
 * это читалось дребезгом под пальцем: жест ведут непрерывно, а такт приходил
 * на каждой колонке. Нижняя панель к тому же прямо названа в «Куда вибрацию
 * не ставят» (`notes/haptics.md`): её нажимают чаще всего на сайте.
 *
 * Пузырёк идёт за пальцем не в лоб, а с отставанием: каждый кадр он проходит
 * часть пути до пальца (`FOLLOW`), и от своей скорости растягивается по ходу
 * движения (`STRETCH_GAIN`). Это и есть «жидкость»: на месте он круглый, в
 * броске вытягивается каплей и, догнав палец, снова собирается. Положение и
 * растяжение пишутся прямо в `style.transform` из кадра, переходы на это
 * время заглушены атрибутом `data-drag` — через состояние React это не
 * сделать, transform обязан меняться в том же кадре, что и палец.
 *
 * События слушаются на окне, а не на ряду, и захвата указателя нет
 * намеренно. Захват переадресует и `click`: он ушёл бы на ряд, а не на
 * ссылку, и обычный тап перестал бы переходить. У касаний захват и так
 * неявный (цель `pointerdown` держит указатель до конца), у мыши окно ловит
 * уход за пределы ряда. Клик после подъёма гасится отдельно
 * (`onClickCapture`): переход уже сделан отсюда, второй от ссылки увёл бы
 * не туда, куда отпустили.
 */

/** Какую часть пути до пальца пузырёк проходит за кадр. */
const FOLLOW = 0.42;
/** Растяжение на каждый px/кадр скорости пузырька. */
const STRETCH_GAIN = 0.02;
/** Потолок растяжения: дальше капля читается как ошибка, а не как движение. */
const STRETCH_MAX = 0.22;

type Options = {
  /** Ряд вкладок: от его ширины считаются колонки. */
  rowRef: React.RefObject<HTMLElement | null>;
  /** Колонка пузырька: ей положение. */
  slotRef: React.RefObject<HTMLElement | null>;
  /** Сам пузырёк: ему растяжение. */
  lensRef: React.RefObject<HTMLElement | null>;
  count: number;
  activeIndex: number;
  /** Пока ящик «Ещё» открыт, жеста нет: подсветка у ящика. */
  enabled: boolean;
  /** Отпустили над другой вкладкой. */
  onPick: (index: number) => void;
};

export type TabScrubHandlers = {
  onClickCapture: (event: React.MouseEvent<HTMLElement>) => void;
  onContextMenu: (event: React.MouseEvent<HTMLElement>) => void;
};

type Session = {
  pointerId: number;
  startX: number;
  startY: number;
  /** Левый край и ширина ряда на момент касания: за жест они не меняются. */
  left: number;
  width: number;
  lifted: boolean;
  timer: number;
  raf: number;
  /** Куда палец, куда пузырёк, и с какой скоростью он туда идёт. */
  targetX: number;
  x: number;
  stretch: number;
  hover: number;
};

export function useTabScrub({
  rowRef,
  slotRef,
  lensRef,
  count,
  activeIndex,
  enabled,
  onPick,
}: Options): { handlers: TabScrubHandlers; lifted: boolean; hover: number } {
  const [lifted, setLifted] = useState(false);
  const [hover, setHover] = useState(-1);
  const session = useRef<Session | null>(null);
  const suppressClick = useRef(false);
  const settleTimer = useRef(0);

  // Обработчики висят на окне на время жеста и обязаны видеть свежие пропы,
  // не пересоздаваясь: иначе смена `activeIndex` посреди жеста меняла бы
  // слушателей под пальцем.
  const latest = useRef({ count, activeIndex, enabled, onPick });
  latest.current = { count, activeIndex, enabled, onPick };

  useEffect(() => {
    function columnAt(s: Session, clientX: number) {
      const col = s.width / latest.current.count;
      const x = Math.min(Math.max(clientX - s.left, 0), s.width - 0.01);
      return Math.floor(x / col);
    }

    function tick() {
      const s = session.current;
      const slot = slotRef.current;
      const lens = lensRef.current;
      if (!s || !s.lifted || !slot || !lens) return;
      const before = s.x;
      s.x += (s.targetX - s.x) * FOLLOW;
      // Растяжение — от скорости самого пузырька, а не пальца: палец может
      // прыгнуть, пузырёк догоняет его плавно и тянется ровно настолько,
      // насколько быстро идёт.
      s.stretch = Math.min(Math.abs(s.x - before) * STRETCH_GAIN, STRETCH_MAX);
      slot.style.transform = `translateX(${s.x}px)`;
      lens.style.transform = `scale(${1 + s.stretch}, ${1 - s.stretch * 0.45})`;
      s.raf = requestAnimationFrame(tick);
    }

    function lift(clientX: number) {
      const s = session.current;
      const slot = slotRef.current;
      if (!s || s.lifted || !slot) return;
      window.clearTimeout(s.timer);
      s.timer = 0;
      s.lifted = true;
      suppressClick.current = true;
      window.clearTimeout(settleTimer.current);

      const col = s.width / latest.current.count;
      // Пузырёк стартует со своей вкладки, а не из-под пальца: так видно,
      // что он оторвался и пошёл, а не появился.
      s.x = Math.max(latest.current.activeIndex, 0) * col;
      s.hover = columnAt(s, clientX);
      s.targetX = Math.min(Math.max(clientX - s.left - col / 2, 0), s.width - col);
      slot.setAttribute("data-drag", "");
      slot.style.transform = `translateX(${s.x}px)`;

      setLifted(true);
      setHover(s.hover);
      s.raf = requestAnimationFrame(tick);
    }

    function onMove(event: PointerEvent) {
      const s = session.current;
      if (!s || event.pointerId !== s.pointerId) return;
      if (!s.lifted) {
        const moved =
          Math.abs(event.clientX - s.startX) > DRAG_SLOP ||
          Math.abs(event.clientY - s.startY) > DRAG_SLOP;
        if (moved) lift(event.clientX);
        return;
      }
      event.preventDefault();
      const col = s.width / latest.current.count;
      s.targetX = Math.min(Math.max(event.clientX - s.left - col / 2, 0), s.width - col);
      const next = columnAt(s, event.clientX);
      if (next !== s.hover) {
        s.hover = next;
        setHover(next);
      }
    }

    function finish(event: PointerEvent, dropped: boolean) {
      const s = session.current;
      if (!s || event.pointerId !== s.pointerId) return;
      detach();
      session.current = null;
      window.clearTimeout(s.timer);
      cancelAnimationFrame(s.raf);
      if (!s.lifted) return; // это было нажатие, клик дойдёт до ссылки сам

      const slot = slotRef.current;
      const lens = lensRef.current;
      const { activeIndex: active, count: n, onPick: pick } = latest.current;
      const picked = dropped ? s.hover : active;
      const col = s.width / n;

      setLifted(false);
      setHover(-1);
      if (slot) {
        // Атрибут снимается и новое положение ставится в одном обороте: стиль
        // пересчитается один раз, и переход пойдёт от последнего кадра жеста
        // к колонке, на которой отпустили. Инлайновый `px` остаётся до конца
        // перехода нарочно: если отпустили над другой вкладкой, страница
        // сейчас сменится, и первый кадр новой панели нарисуется по
        // `lastIndex`, то есть под той же колонкой.
        slot.removeAttribute("data-drag");
        slot.style.transform = `translateX(${Math.max(picked, 0) * col}px)`;
      }
      if (lens) lens.style.transform = "";

      if (picked !== active) {
        pick(picked);
        return;
      }
      // Остались на месте: доехав, пузырёк возвращается под правило CSS, где
      // положение задано в процентах и переживёт поворот экрана.
      settleTimer.current = window.setTimeout(() => {
        if (slotRef.current) slotRef.current.style.transform = "";
      }, motionMs("slow") + 60);
    }

    const onUp = (event: PointerEvent) => finish(event, true);
    const onCancel = (event: PointerEvent) => finish(event, false);

    function attach() {
      window.addEventListener("pointermove", onMove, { passive: false });
      window.addEventListener("pointerup", onUp);
      window.addEventListener("pointercancel", onCancel);
    }
    function detach() {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onCancel);
    }

    const row = rowRef.current;
    if (!row) return;

    function onDown(event: PointerEvent) {
      if (!latest.current.enabled) return;
      if (event.pointerType === "mouse" && event.button !== 0) return;
      if (session.current) return;
      const rect = row!.getBoundingClientRect();
      suppressClick.current = false;
      session.current = {
        pointerId: event.pointerId,
        startX: event.clientX,
        startY: event.clientY,
        left: rect.left,
        width: rect.width,
        lifted: false,
        timer: window.setTimeout(() => lift(event.clientX), HOLD_MS),
        raf: 0,
        targetX: 0,
        x: 0,
        stretch: 0,
        hover: -1,
      };
      attach();
    }

    row.addEventListener("pointerdown", onDown);
    return () => {
      row.removeEventListener("pointerdown", onDown);
      const s = session.current;
      if (s) {
        detach();
        window.clearTimeout(s.timer);
        cancelAnimationFrame(s.raf);
        session.current = null;
      }
      window.clearTimeout(settleTimer.current);
    };
  }, [rowRef, slotRef, lensRef]);

  // Само нажатие слушается нативно, в эффекте выше: слушатели окна обязаны
  // сниматься тем же замыканием, что их ставило. Здесь только то, что удобно
  // повесить через React.
  const handlers: TabScrubHandlers = {
    onClickCapture: (event) => {
      if (!suppressClick.current) return;
      suppressClick.current = false;
      event.preventDefault();
      event.stopPropagation();
    },
    // Удержание — наш жест, а не повод показать меню ссылки (Android; на iOS
    // то же делает `-webkit-touch-callout: none` в CSS).
    onContextMenu: (event) => event.preventDefault(),
  };

  return { handlers, lifted, hover };
}
