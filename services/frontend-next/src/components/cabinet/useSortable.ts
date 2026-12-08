"use client";

import {
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type PointerEvent as ReactPointerEvent,
} from "react";
import { motionMs, prefersReducedMotion } from "@/lib/motion";

/**
 * Перестановка элементов сетки перетаскиванием, как виджеты на телефоне: взятый
 * элемент едет за указателем, соседи плавно расступаются и показывают, куда он
 * встанет. Перенесён из roman_site (`admin/(panel)/useSortable.ts`), правила —
 * в скилле site-design-practices, раздел «Перетаскивание».
 *
 * Своё перетаскивание на событиях указателя, а не встроенное браузерное: у того
 * под курсором полупрозрачная копия, а на телефоне оно не работает. Мышью — после
 * сдвига на 5 px (иначе это щелчок), пальцем — после удержания 250 мс (иначе это
 * прокрутка). Кнопки и поля внутри элемента перетаскивание не начинают; ссылка —
 * начинает, потому что миниатюра файла и есть ссылка на него, а щелчок после
 * отпускания гасится. С клавиатуры — Alt + стрелка на элементе в фокусе.
 *
 * Контейнер должен быть позиционирован (`relative`): места считаются от него.
 */

const HOLD_MS = 250;
const MOUSE_SLOP = 5;
const TOUCH_SLOP = 8;
function settleOptions(element: HTMLElement): KeyframeAnimationOptions {
  return {
    duration: motionMs("base"),
    // Web Animations принимает значение кривой, а не CSS-ссылку var().
    easing: getComputedStyle(element).getPropertyValue("--ease-settle").trim() || "ease-out",
  };
}

type Box = { x: number; y: number; w: number; h: number };

/** Место без учёта transform: ни анимации, ни сдвиг взятого его не меняют. */
const layoutBox = (el: HTMLElement): Box => ({
  x: el.offsetLeft,
  y: el.offsetTop,
  w: el.offsetWidth,
  h: el.offsetHeight,
});

export function moveTo(ids: string[], id: string, index: number): string[] {
  const rest = ids.filter((item) => item !== id);
  rest.splice(index, 0, id);
  return rest;
}

type Drag = {
  id: string;
  /** Где взяли: доля ширины и высоты элемента. */
  fx: number;
  fy: number;
  /** Указатель. */
  x: number;
  y: number;
  /** Куда встанет. */
  index: number;
};

export function useSortable(ids: string[], onReorder: (next: string[]) => void, enabled: boolean) {
  const container = useRef<HTMLElement | null>(null);
  const nodes = useRef(new Map<string, HTMLElement>());
  const boxes = useRef(new Map<string, Box>());
  const current = useRef<Drag | null>(null);
  const idsRef = useRef(ids);
  const [drag, setDrag] = useState<Drag | null>(null);
  const order = drag ? moveTo(ids, drag.id, drag.index) : ids;

  /** Взятый элемент — под указателем, в той же точке, за которую его взяли. */
  function place(d: Drag) {
    const el = nodes.current.get(d.id);
    const box = container.current?.getBoundingClientRect();
    if (!el || !box) return;
    const dx = d.x - box.left - d.fx * el.offsetWidth - el.offsetLeft;
    const dy = d.y - box.top - d.fy * el.offsetHeight - el.offsetTop;
    el.style.transform = `translate(${dx}px, ${dy}px) scale(1.03)`;
  }

  // После каждой перестановки остальные переезжают со старого места на новое (FLIP).
  useLayoutEffect(() => {
    idsRef.current = ids;
    for (const [id, el] of nodes.current) {
      const now = layoutBox(el);
      const before = boxes.current.get(id);
      boxes.current.set(id, now);
      if (id === drag?.id || !before) continue;
      if (before.x === now.x && before.y === now.y && before.w === now.w && before.h === now.h) continue;
      if (prefersReducedMotion()) continue;
      for (const animation of el.getAnimations()) animation.cancel();
      el.animate(
        [
          {
            transformOrigin: "top left",
            transform: `translate(${before.x - now.x}px, ${before.y - now.y}px) scale(${before.w / now.w}, ${before.h / now.h})`,
          },
          { transformOrigin: "top left", transform: "none" },
        ],
        settleOptions(el),
      );
    }
    if (drag) place(drag);
  });

  function start(event: ReactPointerEvent<HTMLElement>, id: string) {
    if (!enabled || event.button !== 0 || (event.target as Element).closest("button, input, textarea, select")) return;
    const el = event.currentTarget;
    const rect = el.getBoundingClientRect();
    const touch = event.pointerType !== "mouse";
    const startX = event.clientX;
    const startY = event.clientY;
    let ready = !touch;
    let started = false;
    let timer: number | null = null;

    const begin = (x: number, y: number) => {
      started = true;
      const d: Drag = {
        id,
        fx: (startX - rect.left) / rect.width,
        fy: (startY - rect.top) / rect.height,
        x,
        y,
        index: idsRef.current.indexOf(id),
      };
      current.current = d;
      setDrag(d);
    };
    if (touch) {
      timer = window.setTimeout(() => {
        ready = true;
        begin(startX, startY);
      }, HOLD_MS);
    }

    const onMove = (move: PointerEvent) => {
      if (!started) {
        const far = Math.hypot(move.clientX - startX, move.clientY - startY);
        // Палец сдвинулся раньше, чем сработало удержание, — это прокрутка страницы.
        if (!ready) {
          if (far > TOUCH_SLOP) finish();
          return;
        }
        if (far < MOUSE_SLOP) return;
        begin(move.clientX, move.clientY);
      }
      const d = current.current;
      const box = container.current?.getBoundingClientRect();
      if (!d || !box) return;
      d.x = move.clientX;
      d.y = move.clientY;
      // Место — ячейка под указателем: ячейки стоят, переезжают только элементы.
      const preview = moveTo(idsRef.current, d.id, d.index);
      const px = move.clientX - box.left;
      const py = move.clientY - box.top;
      const index = preview.findIndex((item) => {
        const node = nodes.current.get(item);
        if (!node) return false;
        const b = layoutBox(node);
        return px >= b.x && px < b.x + b.w && py >= b.y && py < b.y + b.h;
      });
      if (index >= 0 && index !== d.index) {
        current.current = { ...d, index };
        setDrag(current.current);
      } else {
        place(d);
      }
    };
    // Пока элемент тащат пальцем, страница не прокручивается.
    const onTouchMove = (touchEvent: TouchEvent) => {
      if (started) touchEvent.preventDefault();
    };
    const onUp = () => {
      const d = current.current;
      if (started && d) {
        const next = moveTo(idsRef.current, d.id, d.index);
        if (next.join() !== idsRef.current.join()) onReorder(next);
        // Отпущенный элемент мягко садится на своё место.
        const node = nodes.current.get(d.id);
        if (node) {
          const from = node.style.transform;
          node.style.transform = "";
          if (from && !prefersReducedMotion()) {
            node.animate([{ transform: from }, { transform: "none" }], settleOptions(node));
          }
        }
        // Щелчок после перетаскивания не должен нажать кнопку, над которой отпустили.
        const swallow = (click: MouseEvent) => {
          click.preventDefault();
          click.stopPropagation();
        };
        window.addEventListener("click", swallow, { capture: true, once: true });
        window.setTimeout(() => window.removeEventListener("click", swallow, { capture: true }), 0);
      }
      finish();
    };
    function finish() {
      if (timer) window.clearTimeout(timer);
      current.current = null;
      setDrag(null);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onCancel);
      document.removeEventListener("touchmove", onTouchMove);
    }
    const onCancel = () => {
      const node = current.current ? nodes.current.get(current.current.id) : null;
      if (node) node.style.transform = "";
      finish();
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onCancel);
    document.addEventListener("touchmove", onTouchMove, { passive: false });
  }

  function keyMove(event: ReactKeyboardEvent<HTMLElement>, id: string) {
    if (!enabled || !event.altKey || event.target !== event.currentTarget) return;
    const step =
      event.key === "ArrowLeft" || event.key === "ArrowUp"
        ? -1
        : event.key === "ArrowRight" || event.key === "ArrowDown"
          ? 1
          : 0;
    if (step === 0) return;
    event.preventDefault();
    const list = idsRef.current;
    const index = list.indexOf(id) + step;
    if (index < 0 || index >= list.length) return;
    onReorder(moveTo(list, id, index));
  }

  return {
    /** Порядок на экране: во время перетаскивания — с элементом там, куда он встанет. */
    order,
    draggingId: drag?.id ?? null,
    containerRef: (el: HTMLElement | null) => {
      container.current = el;
    },
    itemProps: (id: string) => ({
      ref: (el: HTMLElement | null) => {
        if (el) nodes.current.set(id, el);
        else nodes.current.delete(id);
      },
      onPointerDown: enabled ? (event: ReactPointerEvent<HTMLElement>) => start(event, id) : undefined,
      onKeyDown: enabled ? (event: ReactKeyboardEvent<HTMLElement>) => keyMove(event, id) : undefined,
      tabIndex: enabled ? 0 : undefined,
    }),
  };
}
