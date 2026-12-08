"use client";

import { useEffect, useLayoutEffect, useState, type RefObject } from "react";

/**
 * Выпадающие окна отборов админки: поиск, списки, действия. Вид и движение
 * одни на все, иначе соседние кнопки раскрывались бы по-разному.
 *
 * Окно не размонтируется, а прячется классами: иначе уходить ему нечем, и оно
 * пропадало бы в один кадр. Появление — из-под кнопки (`origin-top`), уход
 * короче появления: это ответ на выбор или Escape, и он обязан отпускать сразу.
 * Длительности и кривые — из шкалы `globals.css`; просьбу «меньше движения»
 * исполняет общее правило документа.
 */

export const POPOVER_SURFACE =
  "rounded-2xl border border-neutral-border/80 bg-white shadow-[0_16px_40px_-8px_rgba(17,20,24,0.18),0_2px_6px_rgba(17,20,24,0.06)]";

export function popoverMotion(open: boolean): string {
  return `origin-top transition-[opacity,scale,translate,visibility] ${
    open
      ? "visible translate-y-0 scale-100 opacity-100 duration-base ease-settle"
      : "pointer-events-none invisible -translate-y-1 scale-[0.98] opacity-0 duration-fast ease-out"
  }`;
}

/** Зазор от края экрана, ближе которого окно не подходит. */
const EDGE_MARGIN = 12;

/**
 * С какой стороны кнопки открывать окно: слева по умолчанию, справа — если
 * слева оно ушло бы за правый край экрана. У последних отборов в строке
 * («Откуда») так и было.
 *
 * Считается до кадра (`useLayoutEffect`), по ширине окна (`offsetWidth` не
 * зависит от масштаба в анимации) и левому краю кнопки, а не по нынешнему
 * положению окна: оно само зависит от ответа.
 */
export function usePopoverAlign(
  open: boolean,
  box: RefObject<HTMLElement | null>,
  panel: RefObject<HTMLElement | null>,
): "left" | "right" {
  const [align, setAlign] = useState<"left" | "right">("left");
  useLayoutEffect(() => {
    if (!open || !box.current || !panel.current) return;
    const left = box.current.getBoundingClientRect().left;
    const fits = left + panel.current.offsetWidth <= window.innerWidth - EDGE_MARGIN;
    setAlign(fits ? "left" : "right");
  }, [open, box, panel]);
  return align;
}

/** Закрыть по нажатию вне `box` и по Escape. */
export function useDismiss(
  open: boolean,
  box: RefObject<HTMLElement | null>,
  onClose: (reason: "outside" | "escape") => void,
) {
  useEffect(() => {
    if (!open) return;
    const onDown = (event: PointerEvent) => {
      if (!box.current?.contains(event.target as Node)) onClose("outside");
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose("escape");
    };
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open, box, onClose]);
}
