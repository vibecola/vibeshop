"use client";

import { useLayoutEffect, useRef, type ReactNode } from "react";

import { motionMs, prefersReducedMotion } from "@/lib/motion";

/** WAAPI `var()` в кривой не принимает: значение читается из той же шкалы. */
function cssEase(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "ease-out";
}

/**
 * Карточка, которая раскрывается в форму и сворачивается обратно.
 *
 * Высота обёртки едет от прежнего содержимого к новому, новое проявляется
 * поверх. `overflow: hidden` стоит только на время движения: у формы
 * закреплённая нижняя полоса (`sticky`), и постоянная обрезка её бы отклеила.
 * WAAPI глобальное правило `prefers-reduced-motion` не глушит, поэтому вопрос
 * задан здесь: при нём остаётся только проявление, без движения высоты.
 */
export function Unfold({
  open,
  closed,
  opened,
}: {
  open: boolean;
  closed: ReactNode;
  opened: ReactNode;
}) {
  const box = useRef<HTMLDivElement>(null);
  const inner = useRef<HTMLDivElement>(null);
  const height = useRef(0);
  const shownOpen = useRef(open);

  // Последняя высота нужна до смены содержимого: после коммита её уже не измерить.
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    height.current = el.offsetHeight;
    const observer = new ResizeObserver(() => {
      if (!el.getAnimations().length) height.current = el.offsetHeight;
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  useLayoutEffect(() => {
    // Сравнение с прежним значением, а не флаг первого прохода: строгий режим
    // запускает эффект дважды, и флаг проиграл бы раскрытие на загрузке страницы.
    if (shownOpen.current === open) return;
    shownOpen.current = open;
    const el = box.current;
    const content = inner.current;
    if (!el || !content) return;
    const from = height.current;
    const to = el.offsetHeight;
    const reduce = prefersReducedMotion();

    content.animate(
      reduce
        ? [{ opacity: 0 }, { opacity: 1 }]
        : [
            { opacity: 0, transform: "translateY(8px)" },
            { opacity: 1, transform: "none" },
          ],
      { duration: motionMs("base"), easing: cssEase("--ease-settle") },
    );

    if (!reduce && from !== to) {
      for (const running of el.getAnimations()) running.cancel();
      el.style.overflow = "hidden";
      const growing = el.animate([{ height: `${from}px` }, { height: `${to}px` }], {
        duration: motionMs("slow"),
        easing: cssEase("--ease-settle"),
      });
      const done = () => {
        el.style.overflow = "";
        height.current = el.offsetHeight;
      };
      growing.onfinish = done;
      growing.oncancel = done;
    } else {
      height.current = to;
    }

    // Свернувшись из длинной формы, карточка могла уйти выше экрана.
    if (!open && el.getBoundingClientRect().top < 0) {
      el.scrollIntoView({ block: "start", behavior: reduce ? "auto" : "smooth" });
    }
  }, [open]);

  return (
    <div ref={box} className="scroll-mt-20">
      <div ref={inner}>{open ? opened : closed}</div>
    </div>
  );
}
