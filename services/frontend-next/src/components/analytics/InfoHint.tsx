"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

/**
 * Знак вопроса с всплывающим пояснением.
 *
 * Нужен там, где короткой серой подписи под заголовком не хватает, а разворачивать
 * абзац на экране незачем: смысл метрики читают один раз, а место она занимает
 * всегда. Всё, что длиннее строки, уезжает сюда.
 *
 * Открывается по наведению И по фокусу с клавиатуры — это `<button>`, а не
 * `<span>`, ровно поэтому: без табуляции подсказка не существует для тех, кто не
 * пользуется мышью, а на тач-экране её нельзя открыть вовсе (там нет hover,
 * зато нажатие даёт фокус).
 *
 * Атрибута `title` намеренно нет: нативная подсказка появляется через секунду,
 * не переносит строки и не поддаётся оформлению — рядом с этой она выглядела бы
 * вторым, сломанным пояснением.
 */

/** Отступ от края экрана, ближе которого подсказку не подпускаем. */
const VIEWPORT_PADDING = 12;

export function InfoHint({
  children,
  label = "Пояснение",
}: {
  children: React.ReactNode;
  /** Что читает скринридер вместо «?». */
  label?: string;
}) {
  const [open, setOpen] = useState(false);
  const [shift, setShift] = useState(0);
  const bubbleRef = useRef<HTMLSpanElement>(null);
  const rootRef = useRef<HTMLSpanElement>(null);

  /**
   * Горизонтальный сдвиг, удерживающий подсказку в экране.
   *
   * Считается в JS, потому что на CSS этого не выразить: `absolute`
   * позиционируется от кнопки, а «не вылезай за экран» — условие про совсем
   * другой прямоугольник. Прижать подсказку к краю карточки статическим классом
   * тоже нельзя — «?» стоит то у левого края (заголовок блока), то у правого
   * (строка внутри карточки), и на узком экране обе раскладки уезжают за край.
   *
   * useLayoutEffect, а не useEffect: сдвиг обязан примениться до отрисовки, иначе
   * подсказка успевает моргнуть на неверном месте.
   */
  useLayoutEffect(() => {
    if (!open) return;
    const bubble = bubbleRef.current;
    if (!bubble) return;

    // Сдвиг снимаем прямо в стиле, а не через setShift: состояние применится
    // только следующим рендером, и замер прошёл бы по старому положению —
    // подсказка уползала бы на шаг с каждым открытием.
    bubble.style.transform = "translateX(0px)";
    const rect = bubble.getBoundingClientRect();
    const overflowRight = rect.right - (window.innerWidth - VIEWPORT_PADDING);
    const overflowLeft = VIEWPORT_PADDING - rect.left;
    setShift(overflowRight > 0 ? -overflowRight : overflowLeft > 0 ? overflowLeft : 0);
  }, [open]);

  const show = useCallback(() => setOpen(true), []);
  const hide = useCallback(() => setOpen(false), []);

  /**
   * Нажатие переключает подсказку само, не полагаясь на фокус.
   *
   * На iOS Safari тап по кнопке фокуса ей не даёт, и «открывается по фокусу»
   * там означало «не открывается никогда». Открытую тапом подсказку закрывает
   * следующее касание где угодно: `blur` без фокуса не придёт, а висеть над
   * строками ей нельзя.
   */
  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      if (!(event.target instanceof Node) || !rootRef.current?.contains(event.target)) hide();
    };
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, [open, hide]);

  return (
    <span
      ref={rootRef}
      className="relative inline-flex align-middle"
      onMouseEnter={show}
      onMouseLeave={hide}
      onFocus={show}
      onBlur={hide}
    >
      <button
        type="button"
        aria-label={label}
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
        // Esc закрывает подсказку, не уводя фокус: иначе с клавиатуры её нельзя
        // убрать, не уйдя с элемента, а она перекрывает соседние строки.
        onKeyDown={(event) => event.key === "Escape" && hide()}
        // Сама кнопка 18px, чтобы не расталкивать заголовок, а цель нажатия —
        // 40px вокруг неё псевдоэлементом: палец не обязан попадать в кружок.
        className="relative flex size-[18px] shrink-0 cursor-help items-center justify-center rounded-full border border-neutral-border bg-white text-[11px] font-bold leading-none text-neutral-text-secondary transition-colors before:absolute before:-inset-[11px] before:content-[''] hover:border-primary hover:text-primary focus:border-primary focus:text-primary focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/40"
      >
        ?
      </button>
      {/* pointer-events-none: подсказка перекрывает соседние строки, и без этого
          курсор, доехавший до неё, «проваливался» бы в невидимый блок. Читать
          её мышью не нужно — она короткая и целиком помещается на экране.

          normal-case / tracking-normal / text-left обязательны: «?» стоит внутри
          заголовков, а они бывают набраны капсом с разрядкой (см. «РАЗНЫХ
          АККАУНТОВ В ДЕНЬ») — унаследовав это, абзац пояснения превращается в
          нечитаемый крик. Сбрасываем здесь, а не по месту вызова: иначе каждый
          следующий «?» в капсовом заголовке ловил бы ту же ошибку заново. */}
      <span
        ref={bubbleRef}
        role="tooltip"
        hidden={!open}
        style={{ transform: `translateX(${shift}px)` }}
        className="pointer-events-none absolute left-0 top-[calc(100%+8px)] z-20 w-[min(280px,calc(100vw-24px))] rounded-lg bg-[#111418] px-3 py-2.5 text-left text-[12.5px] font-normal normal-case leading-relaxed tracking-normal text-white shadow-lg"
      >
        {children}
      </span>
    </span>
  );
}

/**
 * Строка внутри подсказки: термин и что он значит.
 *
 * Отдельным компонентом, потому что перечисление источников это самый частый
 * вид пояснения на этом экране, и набранное вручную оно разъезжается по
 * отступам от блока к блоку.

 * Разделитель двоеточие, а не тире: тире в подсказке шириной 280px norm часто
 * оказывается в начале строки после переноса и читается как маркер списка.
 */
export function HintItem({ term, children }: { term: string; children: React.ReactNode }) {
  return (
    <span className="mt-1.5 block first:mt-0">
      <span className="font-bold">{term}:</span> {children}
    </span>
  );
}
