"use client";

import { useEffect, useRef } from "react";

import { motionMs } from "@/lib/motion";

/**
 * Утягивание шторки вниз пальцем.
 *
 * Вынесено из `BottomNav`, потому что таких шторок в кабинете стало две — ящик
 * «Ещё» и фильтры товаров, — а физика у них обязана быть одна: две копии этих
 * чисел разъедутся на первой же правке, и одна поверхность в одном
 * кабинете начнёт закрываться не так, как соседняя.
 *
 * Числа выбраны, а не взяты с потолка, и каждое отвечает за свой промах:
 *
 * - **порог 6px** — пока палец не сдвинулся, это нажатие по содержимому, а не
 *   перетаскивание. Без порога по шторке нельзя было бы просто ткнуть;
 * - **четверть высоты ИЛИ 0.5 px/ms** — короткий резкий смах это тоже
 *   «убрать», и требовать от него четверти высоты значит не заметить
 *   намерение, которое человек уже выразил;
 * - **доводка считается от скорости пальца**, а не константой: иначе шторка
 *   либо отстаёт от броска, либо убегает от медленного жеста.
 *
 * Жест односторонний: вверх шторка не сдвигается ни на пиксель (см. `advance`).
 *
 * Тянут шторку за две вещи, и читаются они по-разному. Ручка с шапкой —
 * pointer-событиями: там `touch-none`, и палец целиком наш. Прокручиваемое
 * тело (`scrollRef`) — touch-событиями: палец там сначала принадлежит
 * прокрутке, и pointer-жест браузер отменил бы на первом же её пикселе. Тело
 * отдаёт жест шторке, только когда выше листать уже нечего (`scrollTop` = 0)
 * и палец пошёл вниз, — как у системных шторок: дотянул список до начала,
 * тянешь дальше, и уходит уже сама шторка. Во всех остальных случаях жест
 * остаётся прокрутке, и мы в него не вмешиваемся.
 *
 * Положение во время жеста пишется прямо в `style.transform`, а переход на это
 * время глушится атрибутом `data-drag`. Через состояние React это не сделать:
 * `transform` обязан меняться в том же кадре, что и палец, а живой
 * CSS-переход в этот момент начинает его догонять.
 */

/**
 * Скорость по двум последним замерам, px/ms, вниз положительная.
 *
 * По всему жесту считать нельзя: важно, чем он закончился, а не как начался —
 * медленное начало и резкий бросок в конце это «убрать», а не «передумал».
 */
export function velocity(samples: { y: number; t: number }[]) {
  if (samples.length < 2) return 0;
  const a = samples[samples.length - 2];
  const b = samples[samples.length - 1];
  const dt = b.t - a.t;
  return dt > 0 ? (b.y - a.y) / dt : 0;
}

/** Доля высоты шторки, после которой отпускание закрывает, а не возвращает. */
const DISMISS_RATIO = 0.25;
/** Скорость (px/ms), закрывающая шторку независимо от пройденного расстояния. */
export const DISMISS_VELOCITY = 0.5;
/** Ниже этого сдвига жест ещё считается нажатием, а не перетаскиванием. */
export const DRAG_SLOP = 6;
/** Быстрее доводить нечего: движение короче этого читается как рывок. */
const SETTLE_MIN = 120;
/** Доводка, когда палец в момент отпускания уже стоял и скорости нет. */
const SETTLE_STILL = 260;

type Options = {
  /** Открыта ли шторка: закрытую тянуть нечего. */
  open: boolean;
  /** Закрыть. Вызывается один раз, когда жест признан «убрать». */
  onDismiss: () => void;
  /** Сама шторка: её `transform` и высота. */
  panelRef: React.RefObject<HTMLElement | null>;
  /** Затемнение под ней: гаснет вместе с уходом шторки. Не обязательно. */
  scrimRef?: React.RefObject<HTMLElement | null>;
  /**
   * Прокручиваемое тело шторки. Задано — шторку можно утянуть и за него,
   * когда оно стоит в самом начале. Не обязательно: шторке без прокрутки
   * хватает обработчиков на ней самой.
   */
  scrollRef?: React.RefObject<HTMLElement | null>;
};

/** Обработчики вешаются на ту часть шторки, за которую её тянут. */
export type SheetDragHandlers = {
  onPointerDown: (event: React.PointerEvent<HTMLElement>) => void;
  onPointerMove: (event: React.PointerEvent<HTMLElement>) => void;
  onPointerUp: () => void;
  onPointerCancel: () => void;
};

type Drag = {
  startX: number;
  startY: number;
  dy: number;
  height: number;
  tracking: boolean;
  dragging: boolean;
  samples: { y: number; t: number }[];
};

function begin(d: Drag, x: number, y: number, panel: HTMLElement) {
  d.startX = x;
  d.startY = y;
  d.dy = 0;
  d.height = panel.offsetHeight;
  d.tracking = true;
  d.dragging = false;
  d.samples = [{ y, t: performance.now() }];
}

/** Сдвинуть шторку за пальцем. Возвращает `true` в кадре, где жест начался. */
function advance(d: Drag, y: number, panel: HTMLElement, scrim: HTMLElement | null | undefined) {
  const raw = y - d.startY;
  let started = false;
  if (!d.dragging) {
    if (Math.abs(raw) < DRAG_SLOP) return false;
    d.dragging = true;
    started = true;
    // Атрибут, а не класс через state: переход обязан замолчать в этом же
    // кадре, иначе он начнёт догонять палец.
    panel.setAttribute("data-drag", "");
  }

  // Вверх шторка не идёт вовсе. Раньше тяга вверх шла с сопротивлением по
  // формуле Apple, и это была ошибка: открытая шторка приросла к нижнему
  // краю — у ящика «Ещё» к самой панели, — поэтому любое смещение вверх
  // открывало под ней просвет с чужим экраном. Резинка имеет смысл там, где
  // за краем ничего нет; здесь за краем стоит соседний элемент.
  d.dy = Math.max(0, raw);
  panel.style.transform = `translateY(${d.dy}px)`;
  if (scrim) scrim.style.opacity = String(Math.max(0, 1 - d.dy / d.height));
  d.samples.push({ y, t: performance.now() });
  if (d.samples.length > 4) d.samples.shift();
  return started;
}

function release(
  d: Drag,
  panel: HTMLElement,
  scrim: HTMLElement | null | undefined,
  onDismiss: () => void,
) {
  d.tracking = false;
  if (!d.dragging) return; // это было нажатие, а не жест
  d.dragging = false;
  panel.removeAttribute("data-drag");

  const v = velocity(d.samples);
  const clearScrim = () => {
    if (scrim) scrim.style.opacity = "";
  };

  if (d.dy > d.height * DISMISS_RATIO || v > DISMISS_VELOCITY) {
    const remaining = Math.max(0, d.height - d.dy);
    // Потолок доводки — `--duration-slow` из шкалы движения: дольше, чем
    // едет открывающаяся шторка, закрывающаяся ехать не должна. Пол и
    // значение для неподвижного пальца — числа этого жеста, из шкалы их не
    // возьмёшь: они отвечают не за ритм интерфейса, а за то, чтобы бросок
    // не выглядел рывком.
    const ms = Math.max(
      SETTLE_MIN,
      Math.min(motionMs("slow"), v > 0.1 ? remaining / v : SETTLE_STILL),
    );
    // В списке обязаны стоять оба свойства. Жест двигает шторку через
    // `transform`, а закрытое положение задаёт класс `translate-y-full`,
    // который в Tailwind v4 пишет в самостоятельное свойство `translate`
    // (в v3 он писал в `transform`, и одного имени хватало). Со списком из
    // одного `transform` доводка снимала бы смещение пальца плавно, а сам
    // уход вниз выполнялся мгновенно — то есть шторка просто исчезала бы.
    // Оба свойства с одной длительностью и кривой складываются в ровное
    // движение от места, где палец отпустили, до низа экрана.
    //
    // Кривая берётся переменной, а не значением: `var()` внутри
    // `transition` разрешён, и второй записи кривой в коде не появляется.
    // Просьбу «меньше движения» этот переход тоже переживёт правильно —
    // правило в `globals.css` бьёт инлайновый стиль через `!important` и
    // сводит доводку к мгновенной, оставляя сам жест как есть.
    const easing = `${ms}ms var(--ease-settle)`;
    panel.style.transition = `transform ${easing}, translate ${easing}`;
    panel.style.transform = "";
    clearScrim();
    onDismiss();
    window.setTimeout(() => {
      panel.style.transition = "";
    }, ms + 60);
    return;
  }

  panel.style.transform = "";
  clearScrim();
}

/**
 * Есть ли над пальцем что листать: само тело или вложенный в него список,
 * прокрученные не до начала. Тогда жест вниз — это прокрутка, а не «убрать».
 */
function scrolledAbove(target: EventTarget | null, body: HTMLElement) {
  for (let el = target as HTMLElement | null; el; el = el.parentElement) {
    if (el.scrollTop > 0) return true;
    if (el === body) break;
  }
  return false;
}

export function useSheetDrag({
  open,
  onDismiss,
  panelRef,
  scrimRef,
  scrollRef,
}: Options): SheetDragHandlers {
  // Состояние жеста держим в ref, а не в state: рендер React на каждое
  // движение пальца никто не обещает, а кадр пропускать нельзя.
  const drag = useRef<Drag>({
    startX: 0,
    startY: 0,
    dy: 0,
    height: 0,
    tracking: false,
    dragging: false,
    samples: [],
  });

  // Слушатели тела живут дольше одного рендера, а `onDismiss` у родителя
  // обычно новая функция на каждый: берём последнюю, не переподписываясь.
  const dismissRef = useRef(onDismiss);
  useEffect(() => {
    dismissRef.current = onDismiss;
  }, [onDismiss]);

  useEffect(() => {
    const body = scrollRef?.current;
    if (!open || !body) return;
    const d = drag.current;

    function onTouchStart(event: TouchEvent) {
      const panel = panelRef.current;
      if (!panel || !body || event.touches.length !== 1) return;
      // Вниз уезжает только шторка во всю ширину. На широком экране та же
      // разметка стоит диалогом посреди экрана или панелью у правого края, и
      // тянуть их вниз за список некуда.
      if (panel.offsetWidth < window.innerWidth - 1) return;
      // Ползунок тянут пальцем сам по себе, и его жест не наш.
      if (event.target instanceof HTMLInputElement && event.target.type === "range") return;
      if (scrolledAbove(event.target, body)) return;
      const touch = event.touches[0];
      begin(d, touch.clientX, touch.clientY, panel);
    }

    function onTouchMove(event: TouchEvent) {
      const panel = panelRef.current;
      if (!d.tracking || !panel) return;
      const touch = event.touches[0];
      if (!d.dragging) {
        const dx = touch.clientX - d.startX;
        const dy = touch.clientY - d.startY;
        if (Math.abs(dx) < DRAG_SLOP && Math.abs(dy) < DRAG_SLOP) return;
        // Вверх или вбок — это прокрутка, и до конца касания она ею и
        // остаётся. Неотменяемое событие значит, что браузер прокрутку уже
        // начал: забрать у него жест посередине нельзя.
        if (dy <= 0 || Math.abs(dx) > dy || !event.cancelable) {
          d.tracking = false;
          return;
        }
      }
      // Жест наш: без этого тело ещё и потянулось бы резинкой следом.
      if (event.cancelable) event.preventDefault();
      advance(d, touch.clientY, panel, scrimRef?.current);
    }

    function onTouchEnd() {
      const panel = panelRef.current;
      if (!d.tracking || !panel) return;
      release(d, panel, scrimRef?.current, () => dismissRef.current());
    }

    body.addEventListener("touchstart", onTouchStart, { passive: true });
    // Не пассивный: иначе `preventDefault` молча ничего не делает.
    body.addEventListener("touchmove", onTouchMove, { passive: false });
    body.addEventListener("touchend", onTouchEnd);
    body.addEventListener("touchcancel", onTouchEnd);
    return () => {
      body.removeEventListener("touchstart", onTouchStart);
      body.removeEventListener("touchmove", onTouchMove);
      body.removeEventListener("touchend", onTouchEnd);
      body.removeEventListener("touchcancel", onTouchEnd);
    };
  }, [open, panelRef, scrimRef, scrollRef]);

  function onPointerDown(event: React.PointerEvent<HTMLElement>) {
    if (event.button !== 0 || !open) return;
    const panel = panelRef.current;
    if (!panel) return;
    begin(drag.current, event.clientX, event.clientY, panel);
  }

  function onPointerMove(event: React.PointerEvent<HTMLElement>) {
    const d = drag.current;
    const panel = panelRef.current;
    if (!d.tracking || !panel) return;
    if (advance(d, event.clientY, panel, scrimRef?.current)) {
      event.currentTarget.setPointerCapture(event.pointerId);
    }
  }

  function onPointerEnd() {
    const d = drag.current;
    const panel = panelRef.current;
    if (!d.tracking || !panel) return;
    release(d, panel, scrimRef?.current, onDismiss);
  }

  return {
    onPointerDown,
    onPointerMove,
    onPointerUp: onPointerEnd,
    onPointerCancel: onPointerEnd,
  };
}
