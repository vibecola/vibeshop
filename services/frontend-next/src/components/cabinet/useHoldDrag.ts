"use client";

import { useEffect, useRef, useState } from "react";

import { haptic } from "@/lib/haptics";

/**
 * Перенос пальцем: удержание, подъём, ведение, автопрокрутка у краёв.
 *
 * До этого порядок и характеристик, и фотографий менялся через
 * `draggable="true"` и события HTML5. На телефоне таких событий нет вовсе:
 * строки и плитки не двигались, и выяснить это можно было только попробовав.
 * Хук закрывает жест целиком, а что именно двигать — решает вызывающий: у
 * характеристик это список с постоянным шагом, у фотографий сетка, где место
 * назначения ищется под пальцем.
 *
 * Числа здесь выбраны, а не взяты с потолка:
 *
 * - **удержание 250 мс.** Тем же пальцем в том же месте прокручивают страницу,
 *   поэтому захват обязан отличаться от касания намерением, а не точностью
 *   попадания;
 * - **сдвиг больше 8px до подъёма отменяет захват.** Это была прокрутка, и она
 *   не должна замирать под пальцем;
 * - **зона автопрокрутки 48px.** Без неё длинный список не переставить: строку
 *   некуда вести, край экрана и есть край списка;
 * - **отклик вибрацией на подъёме и на постановке.** Палец закрывает строку
 *   собой, и подъём иначе виден не полностью: удержание в 250 мс — это ещё и
 *   вопрос «уже можно вести или рано», на который экран из-под пальца не
 *   отвечает. Такты берутся из `lib/haptics.ts` (`grab` и `tick`), своих чисел
 *   здесь нет: прежние 8 и 5 мс не ощущались вовсе — замеренный порог у
 *   эксцентрикового мотора около 35 мс, и оба лежали в мёртвой зоне целиком.
 *
 * `touch-action` ставит вызывающий, и ставит в двух местах разное. **На том, за
 * что берутся, `none` стоит заранее**: браузер решает судьбу касания в его
 * начале и позже решения не пересматривает, поэтому выставленный после подъёма
 * `touch-action` опаздывает, и палец уводит страницу вместо строки. На
 * контейнере тот же `none` включается только на время переноса — там он про
 * соседей, а не про захват.
 *
 * Отсюда цена, и вызывающий выбирает, где её платить: с чего начали касание,
 * тем страницу не прокрутить. У характеристик за это отвечает узкая ручка, и
 * прокрутка живёт на всей остальной ширине строки; у сеток фотографий берутся за
 * саму плитку, и прокрутка остаётся на отступах между ними. Снять эту цену
 * можно только одним способом: держать на контейнере неленивый `touchmove` и
 * гасить его на время подъёма. Пока такого нет — не обещайте прокрутку там, где
 * стоит `none`.
 *
 * Смещение считается с поправкой на прокрутку контейнера: пока идёт
 * автопрокрутка, палец стоит на месте, а список едет под ним, и без поправки
 * строка вернулась бы туда, откуда её только что увели.
 */

export const HOLD_MS = 250;
export const DRAG_SLOP = 8;

const EDGE_ZONE = 48;
const EDGE_STEP = 12;

export type DragPoint = { x: number; y: number };

export type HoldDragHandlers = {
  /** Подъём состоялся: с этого момента жест — перенос. */
  onLift?: (index: number) => void;
  /** Ведём: смещение от точки захвата и текущая точка на экране. */
  onMove: (index: number, delta: DragPoint, point: DragPoint) => void;
  /** Отпустили после подъёма. */
  onDrop: (index: number) => void;
  /** Захват снят до подъёма или жест прерван системой. */
  onCancel?: () => void;
};

type Session = {
  index: number;
  origin: DragPoint;
  point: DragPoint;
  scroller: HTMLElement | null;
  startScroll: number;
  lifted: boolean;
  timer: number;
  raf: number;
};

/** Ближайший прокручиваемый предок — в кабинете это `<main>`, а не окно. */
function findScroller(node: HTMLElement | null): HTMLElement | null {
  let el = node?.parentElement ?? null;
  while (el) {
    const overflow = getComputedStyle(el).overflowY;
    if ((overflow === "auto" || overflow === "scroll") && el.scrollHeight > el.clientHeight) {
      return el;
    }
    el = el.parentElement;
  }
  return null;
}

type Machine = {
  begin: (event: React.PointerEvent, index: number, immediate: boolean) => void;
  attach: () => () => void;
};

function createMachine(
  handlers: { current: HoldDragHandlers },
  setDragIndex: (index: number) => void,
): Machine {
  let session: Session | null = null;

  function clearTimers(s: Session) {
    if (s.timer) window.clearTimeout(s.timer);
    if (s.raf) cancelAnimationFrame(s.raf);
    s.timer = 0;
    s.raf = 0;
  }

  function report(s: Session) {
    const scrolled = s.scroller ? s.scroller.scrollTop - s.startScroll : 0;
    handlers.current.onMove(
      s.index,
      { x: s.point.x - s.origin.x, y: s.point.y - s.origin.y + scrolled },
      s.point,
    );
  }

  function tick() {
    const s = session;
    if (!s || !s.lifted) return;
    if (s.scroller) {
      const rect = s.scroller.getBoundingClientRect();
      if (s.point.y < rect.top + EDGE_ZONE) s.scroller.scrollTop -= EDGE_STEP;
      else if (s.point.y > rect.bottom - EDGE_ZONE) s.scroller.scrollTop += EDGE_STEP;
    }
    report(s);
    s.raf = requestAnimationFrame(tick);
  }

  function lift() {
    const s = session;
    if (!s || s.lifted) return;
    s.timer = 0;
    s.lifted = true;
    // Поле под пальцем успело получить фокус на касании: клавиатура,
    // выехавшая посреди переноса, увозит список из-под руки.
    (document.activeElement as HTMLElement | null)?.blur?.();
    haptic("grab");
    setDragIndex(s.index);
    handlers.current.onLift?.(s.index);
    s.raf = requestAnimationFrame(tick);
  }

  function finish(dropped: boolean) {
    const s = session;
    if (!s) return;
    clearTimers(s);
    session = null;
    if (!s.lifted) {
      handlers.current.onCancel?.();
      return;
    }
    setDragIndex(-1);
    if (dropped) {
      haptic("tick");
      handlers.current.onDrop(s.index);
    } else {
      handlers.current.onCancel?.();
    }
  }

  function onPointerMove(event: PointerEvent) {
    const s = session;
    if (!s) return;
    s.point = { x: event.clientX, y: event.clientY };
    if (!s.lifted) {
      const moved =
        Math.abs(s.point.x - s.origin.x) > DRAG_SLOP ||
        Math.abs(s.point.y - s.origin.y) > DRAG_SLOP;
      if (moved) finish(false);
      return;
    }
    // Слушатель поставлен неленивым намеренно: без этого браузер продолжит
    // прокручивать страницу вместе с переносом.
    event.preventDefault();
    report(s);
  }

  return {
    begin(event, index, immediate) {
      if (event.pointerType === "mouse" && event.button !== 0) return;
      if (session) finish(false);
      const scroller = findScroller(event.currentTarget as HTMLElement);
      session = {
        index,
        origin: { x: event.clientX, y: event.clientY },
        point: { x: event.clientX, y: event.clientY },
        scroller,
        startScroll: scroller ? scroller.scrollTop : 0,
        lifted: false,
        timer: 0,
        raf: 0,
      };
      if (immediate) lift();
      else session.timer = window.setTimeout(lift, HOLD_MS);
    },
    attach() {
      const up = () => finish(true);
      const cancel = () => finish(false);
      window.addEventListener("pointermove", onPointerMove, { passive: false });
      window.addEventListener("pointerup", up);
      window.addEventListener("pointercancel", cancel);
      return () => {
        window.removeEventListener("pointermove", onPointerMove);
        window.removeEventListener("pointerup", up);
        window.removeEventListener("pointercancel", cancel);
        if (session) finish(false);
      };
    },
  };
}

export function useHoldDrag(handlers: HoldDragHandlers): {
  /** Индекс поднятого элемента, `-1` пока никто не поднят. */
  dragIndex: number;
  /** Позвать из `onPointerDown`. `immediate` — подъём без удержания. */
  begin: (event: React.PointerEvent, index: number, immediate: boolean) => void;
} {
  const [dragIndex, setDragIndex] = useState(-1);

  // Обработчики замыкают состояние и меняются каждый рендер, а машина жеста
  // живёт всё время жизни компонента: читаем их через ref, иначе подписка
  // пересоздавалась бы посреди переноса.
  const ref = useRef(handlers);
  ref.current = handlers;

  const machine = useRef<Machine | null>(null);
  if (!machine.current) machine.current = createMachine(ref, setDragIndex);

  useEffect(() => machine.current!.attach(), []);

  return { dragIndex, begin: machine.current.begin };
}
